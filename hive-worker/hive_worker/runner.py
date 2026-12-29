"""Runner generico (F1.h): esegue un tool descritto dal suo manifest YAML (`manifests/<tool>.yaml`).

Il manifest fa parte dell'immagine del worker: il comando non arriva mai da Girder, che manda solo
valori gia' validati sulla copia del manifest approvata dall'admin (`manifest_version` nei kwargs).
Stesse regole di `mriqc.py`: solo ID nei log del processo, output del tool nel log del job e tra i
derivati, nessun processo orfano su timeout/cancellazione/errore.
"""

import csv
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
from collections import Counter
from decimal import Decimal
from pathlib import Path

import yaml

from hive_worker import TASKS, check_version, clean_env, freesurfer_stats, limits, lstai_results
from hive_worker import run_version as tool_version
from hive_worker.mriqc import (
    _fetch,
    download_metadata,
    input_stem,
    kill_proc,
    log_command,
    now_iso,
    pick_metrics,
    read_metrics,
    report_figures,
    upload_run_config,
)
from hive_worker.report import inline_html_reports

log = logging.getLogger("hive_worker")

# WORKER_MANIFEST_DIR: i manifest dell'immagine di un tool o di una suite, senza toccare il codice
MANIFEST_DIR = Path(os.environ.get("WORKER_MANIFEST_DIR") or Path(__file__).parent / "manifests")
THREAD_VARS = ("OMP_NUM_THREADS", "ITK_GLOBAL_DEFAULT_NUMBER_OF_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS")
POLL_SECONDS = 10
MAX_TIMEOUT = 23 * 3600  # il job token dura 24 h
PROGRESS_EVERY = 6
DATATYPES = {"anat", "func", "dwi", "perf"}
OUTPUT_DATATYPES = DATATYPES | {"fmap", "pet"}  # results.files: il datatype e' quello dell'input
PLACEHOLDERS = {"input_dir", "output_dir", "work_dir", "participant", "session"}
TREE_PLACEHOLDERS = PLACEHOLDERS | {"subject"}  # mode roles: nome della cartella del soggetto
DATASET_PLACEHOLDERS = {"input_dir", "output_dir", "work_dir"}  # mode dataset: niente etichette BIDS
MAX_ISSUES = 50  # problemi elencati nel riassunto (il report completo e' tra i derivati)
MAX_CODES = 100
_LABEL = re.compile(r"[A-Za-z0-9]+")
_MIN_VERSION = re.compile(r"\d{1,9}(\.\d{1,9}){0,3}")  # come Girder (manifest._MIN_VERSION_RE)
_CLI = re.compile(r"[A-Za-z0-9@][A-Za-z0-9._-]{0,63}")  # come Girder (manifest._CLI_RE)
_SUITE = re.compile(r"[a-z][a-z0-9_-]{0,31}")
SUITE_GROUPS = ("bias-correction", "brain-extraction", "registration", "segmentation", "diffusion",
                "quality-control", "surface", "lesion", "statistics",
                "conversion", "other")  # come Girder (manifest.SUITE_GROUPS)
_FLAG = re.compile(r"-{1,2}[A-Za-z0-9][A-Za-z0-9_-]*")
_TREE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,254}")  # come Girder (rest._TREE_NAME_RE)
TREE_MAX_DEPTH = 6  # cartelle dentro quella del soggetto
_SOURCE = re.compile(r"sub-[A-Za-z0-9]+/(ses-[A-Za-z0-9]+/)?[a-z]+/[A-Za-z0-9_-]+\.nii(\.gz)?")
MAX_FILE_BYTES = 100 * 1024 * 1024  # limite dei derivati di Girder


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
TREE_SUMMARIES = {"freesurfer_stats": freesurfer_stats.collect}
FILE_SUMMARIES = {"lstai_lesions": lstai_results.collect}
DISCLAIMER = "Research result, not a diagnosis."
# nome in coda a sub-<pl>_ses-<sl>_, o con `{entities}_` al suo posto; come Girder (manifest._OUTPUT_NAME_RE)
_OUTPUT_NAME = re.compile(r"(\{entities\}_)?(?:[A-Za-z0-9_-]|\{suffix\}){1,100}"
                          r"\.(nii\.gz|tsv|h5|mat|json|bval|bvec|txt|mgz|stats|annot|label|lta|csv)")


def _is_flag(spec):
    return spec["type"] == "flags" or bool(spec.get("as_flag")) or "flag" in spec


def _generic_params(manifest):
    """Parametri del manifest usabili come segnaposto nel comando (`modality` e `timeout` li usa il server;
    quelli a flag sono appesi in coda)."""
    return {k: v for k, v in (manifest.get("params") or {}).items()
            if k not in ("modality", "timeout") and not _is_flag(v)}


