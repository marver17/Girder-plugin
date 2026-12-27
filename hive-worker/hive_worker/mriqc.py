"""Task MRIQC del worker pull: scarica gli input, esegue `mriqc`, carica i derivati, ritorna i risultati.

Nessuna dipendenza dal server. Solo ID nei log e nei
messaggi di progresso: mai percorsi, nomi file o etichette sub-/ses-. L'output di MRIQC va nel log del job
(visibile a proprietario e admin) e intero tra i derivati della sessione (chi ha READ sul dataset).
"""

import datetime
import gzip
import json
import logging
import math
import os
import re
import shlex
import shutil
import signal
import subprocess
import time
from pathlib import Path

from hive_worker import check_version, clean_env, limits, register, run_version
from hive_worker.report import inline_html_reports, linked_images

log = logging.getLogger("hive_worker")

POLL_SECONDS = 10
# il job token dura 24 h (TOKEN_DAYS=1): il tool deve finire prima, con margine per upload e risultati
MAX_TIMEOUT = 23 * 3600
PROGRESS_EVERY = 6  # un progress ogni N poll, cosi' la UI non resta ferma durante MRIQC
DATATYPES = {"anat", "func", "dwi", "perf"}
MODALITIES = {"T1w", "T2w", "bold", "dwi"}


def kill_proc(proc):
    """SIGTERM al gruppo di processi; fallback a kill() diretto."""
    try:
        os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
        proc.wait(timeout=30)
    except Exception as e:
        log.warning("killpg failed: %s", type(e).__name__)
        try:
            proc.kill()
            proc.wait(timeout=10)
        except Exception:
            pass


def log_command(out_log, cmd):
    """Il comando eseguito, in testa all'output del tool (log del job e file tra i derivati). `cmd` arriva
    gia' senza etichette (`***`) e con i segnaposto al posto delle cartelle di lavoro: il log del job resta
    leggibile anche dopo una revoca. Nessun segreto passa dalla riga di comando."""
    out_log.write(f"Command: {shlex.join(cmd)}\n".encode())
    out_log.flush()  # prima che il sottoprocesso scriva sullo stesso file


def tool_version(cmd_name):
    return run_version([cmd_name, "--version"])


def now_iso():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def _sanitize_floats(obj):
    """NaN/Inf -> None: MRIQC li scrive nei JSON e il JSON valido non li ammette."""
    if isinstance(obj, float):
        return None if (math.isnan(obj) or math.isinf(obj)) else obj
    if isinstance(obj, dict):
        return {k: _sanitize_floats(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_sanitize_floats(v) for v in obj]
    return obj


def read_metrics(path):
    """Gli IQM di un run: da MRIQC 26 i valori sono nel parquet accanto al `+iqms.json` (che ha i soli
    metadati), prima erano nel JSON. NaN/Inf -> null."""
    parquet = path.with_suffix(".parquet")
    if parquet.is_file():
        import pandas  # c'e' nell'ambiente di MRIQC, non fra le dipendenze del worker

        records = json.loads(pandas.read_parquet(parquet).to_json(orient="records"))
        if not records:
            raise RuntimeError("MRIQC wrote an empty IQM file")
        return records[0]
    return _sanitize_floats(json.loads(path.read_text()))


def pick_metrics(paths, stem):
    """Il file delle metriche tra quelli del glob: `{stem}+iqms.json` (MRIQC 26), poi `{stem}.json`,
    altrimenti il primo (glob di un altro tool)."""
    names = {p.name: p for p in reversed(paths)}
    return names.get(f"{stem}+iqms.json") or names.get(f"{stem}.json") or (paths[0] if paths else None)


def input_stem(it, pl, sl):
    """Nome BIDS dell'input: quello originale mandato dal server (entita' acq-/run-/task-...) se coerente
    con sub/ses/modalita', altrimenti ricostruito dalla sola modalita'."""
    prefix = f"sub-{pl}" + (f"_ses-{sl}" if sl else "")
    mod, stem = it["modality"], it.get("stem")
    if isinstance(stem, str) and re.fullmatch(rf"{prefix}(_[a-z]+-[A-Za-z0-9]+)*_{mod}", stem) \
            and (sl or "_ses-" not in stem) \
            and (mod != "bold" or "_task-" in stem):  # BIDS: il bold vuole l'entita' task
        return stem
    return f"{prefix}_task-rest_{mod}" if mod == "bold" else f"{prefix}_{mod}"


_SIDECAR_EXT = {".json", ".bval", ".bvec", "_events.tsv", "_events.json"}
_AUX_PART = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,254}")


