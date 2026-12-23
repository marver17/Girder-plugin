"""Runner generico (F1.h): esegue un tool descritto dal suo manifest YAML (`manifests/<tool>.yaml`).

Il manifest fa parte dell'immagine del worker: il comando non arriva mai da Girder, che manda solo
valori gia' validati sulla copia del manifest approvata dall'admin (`manifest_version` nei kwargs).
Stesse regole di `mriqc.py`: solo ID nei log del processo, output del tool nel log del job e tra i
derivati, nessun processo orfano su timeout/cancellazione/errore.
"""

import fnmatch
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
from decimal import Decimal
from pathlib import Path

import yaml

from hive_worker import TASKS
from hive_worker.mriqc import _sanitize_floats, input_stem, kill_proc, now_iso
from hive_worker.report import inline_html_reports

log = logging.getLogger("hive_worker")

MANIFEST_DIR = Path(__file__).parent / "manifests"
POLL_SECONDS = 10
MAX_TIMEOUT = 23 * 3600  # il job token dura 24 h
PROGRESS_EVERY = 6
DATATYPES = {"anat", "func", "dwi", "perf"}
PLACEHOLDERS = {"input_dir", "output_dir", "work_dir", "participant", "session"}
DATASET_PLACEHOLDERS = {"input_dir", "output_dir", "work_dir"}  # mode dataset: niente etichette BIDS
MAX_ISSUES = 50  # problemi elencati nel riassunto (il report completo e' tra i derivati)
MAX_CODES = 100
_LABEL = re.compile(r"[A-Za-z0-9]+")


def _fields(text):
    return {f for _, f, _, _ in string.Formatter().parse(text) if f is not None}


def summarize_bids_validator(report, version):
    """Riassunto del report JSON di bids-validator (v2 e successivi): conteggi per gravita' e codice, i primi
    problemi (errori prima). Gli errori di validazione sono avvisi per l'utente, non un fallimento del job."""
    data = json.loads(Path(report).read_text())
    try:
        issues = [i for i in data["issues"]["issues"] if i.get("severity") != "ignore"]
        messages = data["issues"].get("codeMessages") or {}
        [i["code"] for i in issues]
    except (KeyError, TypeError, AttributeError):
        raise RuntimeError("unexpected bids-validator report format") from None
    rank = {"error": 0, "warning": 1}
    counts = {}
    for i in issues:
        key = (i.get("severity", "warning"), i["code"])
        counts[key] = counts.get(key, 0) + 1
    codes = sorted(counts.items(), key=lambda kv: (rank.get(kv[0][0], 2), -kv[1], kv[0][1]))
    summary = data.get("summary") or {}
    errors = sum(n for (sev, _), n in counts.items() if sev == "error")
    return {
        "valid": errors == 0,
        "errors": errors,
        "warnings": sum(n for (sev, _), n in counts.items() if sev == "warning"),
        "codes": [{"code": c, "severity": s, "count": n, "message": str(messages.get(c, ""))[:300]}
                  for (s, c), n in codes[:MAX_CODES]],
        "issues": [{"code": i["code"], "severity": i.get("severity"), "location": i.get("location")}
                   for i in sorted(issues, key=lambda i: rank.get(i.get("severity"), 2))[:MAX_ISSUES]],
        "files": summary.get("totalFiles"),
        "schema_version": summary.get("schemaVersion"),
        "validator_version": version,
        "timestamp": now_iso(),
    }


SUMMARIES = {"bids_validator": summarize_bids_validator}


def _generic_params(manifest):
    """Parametri del manifest usabili come segnaposto nel comando (`modality` e `timeout` li usa il server)."""
    return {k: v for k, v in (manifest.get("params") or {}).items() if k not in ("modality", "timeout")}