def _text(name, spec, value):
    """Il valore come argomento. Gia' validato da Girder, qui si ricontrollano tipo e limiti (un job
    accodato col manifest vecchio puo' arrivare dopo una riapprovazione piu' stretta)."""
    kind = {"enum": str, "boolean": bool, "integer": int, "float": (int, float)}[spec["type"]]
    if (not isinstance(value, kind) or (kind is not bool and isinstance(value, bool))
            or (spec["type"] == "enum" and value not in spec["values"])
            or ("min" in spec and not spec["min"] <= value <= spec["max"])):  # falso anche per nan
        raise ValueError(f"invalid parameter {name}")
    if spec["type"] == "float":  # mai notazione scientifica; + 0.0 toglie il segno a -0.0
        text = format(Decimal(repr(float(value) + 0.0)), "f")
        return text.rstrip("0").rstrip(".") if "." in text else text
    return str(value).lower() if isinstance(value, bool) else str(value)


def _param_args(manifest, sent):
    """{nome: testo} dei parametri usati come segnaposto."""
    return {name: _text(name, spec, sent.get(name, spec["default"]))
            for name, spec in _generic_params(manifest).items()}


def _within_limits(spec, value):
    """`limit: cpus|memory_gb`: senza valore vale la risorsa del contenitore, con un valore non la supera."""
    if spec.get("limit") not in ("cpus", "memory_gb") or isinstance(value, bool) or (
            value is not None and not (isinstance(value, (int, float)) and spec["min"] <= value <= spec["max"])):
        return value  # un valore non valido resta tale: lo rifiuta _text, non lo si corregge in silenzio
    found = limits.cpus() if spec["limit"] == "cpus" else limits.memory_gb()
    if found is None:
        return value
    found = max(spec["min"], min(found, spec["max"]))
    # GB interi anche per i float: MRIQC rifiuta --mem-gb 9.9 (KeyError), e per difetto si resta sotto il limite
    if spec["type"] == "integer" or spec["limit"] == "memory_gb":
        found = int(found)
    return found if value is None else min(value, found)


def _flag_args(manifest, sent, ctx=None):
    """Argomenti dei parametri a flag, nell'ordine del manifest."""
    out = []
    for name, spec in (manifest.get("params") or {}).items():
        if name in ("modality", "timeout") or not _is_flag(spec):
            continue
        value = _within_limits(spec, sent.get(name, spec.get("default")))
        if ctx and value != sent.get(name, spec.get("default")):  # riproducibilita': lo storico ha il valore chiesto
            ctx.log(f"{name}: {sent.get(name, spec.get('default'))} -> {value} (worker container limit)\n")
        if value is None:  # optional assente
            continue
        if ctx and spec.get("limit"):
            ctx.resources[name] = value
        if spec["type"] == "flags":
            if not isinstance(value, list) or not all(v in spec["allowed"] for v in value):
                raise ValueError(f"invalid parameter {name}")
            out += [v for v in value if v not in out]
            continue
        text = _text(name, spec, value)
        if spec.get("as_flag"):
            out.append(text)
        elif spec["type"] == "boolean":
            out += [spec["flag"]] if value else []
        else:
            out += [spec["flag"], text]
    return out


def _check_flags(path, manifest):
    flags = []
    for spec in (manifest.get("params") or {}).values():
        flags += [spec["flag"]] if "flag" in spec else []
        flags += spec.get("allowed", []) + (spec.get("values", []) if spec.get("as_flag") else [])
    for role in (manifest.get("inputs") or {}).get("roles", {}).values():
        flags += [role["flag"], *([role["after"]] if role.get("after") else [])]
    if not all(isinstance(f, str) and _FLAG.fullmatch(f) for f in flags):
        raise ValueError(f"{path.name}: invalid flag")