def _fetch(ctx, file_id, path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as f:
        for chunk in ctx.download(file_id):
            f.write(chunk)


def download_metadata(ctx, aux, inputs, inp, pl, sl):
    """Metadati BIDS accanto agli input: i sidecar di ogni input (col nome con cui e' scritto il NIfTI) e i
    file ereditati (`aux`, percorsi relativi alla radice). Li sceglie il server; qui si ricontrollano i nomi."""
    for it in inputs:
        stem = input_stem(it, pl, sl)
        dest = inp / f"sub-{pl}" / (f"ses-{sl}" if sl else "") / it["datatype"]
        for side in it.get("sidecars") or []:
            ext = side.get("ext")
            if ext not in _SIDECAR_EXT:
                log.warning("input %s has an unexpected sidecar, skipped", it["item_id"])
                continue
            base = stem.rsplit("_", 1)[0] if ext.startswith("_events") else stem
            _fetch(ctx, side["file_id"], dest / f"{base}{ext}")
    for entry in aux or []:
        parts = str(entry.get("path", "")).split("/")
        path = inp.joinpath(*parts)
        # il dataset_description vero sostituisce quello generato; il resto non sovrascrive mai
        if len(parts) > 4 or not all(_AUX_PART.fullmatch(p) for p in parts) \
                or (path.exists() and parts != ["dataset_description.json"]):
            log.warning("metadata file %s skipped", entry.get("file_id"))
            continue
        _fetch(ctx, entry["file_id"], path)


def report_figures(htmls, out, pl, sl):
    """Figure dei report in `sub-<pl>/figures/` (layout di MRIQC), da caricare come derivati."""
    folder = (Path(out) / f"sub-{pl}" / "figures").resolve()
    prefix = f"sub-{pl}_" + (f"ses-{sl}_" if sl else "")
    return [p for p in linked_images(htmls, out) if p.parent == folder and p.name.startswith(prefix)]


def upload_run_config(ctx, out, pl=None, sl=None):
    """config-<run>.toml di MRIQC in logs/: i parametri effettivi del run. logs/ e' una sola per tutto il
    dataset: per una sessione il nome prende sub/ses in testa (come il log del tool), il gruppo tiene il suo."""
    for path in sorted(Path(out).glob("logs/config-*.toml")):
        if ctx.target:
            ctx.upload_target_file(str(path), "logs")
            continue
        named = path.with_name(f"sub-{pl}_" + (f"ses-{sl}_" if sl else "") + path.name)
        os.replace(path, named)
        ctx.upload_derivative(str(named), "logs")


@register("mriqc")
def run(ctx, params):
    inputs = params.get("inputs") or []
    if not inputs:
        raise ValueError("no input")
    pl, sl = params["participant_label"], params.get("session_label")
    # difesa in profondita': i valori finiscono in percorsi e nel comando
    if not re.fullmatch(r"[A-Za-z0-9]+", str(pl)) or (sl and not re.fullmatch(r"[A-Za-z0-9]+", str(sl))):
        raise ValueError("invalid label")
    if any(it["datatype"] not in DATATYPES for it in inputs):
        raise ValueError("invalid input")
    # il server manda anche FLAIR, PDw, asl...: MRIQC non li elabora, si saltano invece di fallire
    for it in inputs:
        if it["modality"] not in MODALITIES:
            log.warning("input %s has a modality MRIQC does not handle, skipped", it["item_id"])
    inputs = [it for it in inputs if it["modality"] in MODALITIES]
    if not inputs:
        raise ValueError("no input handled by MRIQC")
    timeout = min(int(params.get("timeout", 1800)), MAX_TIMEOUT)
    base = Path(ctx.tmpdir)
    inp, out, work = base / "input", base / "output", base / "work"
    for d in (inp, out, work):
        d.mkdir()
    (inp / "dataset_description.json").write_text(
        json.dumps({"Name": "DIADEMA MRI QC", "BIDSVersion": "1.6.0", "DatasetType": "raw"}))

    check_version(ctx, params, tool_version("mriqc"))
    ctx.progress(5, 100, "Downloading the inputs")
    done = []
    for it in inputs:
        mod = it["modality"]
        dest = inp / f"sub-{pl}" / (f"ses-{sl}" if sl else "") / it["datatype"]
        nii = dest / f"{input_stem(it, pl, sl)}.nii.gz"
        if nii.exists():  # stessa modalita' due volte: si sovrascriverebbero, si tiene il primo
            log.warning("input %s duplicated, skipped", it["item_id"])
            continue
        dest.mkdir(parents=True, exist_ok=True)
        # direttamente nella tmpdir: GirderClient.downloadFile userebbe un temporaneo in /tmp non ripulito
        with open(nii, "wb") as f:
            for chunk in ctx.download(it["file_id"]):
                f.write(chunk)
        with open(nii, "rb") as f:
            gz = f.read(2) == b"\x1f\x8b"
        if not gz:
            tmp = nii.with_name(nii.name + ".tmp")
            with open(nii, "rb") as src, gzip.open(tmp, "wb") as g:
                shutil.copyfileobj(src, g)
            os.replace(tmp, nii)
        done.append(it)
        ctx.progress(5 + 15 * len(done) // len(inputs), 100, "Downloading the inputs")
    inputs = done
    download_metadata(ctx, params.get("aux"), inputs, inp, pl, sl)

    cmd = ["mriqc", str(inp), str(out), "participant", "--participant-label", pl, "--no-sub", "--notrack",
           "-w", str(work), "--verbose-reports"]
    # come i default del manifest (`limit:`): senza, MRIQC vede CPU e memoria del nodo, non del contenitore
    cpus, memory = limits.cpus(), limits.memory_gb()
    if cpus:
        cmd += ["--nprocs", str(cpus)]
        ctx.resources["nprocs"] = cpus
    if memory:
        ctx.resources["mem_gb"] = max(1, int(memory))
        cmd += ["--mem-gb", str(ctx.resources["mem_gb"])]
    # su file, non pipe (niente stallo): il log va nel job a blocchi e intero tra i derivati
    shown = ["{work_dir}" if a == str(work) else a for a in cmd]
    shown[1:3], shown[5] = ["{input_dir}", "{output_dir}"], "***"  # cartelle ed etichetta del partecipante
    with ctx.open_tool_log() as out_log:
        log_command(out_log, shown)
        proc = subprocess.Popen(cmd, stdout=out_log, stderr=subprocess.STDOUT, start_new_session=True,
                                env=clean_env())
    try:
        ctx.progress(20, 100, "MRIQC running")
        start, n = time.monotonic(), 0
        while proc.poll() is None:
            time.sleep(POLL_SECONDS)
            ctx.flush_tool_log()
            if time.monotonic() - start >= timeout:
                raise TimeoutError("MRIQC timeout")
            if ctx.cancelled():
                return None
            n += 1
            if n % PROGRESS_EVERY == 0:
                ctx.progress(20 + int(min(59, 60 * (time.monotonic() - start) / timeout)), 100, "MRIQC running")
    finally:
        if proc.poll() is None:  # timeout, cancellazione o errore nel poll: niente MRIQC orfano
            kill_proc(proc)
    ctx.flush_tool_log()
    ctx.log(f"MRIQC finished in {int(time.monotonic() - start)} s (exit {proc.returncode})\n")
    if proc.returncode != 0:
        raise RuntimeError(f"MRIQC failed (exit {proc.returncode})")

    ctx.progress(80, 100, "Uploading the results")
    version = tool_version("mriqc")
    modalities, items, all_ids = {}, {}, []
    for it in inputs:
        mod = it["modality"]
        stem = input_stem(it, pl, sl)
        jsons = sorted(out.glob(f"**/{stem}*.json"))  # MRIQC 26: {stem}+iqms.json
        htmls = sorted(out.glob(f"**/{stem}.html"))
        best = pick_metrics(jsons, stem)
        metrics = read_metrics(best) if best else {}
        figures = []
        if params.get("embed_report_figures"):  # figure dentro l'HTML: il report scaricato da Girder e' completo
            figures = report_figures(htmls, out, pl, sl)  # e in figures/, per i link relativi
            inline_html_reports(htmls, out)
        # report nella radice della pipeline (layout di MRIQC), metriche in sub-/ses-/<datatype>/
        ids = ([ctx.upload_derivative(str(p), "report") for p in htmls]
               + [ctx.upload_derivative(str(p), it["datatype"])
                  for p in (*jsons, *sorted(out.glob(f"**/{stem}*.parquet")))]
               + [ctx.upload_derivative(str(p), "figures") for p in figures])
        all_ids += ids
        modalities[mod] = metrics
        items[it["item_id"]] = {"metrics": metrics, "modality": mod, "timestamp": now_iso(),
                                "mriqc_version": version, "derivative_item_ids": ids}
    upload_run_config(ctx, out, pl, sl)
    ctx.log(f"{len(all_ids)} derivatives uploaded\n")
    ctx.progress(95, 100, "Results uploaded")
    return {"results": {"modalities": modalities, "timestamp": now_iso(), "mriqc_version": version,
                        "files_count": len(inputs), "derivative_item_ids": all_ids},
            "items": items}
