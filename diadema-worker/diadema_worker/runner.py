"""Runner generico (F1.h): esegue un tool descritto dal suo manifest YAML (`manifests/<tool>.yaml`).

Il manifest fa parte dell'immagine del worker: il comando non arriva mai da Girder, che manda solo
valori gia' validati sulla copia del manifest approvata dall'admin (`manifest_version` nei kwargs).
Stesse regole di `mriqc.py`: solo ID nei log del processo, output del tool nel log del job e tra i
derivati, nessun processo orfano su timeout/cancellazione/errore.
"""

import functools
import gzip
import hashlib
import json
import logging
import os
import re
import shutil
import string
import subprocess
import time
from pathlib import Path

import yaml

from diadema_worker import TASKS
from diadema_worker.mriqc import _sanitize_floats, input_stem, kill_proc, now_iso
from diadema_worker.report import inline_html_reports

log = logging.getLogger("diadema_worker")

MANIFEST_DIR = Path(__file__).parent / "manifests"
POLL_SECONDS = 10
MAX_TIMEOUT = 23 * 3600  # il job token dura 24 h
PROGRESS_EVERY = 6
DATATYPES = {"anat", "func", "dwi", "perf"}
PLACEHOLDERS = {"input_dir", "output_dir", "work_dir", "participant", "session"}
_LABEL = re.compile(r"[A-Za-z0-9]+")


def _fields(text):
    return {f for _, f, _, _ in string.Formatter().parse(text) if f is not None}


def load_manifests(directory=MANIFEST_DIR):
    """{tool: manifest} dai file YAML. Segnaposto sconosciuti nel comando o glob dei risultati non
    relative (o con segnaposto diversi da {modality} e {stem}) bloccano l'avvio, non un job dopo ore di calcolo."""
    out = {}
    for path in sorted(Path(directory).glob("*.yaml")):
        m = yaml.safe_load(path.read_text())
        for arg in m["command"]:
            if _fields(arg) - PLACEHOLDERS:
                raise ValueError(f"{path.name}: unknown placeholders {sorted(_fields(arg) - PLACEHOLDERS)}")
        spec = m["results"]["per_input"]
        for g in [*spec["derivatives"], *([spec["metrics"]] if spec.get("metrics") else [])]:
            if _fields(g) - {"modality", "stem"} or g.startswith("/") or ".." in g:
                raise ValueError(f"{path.name}: invalid results glob {g!r}")
        out[m["tool"]] = m
    return out