def _param_args(manifest, sent):
    """{nome: testo} dei parametri generici: valori gia' validati da Girder, qui si ricontrollano tipo e limiti
    (un job accodato col manifest vecchio puo' arrivare dopo una riapprovazione piu' stretta)."""
    out = {}
    for name, spec in _generic_params(manifest).items():
        value = sent.get(name, spec["default"])
        kind = {"enum": str, "boolean": bool, "integer": int, "float": (int, float)}[spec["type"]]
        if (not isinstance(value, kind) or (kind is not bool and isinstance(value, bool))
                or (spec["type"] == "enum" and value not in spec["values"])
                or ("min" in spec and not spec["min"] <= value <= spec["max"])):  # falso anche per nan
            raise ValueError(f"invalid parameter {name}")
        if spec["type"] == "float":  # mai notazione scientifica; + 0.0 toglie il segno a -0.0
            text = format(Decimal(repr(float(value) + 0.0)), "f")
            out[name] = text.rstrip("0").rstrip(".") if "." in text else text
        else:
            out[name] = str(value).lower() if isinstance(value, bool) else str(value)
    return out


def load_manifests(directory=MANIFEST_DIR):
    """{tool: manifest} dai file YAML. Segnaposto sconosciuti nel comando o glob dei risultati non
    relative (o con segnaposto diversi da {modality} e {stem}) bloccano l'avvio, non un job dopo ore di calcolo."""
    out = {}
    for path in sorted(Path(directory).glob("*.yaml")):
        m = yaml.safe_load(path.read_text())
        dataset = (m.get("inputs") or {}).get("mode") == "dataset"
        allowed = DATASET_PLACEHOLDERS if dataset else PLACEHOLDERS | set(_generic_params(m))
        for arg in m["command"]:
            if _fields(arg) - allowed:
                raise ValueError(f"{path.name}: unknown placeholders {sorted(_fields(arg) - allowed)}")
        if dataset:
            spec = m["results"]["dataset"]
            if _fields(spec["report"]) or spec["report"].startswith("/") or ".." in spec["report"] \
                    or spec.get("summary") not in (None, *SUMMARIES):
                raise ValueError(f"{path.name}: invalid results.dataset")
            out[m["tool"]] = m
            continue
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


def _run_command(ctx, manifest, values, timeout):
    """Esegue il comando del manifest; False se il job e' stato cancellato. Codici di uscita accettati:
    `exit_codes` del manifest (default [0]; bids-validator esce con 16 quando trova errori)."""
    name = manifest.get("name", manifest["tool"])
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
                return False
            n += 1
            if n % PROGRESS_EVERY == 0:
                ctx.progress(20 + int(min(59, 60 * (time.monotonic() - start) / timeout)), 100, f"{name} running")
    finally:
        if proc.poll() is None:
            kill_proc(proc)
    ctx.flush_tool_log()
    ctx.log(f"{name} finished in {int(time.monotonic() - start)} s (exit {proc.returncode})\n")
    if proc.returncode not in manifest.get("exit_codes", [0]):
        raise RuntimeError(f"{name} failed (exit {proc.returncode})")
    return True


def _safe_name(name):
    """Un componente di percorso: niente separatori, '.' o '..' (i nomi arrivano da Girder)."""
    return bool(name) and name not in (".", "..") and not any(c in name for c in "/\\\0")


def _excluded(rel, exclude):
    return any(fnmatch.fnmatchcase(rel, pattern) for pattern in exclude)


def _download_dataset(ctx, folder_id, dest, exclude):
    """Il sottoalbero della cartella in `dest`, con i nomi dei file (dopo la promozione un item contiene
    .nii.gz e .json). Salta i percorsi in `exclude` (glob sul percorso relativo), i nomi non sicuri, i
    duplicati e i file link (nessun byte da scaricare). Ritorna il numero di file scaricati."""
    done, todo = 0, [(folder_id, Path(dest), "")]
    while todo:
        fid, path, rel = todo.pop()
        for sub in ctx.gc.listFolder(fid, parentFolderType="folder"):
            sub_rel = f"{rel}{sub['name']}"
            if not _safe_name(sub["name"]):
                log.warning("folder %s has an unsafe name, skipped", sub["_id"])
            elif not _excluded(sub_rel, exclude):
                todo.append((sub["_id"], path / sub["name"], sub_rel + "/"))
        if ctx.cancelled():
            return done
        for item in ctx.gc.listItem(fid):
            for f in ctx.gc.listFile(item["_id"]):
                target = path / f["name"]
                if not _safe_name(f["name"]) or _excluded(f"{rel}{f['name']}", exclude):
                    continue
                if f.get("linkUrl") or target.exists() or any(t[1] == target for t in todo):
                    log.warning("file %s is a link, a duplicate or clashes with a folder, skipped", f["_id"])
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                with open(target, "wb") as out:
                    for chunk in ctx.gc.downloadFileAsIterator(f["_id"]):
                        out.write(chunk)
                done += 1
                if done % 50 == 0:
                    ctx.progress(10, 100, f"Downloading the dataset ({done} files)")
    return done