def load_manifests(directory=MANIFEST_DIR):
    """{tool: manifest} dai file YAML. Segnaposto sconosciuti nel comando o glob dei risultati non
    relative (o con segnaposto diversi da {modality} e {stem}) bloccano l'avvio, non un job dopo ore di calcolo."""
    if not Path(directory).is_dir():
        raise ValueError(f"manifest directory not found: {directory}")
    out = {}
    for path in sorted(Path(directory).glob("*.yaml")):
        m = yaml.safe_load(path.read_text())
        if m["tool"] in out:
            raise ValueError(f"{path.name}: tool {m['tool']} is declared twice")
        suite = m.get("suite")
        if suite is not None and not (isinstance(suite, dict) and set(suite) <= {"id", "title", "group"}
                                      and _SUITE.fullmatch(str(suite.get("id"))) and suite.get("title")
                                      and suite.get("group", "other") in SUITE_GROUPS):
            raise ValueError(f"{path.name}: invalid suite")
        if any(p.get("advanced", True) is not True for p in (m.get("params") or {}).values()):
            raise ValueError(f"{path.name}: advanced must be true or absent")
        mode = (m.get("inputs") or {}).get("mode")
        dataset = mode == "dataset"
        allowed = DATASET_PLACEHOLDERS if dataset else \
            (TREE_PLACEHOLDERS if mode == "roles" else PLACEHOLDERS) | set(_generic_params(m))
        cli = m.get("cli")
        if cli is not None and not (isinstance(cli, str) and _CLI.fullmatch(cli)):
            raise ValueError(f"{path.name}: invalid cli name")
        _check_flags(path, m)
        minimum = m.get("min_version")
        if minimum is not None and not (isinstance(minimum, str) and _MIN_VERSION.fullmatch(minimum)
                                        and m.get("version_command")):
            raise ValueError(f"{path.name}: min_version must be a quoted version and needs version_command")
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
        if mode == "roles":
            files = m["results"].get("files")
            if files is not None:
                if files.get("summary") not in (None, *FILE_SUMMARIES) or not all(
                        _OUTPUT_NAME.fullmatch(o["name"]) and not o["path"].startswith("/") and ".." not in o["path"]
                        for o in files["outputs"]):
                    raise ValueError(f"{path.name}: invalid results.files")
            elif m["results"]["tree"].get("summary") not in (None, *TREE_SUMMARIES):
                raise ValueError(f"{path.name}: invalid results.tree")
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
    params = manifest.get("params")
    if isinstance(params, dict):  # `advanced` e' solo dell'interfaccia: non cambia argv ne' l'impronta
        manifest = {**manifest, "params": {
            name: {k: v for k, v in p.items() if k != "advanced"} if isinstance(p, dict) else p
            for name, p in params.items()}}
    raw = json.dumps(manifest, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(raw.encode()).hexdigest()


MANIFESTS = load_manifests()


def install(manifests=None):
    """Runner generico per i tool con `runner: generic`; il task Python registrato resta il ripiego
    finche' l'admin non approva il manifest.
    shortcut: runner e mriqc.py duplicano download e poll; togliere mriqc.py dopo un periodo di parita' in produzione."""
    for tool, m in (MANIFESTS if manifests is None else manifests).items():
        if m.get("runner", "generic") == "generic":  # default come in Girder
            TASKS[tool] = functools.partial(run_manifest, manifest=m, fallback=TASKS.get(tool))


def _download_nifti(ctx, file_id, nii):
    """Il file in `nii` (.nii.gz), compresso se non lo era."""
    nii.parent.mkdir(parents=True, exist_ok=True)
    with open(nii, "wb") as f:
        for chunk in ctx.download(file_id):
            f.write(chunk)
    with open(nii, "rb") as f:
        gz = f.read(2) == b"\x1f\x8b"
    if not gz:
        tmp = nii.with_name(nii.name + ".tmp")
        with open(nii, "rb") as src, gzip.open(tmp, "wb") as g:
            shutil.copyfileobj(src, g)
        os.replace(tmp, nii)


def _download_bids(ctx, inputs, inp, pl, sl):
    """Input in `inp/sub-<pl>/[ses-<sl>/]<datatype>/<nome BIDS>.nii.gz`; stesso nome due volte: il primo."""
    done = []
    for it in inputs:
        dest = inp / f"sub-{pl}" / (f"ses-{sl}" if sl else "") / it["datatype"]
        nii = dest / f"{input_stem(it, pl, sl)}.nii.gz"
        if nii.exists():
            log.warning("input %s duplicated, skipped", it["item_id"])
            continue
        _download_nifti(ctx, it["file_id"], nii)
        done.append(it)
        ctx.progress(5 + 15 * len(done) // len(inputs), 100, "Downloading the inputs")
    return done


def _thread_env(manifest):
    """Thread dei comandi di una suite = CPU del contenitore (non del nodo), salvo le variabili gia' fissate
    dall'immagine o dal deploy; il comando del manifest puo' sovrascriverle con `env NOME=valore`. Non per i tool
    senza `suite` ne' per chi ha gia' un parametro `limit: cpus` (recon-all): i loro risultati non cambiano."""
    own = any(p.get("limit") == "cpus" for p in (manifest.get("params") or {}).values())
    cpus = limits.cpus() if manifest.get("suite") and not own else None
    return {key: str(cpus) for key in THREAD_VARS if key not in os.environ} if cpus else {}


def _run_command(ctx, manifest, values, timeout, extra=()):
    """Esegue il comando del manifest; False se il job e' stato cancellato. Codici di uscita accettati:
    `exit_codes` del manifest (default [0]; bids-validator esce con 16 quando trova errori)."""
    name = manifest.get("name", manifest["tool"])
    cmd = [arg.format_map(values) for arg in manifest["command"]] + list(extra)
    # nel log: etichette mascherate e segnaposto al posto delle cartelle (anche nei file passati per ruolo)
    masked = {**values, "participant": "***", "session": "***" if values.get("session") else "", "subject":
              "sub-***_ses-***" if values.get("session") else "sub-***",
              **{k: f"{{{k}}}" for k in DATASET_PLACEHOLDERS}}
    shown = [arg.format_map(masked) for arg in manifest["command"]]
    for arg in extra:
        for key in DATASET_PLACEHOLDERS:
            arg = arg.replace(values[key], f"{{{key}}}")
        shown.append(arg)
    with ctx.open_tool_log() as out_log:  # su file, non pipe: niente stallo
        log_command(out_log, shown)
        proc = subprocess.Popen(cmd, stdout=out_log, stderr=subprocess.STDOUT, start_new_session=True,
                                env=clean_env() | _thread_env(manifest))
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


def _download_dataset(ctx, folder_id, dest, exclude, include=None):
    """Il sottoalbero della cartella in `dest`, con i nomi dei file (dopo la promozione un item contiene
    .nii.gz e .json). Salta i percorsi in `exclude` (glob sul percorso relativo), i nomi non sicuri, i
    duplicati e i file link (nessun byte da scaricare); con `include` scarica solo i percorsi che vi corrispondono.
    Ritorna il numero di file scaricati."""
    done, todo = 0, [(folder_id, Path(dest), "")]
    while todo:
        fid, path, rel = todo.pop()
        content = ctx.list_folder(fid)
        for sub in content["folders"]:
            sub_rel = f"{rel}{sub['name']}"
            if not _safe_name(sub["name"]):
                log.warning("folder %s has an unsafe name, skipped", sub["_id"])
            elif not _excluded(sub_rel, exclude):
                todo.append((sub["_id"], path / sub["name"], sub_rel + "/"))
        if ctx.cancelled():
            return done
        for f in content["files"]:
            target = path / f["name"]
            if not _safe_name(f["name"]) or _excluded(f"{rel}{f['name']}", exclude) \
                    or (include and not _excluded(f"{rel}{f['name']}", include)):
                continue
            if f["link"] or target.exists() or any(t[1] == target for t in todo):
                log.warning("file %s is a link, a duplicate or clashes with a folder, skipped", f["_id"])
                continue
            _fetch(ctx, f["_id"], target)
            done += 1
            if done % 50 == 0:
                ctx.progress(10, 100, f"Downloading the dataset ({done} files)")
    return done


def _download_derivative(ctx, folder_id, pipeline, inp, out):
    """Analisi di gruppo (`inputs.derivative`): in `out` solo gli IQM parquet (quelli che legge MRIQC 26) di
    derivatives/<pipeline> nella radice del dataset: derivati scritti altrove (radice esplicita) non entrano;
    in `inp` il dataset_description.json e, per ogni IQM, un NIfTI vuoto con lo stesso nome (MRIQC indicizza il
    dataset anche per il gruppo, ma legge solo gli IQM: le immagini non servono)."""
    fid = folder_id
    for name in ("derivatives", pipeline):
        fid = next((f["_id"] for f in ctx.list_folder(fid)["folders"] if f["name"] == name), None)
        if not fid:
            raise RuntimeError(f"No {pipeline} results in this dataset: rerun the sessions with MRIQC 26")
    _download_dataset(ctx, fid, out, [], include=["sub-*+iqms.parquet"])
    for f in ctx.list_folder(folder_id)["files"]:
        if f["name"] == "dataset_description.json":
            _fetch(ctx, f["_id"], inp / f["name"])
    found = [p for p in out.glob("sub-*/**/sub-*+iqms.parquet") if p.parent.name in DATATYPES]
    for p in found:
        stub = inp / p.relative_to(out).parent / f"{p.stem.removesuffix('+iqms')}.nii.gz"
        stub.parent.mkdir(parents=True, exist_ok=True)
        stub.touch()
    if not found:
        raise RuntimeError(f"No {pipeline} metrics (*+iqms.parquet) in this dataset: "
                           "rerun the sessions with MRIQC 26")
    return len(found)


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
    derivative = manifest["inputs"].get("derivative")
    if derivative:  # la variante la sceglie Girder: solo `<pipeline>` o `<pipeline>-<nome>`
        chosen = str(params.get("derivative") or derivative)
        if not re.fullmatch(rf"{re.escape(derivative)}(-[A-Za-z0-9]+)?", chosen):
            raise ValueError("invalid derivative")
        derivative = chosen
        n = _download_derivative(ctx, target["folder_id"], derivative, dirs["input_dir"], dirs["output_dir"])
    else:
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
            # risultati di gruppo: nella radice di derivatives/<pipeline>, come li scrive il tool
            ctx.upload_target_file(str(report), "root" if derivative else "reports")
        except Exception as exc:  # noqa: BLE001
            log.warning("report upload failed: %s", type(exc).__name__)
            results["report_uploaded"] = False
    upload_run_config(ctx, dirs["output_dir"])
    ctx.progress(95, 100, "Results uploaded")
    return {"results": results}


def _keep_days():
    """FREESURFER_KEEP_DAYS, default 2; sotto 1 giorno vale 1 (uno 0 per errore cancellerebbe subito tutto)."""
    try:
        return max(1.0, float(os.environ.get("FREESURFER_KEEP_DAYS") or 2))
    except ValueError:
        return 2.0


def purge_subjects(current_session=None):
    """Cancella le cartelle dei soggetti tenute in DIADEMA_SUBJECTS_DIR (dati dei pazienti) non usate da
    FREESURFER_KEEP_DAYS giorni (default 2, minimo 1), per mtime. Solo dentro le cartelle delle sessioni
    (24 esadecimali), mai quella della sessione del job che parte: una ripresa la sta per usare."""
    root = os.environ.get("DIADEMA_SUBJECTS_DIR")
    if not root or not os.path.isdir(root):
        return
    limit = time.time() - _keep_days() * 86400
    for session in Path(root).iterdir():
        if not re.fullmatch(r"[0-9a-f]{24}(-[A-Za-z0-9]+)?(\.[a-z0-9_-]+)?", session.name) or session.name == current_session \
                or session.is_symlink() or not session.is_dir():
            continue
        for subject in session.iterdir():
            if not subject.is_symlink() and subject.is_dir() and subject.stat().st_mtime < limit:
                shutil.rmtree(subject, ignore_errors=True)
        if not any(session.iterdir()):
            session.rmdir()


def _tree_files(root, exclude):
    """(file, percorso relativo) della cartella prodotta, piu' quanti saltati per categoria (link, name, size,
    other). I link a file si seguono solo se restano dentro la cartella (mai portare fuori, per esempio, la
    licenza)."""
    out, skipped, real_root = [], Counter(), root.resolve()
    for folder, _, names in os.walk(root):  # non segue i link a cartelle
        for name in sorted(names):
            path = Path(folder) / name
            rel = path.relative_to(root)
            if _excluded(rel.as_posix(), exclude):
                continue
            real = path.resolve()
            if not real.is_file() or real_root not in real.parents:
                skipped["link" if path.is_symlink() else "other"] += 1
            elif not all(_TREE_NAME.fullmatch(p) for p in rel.parts):
                skipped["name"] += 1
            elif real.stat().st_size > MAX_FILE_BYTES:
                skipped["size"] += 1
            elif len(rel.parts) > TREE_MAX_DEPTH + 1:  # cartelle troppo annidate
                skipped["other"] += 1
            else:
                out.append((path, rel))
    return out, skipped


def _is_report(rel):
    """I file di stats (stats/, o .stats e .csv nella radice come SAMSEG) e il log principale: caricati sempre,
    e gli unici elencati nei risultati."""
    return rel.parts[0] == "stats" or rel.as_posix() == "scripts/recon-all.log" \
        or (len(rel.parts) == 1 and rel.suffix in (".stats", ".csv"))


def _run_tree(ctx, params, manifest, timeout):
    """Mode roles: un file per ruolo passato col suo flag; il risultato e' l'intera cartella del soggetto."""
    name, tool = manifest.get("name", manifest["tool"]), manifest["tool"]
    inputs_spec, files_spec = manifest["inputs"], manifest["results"].get("files")
    spec = manifest["results"].get("tree")
    pl, sl = params["participant_label"], params.get("session_label")
    session_id = str(params.get("session_id") or "")
    inputs = params.get("inputs") or []
    # difesa in profondita': i valori finiscono in percorsi e nel comando
    if not _LABEL.fullmatch(str(pl)) or (sl and not _LABEL.fullmatch(str(sl))) \
            or not re.fullmatch(r"[0-9a-f]{24}", session_id):
        raise ValueError("invalid label")
    if not inputs or any(it.get("role") not in inputs_spec["roles"] for it in inputs):
        raise ValueError("invalid input")
    if len({it["role"] for it in inputs if inputs_spec["roles"][it["role"]].get("after")}) > 1:
        raise ValueError("only one of the pial surface inputs (T2 or FLAIR) can be used")
    resume = inputs_spec.get("resume") or {}
    sent = params.get("params") or {}
    values, flags = _param_args(manifest, sent), _flag_args(manifest, sent, ctx)
    resuming = bool(set(flags) & set(resume.get("flags") or []))
    keep = sent.get("keep_subject_dir") is True and "keep_subject_dir" in (manifest.get("params") or {})
    given = {it["role"] for it in inputs}
    skipped_roles = resume.get("skip_roles") or [] if resuming else []
    missing = [r for r, s in inputs_spec["roles"].items() if s.get("min") and r not in given | set(skipped_roles)]
    if missing:
        raise ValueError(f"missing input: {', '.join(missing)}")

    subject = f"sub-{pl}" + (f"_ses-{sl}" if sl else "")
    base = Path(ctx.tmpdir)
    # per sessione Girder: due dataset con lo stesso sub/ses non devono mai condividere la cartella
    # e per variante (F4): una ripresa non deve riusare il soggetto calcolato con altri parametri
    variant = str(params.get("variant") or "")
    if variant and not _LABEL.fullmatch(variant):
        raise ValueError("invalid variant")
    session_dir = f"{session_id}-{variant}" if variant else session_id
    # il volume dei soggetti solo per chi dichiara keep_subject_dir; la cartella porta il nome del tool: un altro
    # comando della suite sulla stessa sessione non deve mai rimuovere il soggetto tenuto
    declares = "keep_subject_dir" in (manifest.get("params") or {})
    root = os.environ.get("DIADEMA_SUBJECTS_DIR") if declares else None
    kept = f"{session_dir}.{tool}"
    subjects = Path(root or base / "subjects") / kept
    subject_dir = subjects / subject
    old = Path(root or base) / session_dir / subject  # tenuta da un worker precedente (senza nome del tool)
    if tool == "freesurfer" and root and old.is_dir() and not subject_dir.exists():
        subjects.mkdir(parents=True, exist_ok=True)
        old.rename(subject_dir)
        os.utime(subject_dir)  # in uso da ora: la purga di un altro job non la deve vedere scaduta
    purge_subjects(kept)  # dopo lo spostamento: la cartella vecchia, scaduta, verrebbe cancellata
    if resuming and not subject_dir.is_dir():
        raise RuntimeError(f"This stage needs the outputs of a previous run of the session on this worker: run "
                           f"{name} -all or -autorecon1 first with keep_subject_dir")

    ctx.progress(5, 100, "Downloading the inputs")
    args, passed = [], 0
    for role, role_spec in inputs_spec["roles"].items():
        files = [it for it in inputs if it["role"] == role]
        if resuming and role in (resume.get("skip_roles") or []):
            continue
        for n, it in enumerate(files):
            nii = base / "input" / f"{role}_{n}.nii.gz"
            _download_nifti(ctx, it["file_id"], nii)
            args += [role_spec["flag"], str(nii)]
            passed += 1
        if files and role_spec.get("after"):
            args.append(role_spec["after"])

    dirs = {"input_dir": base / "input", "output_dir": base / "output", "work_dir": subjects}
    for d in dirs.values():
        d.mkdir(parents=True, exist_ok=True)
    if not resuming:
        shutil.rmtree(subject_dir, ignore_errors=True)  # recon-all rifiuta -i su un soggetto esistente
    if files_spec:  # recon-all vuole crearsela; gli altri tool la trovano pronta
        subject_dir.mkdir()
    done = oversize = False
    try:
        values.update({**{k: str(v) for k, v in dirs.items()}, "participant": str(pl),
                       "session": str(sl or ""), "subject": subject})
        if not _run_command(ctx, manifest, values, timeout, args + flags):
            return None
        ctx.progress(80, 100, "Uploading the results")
        if files_spec:
            return _upload_files(ctx, params, manifest, subject_dir)
        version = tool_version(manifest["version_command"]) if manifest.get("version_command") else "unknown"
        summary = TREE_SUMMARIES[spec["summary"]](subject_dir) if spec.get("summary") else {}
        # recon-all puo' uscire con 0 senza aver prodotto nulla; le fasi intermedie non scrivono statistiche
        if set(flags) & set(spec.get("require_summary") or []) and not summary.get("metrics"):
            raise RuntimeError(f"{name} finished with no statistics in the results: check the log")
        if summary:
            (subject_dir / "stats").mkdir(parents=True, exist_ok=True)
            (subject_dir / "stats" / f"{spec['summary']}.json").write_text(json.dumps(summary["stats"], indent=2))
        files, skipped = _tree_files(subject_dir, spec.get("exclude") or [])
        total = sum(path.stat().st_size for path, _ in files)
        oversize = total > spec["max_mb"] * 1024 * 1024
        if oversize:
            message = (f"The output is {total // 1024 ** 2} MB, over the {spec['max_mb']} MB limit: only statistics "
                       "and log were uploaded and " + (
                           f"the subject folder is kept on the worker for {_keep_days():g} days" if keep else
                           "the subject folder was removed from the worker (to keep it, run again with "
                           "keep_subject_dir)"))
            ctx.log(message + "\n")
            files = [f for f in files if _is_report(f[1])]
        report_ids = []
        for n, (path, rel) in enumerate(files, 1):
            item_id = ctx.upload_derivative(str(path), "tree", path=rel.parent.as_posix() if rel.parent.parts else "")
            if _is_report(rel):
                report_ids.append(item_id)
            if n % 25 == 0:
                ctx.progress(80 + 15 * n // len(files), 100, "Uploading the results")
                if ctx.cancelled():
                    return None
        if skipped:  # solo conteggi: i nomi dei file non vanno nel log
            why = {"link": "link broken or outside the folder", "name": "unusual name",
                   "size": f"over {MAX_FILE_BYTES // 1024 ** 2} MB", "other": "other"}
            ctx.log(f"{sum(skipped.values())} files not uploaded ("
                    + ", ".join(f"{why[k]}: {skipped[k]}" for k in why if skipped[k]) + ")\n")
        ctx.log(f"{len(files)} files uploaded\n")
        results = {**summary, "timestamp": now_iso(), f"{tool}_version": version, "files_count": passed,
                   "tree_files": len(files), "skipped_files": sum(skipped.values()), "tree_uploaded": not oversize,
                   "derivative_item_ids": report_ids}
        if "directive" in (manifest.get("params") or {}):
            results["directive"] = sent.get("directive", manifest["params"]["directive"].get("default"))
        if oversize:
            results["message"] = message
        ctx.progress(95, 100, "Results uploaded")
        done = True
        return {"results": results, "items": {it["item_id"]: results for it in inputs}}
    finally:
        # un resume fallito non deve buttare le ore di calcolo delle fasi precedenti
        if not keep and (done or not resuming):
            shutil.rmtree(subject_dir, ignore_errors=True)
        elif subject_dir.is_dir():
            os.utime(subject_dir)  # la scadenza parte dall'ultimo uso


def _upload_files(ctx, params, manifest, out_dir):
    """results.files: gli output dichiarati, rinominati in BIDS-Derivatives e caricati nel datatype del primo
    input (ordine dei ruoli del manifest), da cui vengono anche `{entities}` e `{suffix}`. Prima si
    controlla tutto (obbligatori e riassunto), poi si carica: un output inatteso non lascia derivati a meta'."""
    name, tool, spec = manifest.get("name", manifest["tool"]), manifest["tool"], manifest["results"]["files"]
    real_root = out_dir.resolve()
    found, absent = [], []
    for output in spec["outputs"]:
        path = out_dir / output["path"]
        if path.is_file() and real_root in path.resolve().parents and path.stat().st_size <= MAX_FILE_BYTES:
            found.append((output, path))
        elif output.get("required"):
            kind = "lesion statistics" if output["path"].endswith(".csv") else "output"
            raise RuntimeError(f"{name} wrote no usable {kind} ({output['path']}): check the log")
        else:
            absent.append(output["name"])
    if absent:  # facoltativi (es. mappe chieste con un flag): la loro assenza va vista nel log, non taciuta
        ctx.log(f"{len(absent)} optional outputs not produced or over the size limit: {', '.join(absent)}\n")
    summary = FILE_SUMMARIES[spec["summary"]](out_dir) if spec.get("summary") else {}
    version = tool_version(manifest["version_command"]) if manifest.get("version_command") else "unknown"

    pl, sl = params["participant_label"], params.get("session_label")
    prefix = f"sub-{pl}_" + (f"ses-{sl}_" if sl else "")
    primary = next(it for role in manifest["inputs"]["roles"] for it in params["inputs"] if it["role"] == role)
    datatype, suffix = primary.get("datatype") or "anat", str(primary.get("modality") or "")
    if datatype not in OUTPUT_DATATYPES:
        raise ValueError("invalid input")
    names = []
    for output, _ in found:
        template = output["name"]
        if "{suffix}" in template and not _LABEL.fullmatch(suffix):
            raise ValueError("invalid input")
        if "{entities}" in template:  # input_stem controlla il nome originale contro sub/ses/modalita'
            entities = input_stem(primary, pl, sl).removesuffix(f"_{suffix}")
            names.append(template.replace("{entities}", entities).replace("{suffix}", suffix))
        else:
            names.append(prefix + template.replace("{suffix}", suffix))
    if len(set(names)) != len(names):
        raise RuntimeError(f"{name}: two outputs of the manifest have the same file name")
    dest = Path(ctx.tmpdir) / "derivatives"
    dest.mkdir()
    # input con il percorso BIDS mandato da Girder -> URI nei sidecar
    sources = {it["role"]: f"bids:raw:{it['source']}" for it in params.get("inputs") or []
               if _SOURCE.fullmatch(str(it.get("source", "")))}
    # uscita in un altro spazio (`space-T1w`): il riferimento e' l'input di quella modalita'
    by_modality = {it.get("modality"): sources.get(it["role"]) for it in params.get("inputs") or []}
    staged = []
    for (output, path), filename in zip(found, names):
        target = dest / filename
        if target.suffix == ".tsv":
            with open(path, newline="") as src, open(target, "w", newline="") as out:
                csv.writer(out, delimiter="\t", lineterminator="\n").writerows(csv.reader(src))
        else:
            shutil.copyfile(path, target)
        staged.append(target)
        sidecar = dest / f"{target.stem}.json"
        if sources and target.suffix == ".lta" and sidecar.name not in names:  # da quali immagini viene
            sidecar.write_text(json.dumps({"Description": f"{output.get('description', '')} {DISCLAIMER}".strip(),
                                           "Sources": list(sources.values())}, indent=2) + "\n")
            staged.append(sidecar)
        if target.name.endswith(".nii.gz"):  # sidecar: la maschera e' nello spazio della FLAIR di origine
            stem = target.name[: -len(".nii.gz")]
            sidecar = dest / f"{stem}.json"
            # un .json o .tsv dichiarato dal manifest con lo stesso nome vince su quello generato qui
            # BIDS: per le maschere `Type` (Brain, Lesion, Face, ROI) e' raccomandato, dall'entita' label-
            label = re.search(r"_label-([a-zA-Z0-9]+)_mask$", stem)
            kind = {"brain": "Brain", "lesion": "Lesion", "face": "Face", "roi": "ROI"}.get(
                label.group(1).lower()) if label else None
            other = re.search(r"_space-([A-Za-z0-9]+)_", stem)
            reference = (other and by_modality.get(other.group(1))) or (
                None if "_desc-registered_" in stem else sources.get("flair", "orig"))  # registrata: mai `orig`
            space = {**({} if "_from-" in stem or not reference else {"SpatialReference": reference}),
                     **({"Sources": list(sources.values())} if sources else {})}
            if sidecar.name not in names:
                sidecar.write_text(json.dumps({"Description": f"{output.get('description', '')} {DISCLAIMER}".strip(),
                                               **({"Type": kind} if kind else {}), **space}, indent=2) + "\n")
                staged.append(sidecar)
            if output.get("labels") and f"{stem}.tsv" not in names:
                table = dest / f"{stem}.tsv"
                table.write_text("index\tname\n" + "".join(
                    f"{i}\t{label}\n" for i, label in enumerate(output["labels"], 1)))
                staged.append(table)
    ids = [ctx.upload_derivative(str(p), datatype) for p in staged]
    ctx.log(f"{len(ids)} derivatives uploaded\n")
    inputs = params.get("inputs") or []
    sent = params.get("params") or {}
    results = {**summary, "timestamp": now_iso(), f"{tool}_version": version, "files_count": len(inputs),
               "source_item_ids": [it["item_id"] for it in inputs], "derivative_item_ids": ids,
               "message": DISCLAIMER}
    if "threshold" in (manifest.get("params") or {}):
        results["threshold"] = sent.get("threshold", manifest["params"]["threshold"]["default"])
    ctx.progress(95, 100, "Results uploaded")
    return {"results": results, "items": {it["item_id"]: results for it in inputs}}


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
    if manifest.get("version_command"):
        check_version(ctx, params, tool_version(manifest["version_command"]))
    if manifest["inputs"]["mode"] == "dataset":
        return _run_dataset(ctx, params, manifest)
    default = manifest.get("params", {}).get("timeout", {}).get("default", 1800)
    timeout = min(int(params.get("timeout", default)), MAX_TIMEOUT)
    if manifest["inputs"]["mode"] == "roles":
        return _run_tree(ctx, params, manifest, timeout)
    inputs = params.get("inputs") or []
    if not inputs:
        raise ValueError("no input")
    pl, sl = params["participant_label"], params.get("session_label")
    # difesa in profondita': i valori finiscono in percorsi e nel comando
    if not _LABEL.fullmatch(str(pl)) or (sl and not _LABEL.fullmatch(str(sl))):
        raise ValueError("invalid label")
    if any(it["datatype"] not in DATATYPES for it in inputs):
        raise ValueError("invalid input")
    sent = params.get("params") or {}
    param_args, flags = _param_args(manifest, sent), _flag_args(manifest, sent, ctx)
    modalities = set(manifest["inputs"]["modalities"])
    for it in inputs:
        if it["modality"] not in modalities:
            log.warning("input %s has a modality %s does not handle, skipped", it["item_id"], tool)
    inputs = [it for it in inputs if it["modality"] in modalities]
    if not inputs:
        raise ValueError(f"no input handled by {name}")

    base = Path(ctx.tmpdir)
    dirs = {"input_dir": base / "input", "output_dir": base / "output", "work_dir": base / "work"}
    for d in dirs.values():
        d.mkdir()
    (dirs["input_dir"] / "dataset_description.json").write_text(
        json.dumps({"Name": manifest["title"], "BIDSVersion": "1.6.0", "DatasetType": "raw"}))
    ctx.progress(5, 100, "Downloading the inputs")
    inputs = _download_bids(ctx, inputs, dirs["input_dir"], pl, sl)
    download_metadata(ctx, params.get("aux"), inputs, dirs["input_dir"], pl, sl)

    values = {**{k: str(v) for k, v in dirs.items()}, "participant": str(pl), "session": str(sl or ""),
              **param_args}
    if not _run_command(ctx, manifest, values, timeout, flags):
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
        best = pick_metrics(jsons, names["stem"])
        metrics = read_metrics(best) if best else {}
        figures = []
        if params.get("embed_report_figures"):  # figure dentro l'HTML: il report scaricato da Girder e' completo
            figures = report_figures(files, out, pl, sl)  # e in figures/, per i link relativi
            inline_html_reports(files, out)
        # report HTML nella radice della pipeline (layout di MRIQC, escluso da .bidsignore)
        ids = [ctx.upload_derivative(str(p), "report" if p.suffix == ".html" else it["datatype"]) for p in files]
        ids += [ctx.upload_derivative(str(p), "figures") for p in figures]
        all_ids += ids
        modalities[mod] = metrics
        items[it["item_id"]] = {"metrics": metrics, "modality": mod, "timestamp": now_iso(),
                                vkey: version, "derivative_item_ids": ids}
    upload_run_config(ctx, out, pl, sl)
    ctx.log(f"{len(all_ids)} derivatives uploaded\n")
    ctx.progress(95, 100, "Results uploaded")
    return {"results": {"modalities": modalities, "timestamp": now_iso(), vkey: version,
                        "files_count": len(inputs), "derivative_item_ids": all_ids},
            "items": items}