def digest(manifest):
    """Impronta del contenuto (stesso calcolo in Girder): l'approvazione vale per questo contenuto."""
    raw = json.dumps(manifest, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(raw.encode()).hexdigest()


MANIFESTS = load_manifests()


def install(manifests=None):
    """Runner generico per i tool con `runner: generic`; il task Python registrato resta il ripiego
    finche' l'admin non approva il manifest.
    shortcut: runner e mriqc.py duplicano download e poll; togliere mriqc.py dopo un periodo di parita' in produzione."""
    for tool, m in (MANIFESTS if manifests is None else manifests).items():
        if m.get("runner") == "generic":
            TASKS[tool] = functools.partial(run_manifest, manifest=m, fallback=TASKS.get(tool))


def tool_version(cmd):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
        return r.stdout.strip() or r.stderr.strip()
    except Exception:
        return "unknown"


def _download_bids(ctx, inputs, inp, pl, sl):
    """Input in `inp/sub-<pl>/[ses-<sl>/]<datatype>/<nome BIDS>.nii.gz`; stesso nome due volte: il primo."""
    done = []
    for it in inputs:
        dest = inp / f"sub-{pl}" / (f"ses-{sl}" if sl else "") / it["datatype"]
        nii = dest / f"{input_stem(it, pl, sl)}.nii.gz"
        if nii.exists():
            log.warning("input %s duplicated, skipped", it["item_id"])
            continue
        dest.mkdir(parents=True, exist_ok=True)
        with open(nii, "wb") as f:
            for chunk in ctx.gc.downloadFileAsIterator(it["file_id"]):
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
    return done


def run_manifest(ctx, params, manifest, fallback=None):
    name, tool = manifest.get("name", manifest["tool"]), manifest["tool"]
    approved = params.get("manifest_digest")  # messo da Girder alla consegna, non al lancio
    if approved is None:
        if fallback:
            return fallback(ctx, params)
        raise RuntimeError(f"The {tool} manifest is not approved: approve it in the admin page (Workers, Test)")
    if approved != digest(manifest):
        raise RuntimeError(f"The {tool} manifest of this worker differs from the approved one: "
                           "approve it again in the admin page (Workers, Test)")
    inputs = params.get("inputs") or []
    if not inputs:
        raise ValueError("no input")
    pl, sl = params["participant_label"], params.get("session_label")
    # difesa in profondita': i valori finiscono in percorsi e nel comando
    if not _LABEL.fullmatch(str(pl)) or (sl and not _LABEL.fullmatch(str(sl))):
        raise ValueError("invalid label")
    if any(it["datatype"] not in DATATYPES for it in inputs):
        raise ValueError("invalid input")
    modalities = set(manifest["inputs"]["modalities"])
    for it in inputs:
        if it["modality"] not in modalities:
            log.warning("input %s has a modality %s does not handle, skipped", it["item_id"], tool)
    inputs = [it for it in inputs if it["modality"] in modalities]
    if not inputs:
        raise ValueError(f"no input handled by {name}")
    default = manifest.get("params", {}).get("timeout", {}).get("default", 1800)
    timeout = min(int(params.get("timeout", default)), MAX_TIMEOUT)

    base = Path(ctx.tmpdir)
    dirs = {"input_dir": base / "input", "output_dir": base / "output", "work_dir": base / "work"}
    for d in dirs.values():
        d.mkdir()
    (dirs["input_dir"] / "dataset_description.json").write_text(
        json.dumps({"Name": manifest["title"], "BIDSVersion": "1.6.0", "DatasetType": "raw"}))
    ctx.progress(5, 100, "Downloading the inputs")
    inputs = _download_bids(ctx, inputs, dirs["input_dir"], pl, sl)

    values = {**{k: str(v) for k, v in dirs.items()}, "participant": str(pl), "session": str(sl or "")}
    cmd = [arg.format_map(values) for arg in manifest["command"]]
    with ctx.open_tool_log() as out_log:  # su file, non pipe: niente stallo
        proc = subprocess.Popen(cmd, stdout=out_log, stderr=subprocess.STDOUT, start_new_session=True)
    try:
        ctx.progress(20, 100, f"{name} running")
        start, n = time.monotonic(), 0
        while proc.poll() is None:
            time.sleep(POLL_SECONDS)
            ctx.flush_tool_log()
            if time.monotonic() - start >= timeout:
                raise TimeoutError(f"{name} timeout")
            if ctx.cancelled():
                return None
            n += 1
            if n % PROGRESS_EVERY == 0:
                ctx.progress(20 + int(min(59, 60 * (time.monotonic() - start) / timeout)), 100, f"{name} running")
    finally:
        if proc.poll() is None:
            kill_proc(proc)
    ctx.flush_tool_log()
    ctx.log(f"{name} finished in {int(time.monotonic() - start)} s (exit {proc.returncode})\n")
    if proc.returncode != 0:
        raise RuntimeError(f"{name} failed (exit {proc.returncode})")

    ctx.progress(80, 100, "Uploading the results")
    out, spec = dirs["output_dir"], manifest["results"]["per_input"]
    version = tool_version(manifest["version_command"]) if manifest.get("version_command") else "unknown"
    vkey = f"{tool}_version"
    modalities, items, all_ids = {}, {}, []
    for it in inputs:
        mod = it["modality"]
        names = {"modality": mod, "stem": input_stem(it, pl, sl)}
        files = dict.fromkeys(p for g in spec["derivatives"] for p in sorted(out.glob(g.format(**names))))
        jsons = sorted(out.glob(spec["metrics"].format(**names))) if spec.get("metrics") else []
        metrics = _sanitize_floats(json.loads(jsons[0].read_text())) if jsons else {}
        if params.get("embed_report_figures"):  # figure dentro l'HTML: il report scaricato da Girder e' completo
            inline_html_reports(files, out)
        # report HTML nella radice della pipeline (layout di MRIQC, escluso da .bidsignore)
        ids = [ctx.upload_derivative(str(p), "report" if p.suffix == ".html" else it["datatype"]) for p in files]
        all_ids += ids
        modalities[mod] = metrics
        items[it["item_id"]] = {"metrics": metrics, "modality": mod, "timestamp": now_iso(),
                                vkey: version, "derivative_item_ids": ids}
    ctx.log(f"{len(all_ids)} derivatives uploaded\n")
    ctx.progress(95, 100, "Results uploaded")
    return {"results": {"modalities": modalities, "timestamp": now_iso(), vkey: version,
                        "files_count": len(inputs), "derivative_item_ids": all_ids},
            "items": items}