def _run_dataset(ctx, params, manifest):
    """Mode dataset (I4): scarica l'intera cartella bersaglio, esegue il tool, carica il report e un
    riassunto. Il risultato va su /target/results (corpo `{"results": ...}`)."""
    name, tool = manifest.get("name", manifest["tool"]), manifest["tool"]
    target = params.get("target") or {}
    if not target.get("folder_id"):
        raise ValueError("no target folder")
    base = Path(ctx.tmpdir)
    free = shutil.disk_usage(base).free
    if int(target.get("size") or 0) > free * 0.9:
        raise RuntimeError(f"Not enough disk space on the worker for the dataset ({target.get('size')} bytes)")
    default = manifest.get("params", {}).get("timeout", {}).get("default", 1800)
    timeout = min(int(params.get("timeout") or default), MAX_TIMEOUT)
    dirs = {"input_dir": base / "input", "output_dir": base / "output", "work_dir": base / "work"}
    for d in dirs.values():
        d.mkdir()
    ctx.progress(5, 100, "Downloading the dataset")
    n = _download_dataset(ctx, target["folder_id"], dirs["input_dir"], manifest["inputs"].get("exclude") or [])
    if ctx.cancelled():
        return None
    ctx.log(f"{n} files downloaded\n")
    if not _run_command(ctx, manifest, {k: str(v) for k, v in dirs.items()}, timeout):
        return None

    ctx.progress(80, 100, "Uploading the results")
    spec = manifest["results"]["dataset"]
    reports = sorted(dirs["output_dir"].glob(spec["report"]))
    if not reports:
        raise RuntimeError(f"{name} wrote no report")
    version = tool_version(manifest["version_command"]) if manifest.get("version_command") else "unknown"
    results = SUMMARIES[spec["summary"]](reports[0], version) if spec.get("summary") else {"timestamp": now_iso()}
    results[f"{tool}_version"] = version  # Girder lo mette in GeneratedBy.Version del derivato
    results["report_uploaded"] = True
    for report in reports:
        try:  # un report oltre il limite di Girder (413) non deve buttare il riassunto gia' calcolato
            ctx.upload_target_file(str(report), "reports")
        except Exception as exc:  # noqa: BLE001
            log.warning("report upload failed: %s", type(exc).__name__)
            results["report_uploaded"] = False
    ctx.progress(95, 100, "Results uploaded")
    return {"results": results}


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
    if manifest["inputs"]["mode"] == "dataset":
        return _run_dataset(ctx, params, manifest)
    inputs = params.get("inputs") or []
    if not inputs:
        raise ValueError("no input")
    pl, sl = params["participant_label"], params.get("session_label")
    # difesa in profondita': i valori finiscono in percorsi e nel comando
    if not _LABEL.fullmatch(str(pl)) or (sl and not _LABEL.fullmatch(str(sl))):
        raise ValueError("invalid label")
    if any(it["datatype"] not in DATATYPES for it in inputs):
        raise ValueError("invalid input")
    param_args = _param_args(manifest, params.get("params") or {})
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

    values = {**{k: str(v) for k, v in dirs.items()}, "participant": str(pl), "session": str(sl or ""),
              **param_args}
    if not _run_command(ctx, manifest, values, timeout):
        return None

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
