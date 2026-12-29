"""Riga di comando `girder-bids`: stessa API di `girder_bids`, nessuna logica propria sui dati.

Credenziali solo da ambiente o chieste al terminale: un argomento finisce in `ps` e nella history.
Codici di uscita: 0 ok, 1 errore, 2 uso sbagliato, 3 validazione non superata, 130 interrotto.
"""
import argparse
import contextlib
import json
import logging
import os
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit

import girder_client

from . import fuse_os
from .client import Dataset, Hive, Session, Subject, connect
from .errors import (
    BatchFailed,
    GirderBidsError,
    JobFailed,
    ParameterError,
    PermissionDenied,
    ResultsNotAvailable,
    redact,
    translate,
)
from .jobs import RETRY_FOR, Batch, Validation

OK, ERROR, USAGE, INVALID, INTERRUPTED = 0, 1, 2, 3, 130
_SECRET_OPTION = re.compile(r"key|token|pass|secret|auth|cred", re.IGNORECASE)  # sul nome dell'opzione
# opzioni di `run`: un parametro di manifest con lo stesso nome non si potrebbe passare
_RESERVED = {"api_url", "json", "debug", "force", "no_skip_completed", "wait", "wait_timeout", "help",
             "variant", "replace", "mask"}
_PIPELINE_FILES = ("dataset_description.json", "README", ".bidsignore")
_LONG_WORD = re.compile(r"[A-Za-z0-9]{32,}")  # API key e token: mai ripetuti in un messaggio


class _Parser(argparse.ArgumentParser):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, allow_abbrev=False, **kwargs)

    def error(self, message):
        super().error(_LONG_WORD.sub("***", message))


class _ToolParser(_Parser):
    """Opzioni del manifest: l'errore passa da `_fail` (un solo documento con --json)."""

    def error(self, message):
        raise ParameterError(message)


# i messaggi (del client e del server) citano l'API Python: nella CLI diventano comandi CLI
_CLI_HINTS = (
    (r" See e\.log_tail or run\.log\(\)", ""),  # il comando lo aggiunge `main`
    (r" Sessions and reasons are in the \.failed attribute", ""),
    (r"h\.job\('(\w+)'\)", r"girder-bids job \1"),
    (r"\bforce=[Tt]rue\b", "--force"),
    (r"\breplace=[Tt]rue\b", "--replace"),
    (r"\bvariant=", "--variant "),
)


def _text(message):
    """Messaggio per il terminale: comandi CLI al posto dei riferimenti Python, etichette oscurate."""
    message = str(message)
    for pattern, replacement in _CLI_HINTS:
        message = re.sub(pattern, replacement, message)
    return redact(message)


def build_parser():
    """Un sottocomando = una funzione `_cmd_*` (in `set_defaults`): per aggiungerne basta un blocco."""
    common = _Parser(add_help=False)
    common.add_argument("--api-url", default=argparse.SUPPRESS, help="default: $GIRDER_API_URL")
    common.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help="machine readable output")
    common.add_argument("--debug", action="store_true", default=argparse.SUPPRESS, help="show Python tracebacks")
    parser = _Parser(
        prog="girder-bids", parents=[common], description="BIDS datasets and tools on Girder.",
        epilog="Credentials: GIRDER_API_KEY or GIRDER_TOKEN, otherwise asked on the terminal; never as arguments. "
               "Exit codes: 0 ok, 1 error, 2 wrong usage, 3 validation not passed, 130 interrupted.")
    commands = parser.add_subparsers(dest="command", required=True, parser_class=_Parser)

    def masking(sub):
        sub.add_argument("--mask", action="store_true", help="hide subject and session labels")

    def command(name, func, help):
        sub = commands.add_parser(name, parents=[common], help=help, description=help)
        sub.set_defaults(func=func)
        return sub

    def waiting(sub, wait=True):
        if wait:
            sub.add_argument("--wait", action="store_true", help="wait for the end")
        sub.add_argument("--wait-timeout", type=float, metavar="SECONDS", help="stop waiting after this long")

    sub = command("upload", _cmd_upload, "upload a local BIDS dataset, publish and validate it")
    sub.add_argument("local_dir", metavar="LOCAL_DIR")
    sub.add_argument("destination", metavar="DESTINATION", help="collection or folder: Girder path or id")
    sub.add_argument("--name", help="dataset folder name (default: from LOCAL_DIR)")
    sub.add_argument("--no-validate", action="store_true", help="do not run bids-validator")
    sub.add_argument("--quiet", action="store_true", help="no progress")
    sub.add_argument("--prune", action="store_true",
                     help="resuming: delete from the staging folder the files that are not in LOCAL_DIR")
    waiting(sub, wait=False)

    sub = command("validate", _cmd_validate, "run bids-validator on a dataset")
    sub.add_argument("dataset", metavar="DATASET", help="Girder path or folder id")
    sub.add_argument("--force", action="store_true", help="relaunch even if a validation is running")
    waiting(sub)

    sub = command("datasets", _cmd_datasets, "list the indexed BIDS datasets")
    sub.add_argument("--name", help="filter by name")

    sub = command("job", _cmd_job, "status and log of a job, or status of a batch")
    sub.add_argument("job_id", metavar="ID", help="job id or batch id")
    masking(sub)
    sub.add_argument("--log", action="store_true", help="print the job log (not redacted)")
    sub.add_argument("--tail", type=int, metavar="N", help="only the last N log lines")
    waiting(sub)

    sub = command("cancel", _cmd_cancel, "cancel a job, or the active jobs of a batch")
    sub.add_argument("job_id", metavar="ID", help="job id or batch id")

    sub = command("download-derivatives", _cmd_download, "download derivatives/TOOL of a dataset")
    sub.add_argument("dataset", metavar="DATASET")
    sub.add_argument("tool", metavar="TOOL")
    sub.add_argument("dest", metavar="DEST")
    sub.add_argument("--variant", help="derivatives/TOOL-VARIANT (default: the only one)")

    sub = command("tools", _cmd_tools, "list the approved tools, or the parameters of one")
    sub.add_argument("tool", metavar="TOOL", nargs="?")

    sub = command("mount", _cmd_mount, "mount a Girder folder, read-only (needs the [mount] extra)")
    sub.add_argument("folder", metavar="FOLDER", help="Girder path or folder id")
    sub.add_argument("mountpoint", metavar="MOUNTPOINT", help="existing empty directory")
    sub.add_argument("--foreground", action="store_true", help="stay attached; Ctrl-C unmounts")
    sub.add_argument("--cache-dir", metavar="DIR", help="cache the data on disk (default: memory only)")
    sub.add_argument("--cache-size", default="2G", metavar="SIZE", help="disk cache limit, e.g. 500M (default 2G)")
    sub.add_argument("--keep-cache", action="store_true", help="do not delete the cache when unmounting")

    sub = command("umount", _cmd_umount, "unmount a mounted folder")
    sub.add_argument("mountpoint", metavar="MOUNTPOINT")
    sub.set_defaults(offline=True)  # nessuna connessione ne' credenziali

    sub = command("run", _cmd_run, "launch a tool on a session, subject or dataset")
    sub.add_argument("tool", metavar="TOOL")
    sub.add_argument("target", metavar="TARGET", help="Girder path or folder id; tool parameters go after it: "
                     "--name value, --flag/--no-flag, repeat for lists, --name=-x for values starting with '-' "
                     "(see 'girder-bids tools TOOL')")
    sub.add_argument("--force", action="store_true", help="relaunch even if a job is active")
    sub.add_argument("--no-skip-completed", action="store_true", help="subject/dataset: redo completed sessions")
    sub.add_argument("--variant", help="write to derivatives/TOOL-VARIANT (default: derivatives/TOOL, or a fingerprint "
                                        "of the parameters you change)")
    sub.add_argument("--replace", action="store_true", help="overwrite the results the variant already has")
    masking(sub)
    waiting(sub)
    return parser


def _connect(args):
    url = getattr(args, "api_url", None) or os.environ.get("GIRDER_API_URL")
    if not url:
        raise ParameterError("No Girder URL: pass --api-url or set GIRDER_API_URL")
    parts = urlsplit(url)
    if parts.username or parts.password or parts.query:
        raise ParameterError("The Girder URL must not contain credentials or a query string")
    if parts.scheme == "http" and parts.hostname not in ("localhost", "127.0.0.1", "::1"):
        print("warning: plain http, credentials and data are not encrypted", file=sys.stderr)
    token, key = os.environ.get("GIRDER_TOKEN"), os.environ.get("GIRDER_API_KEY")
    if token or key:
        return connect(url, api_key=key, token=token)
    if not sys.stdin.isatty():
        raise GirderBidsError("No credentials: set GIRDER_API_KEY or GIRDER_TOKEN")
    import getpass

    key = getpass.getpass("API key (empty to log in with username and password): ").strip()
    if key:
        return connect(url, api_key=key)
    gc = girder_client.GirderClient(apiUrl=url)
    try:
        with contextlib.redirect_stdout(sys.stderr), translate():
            gc.authenticate(interactive=True)
    except (GirderBidsError, girder_client.AuthenticationError):
        raise PermissionDenied("Authentication failed") from None
    return Hive(gc)


def _emit(args, data, *lines):
    if getattr(args, "json", False):
        print(json.dumps(data, default=str))
    else:
        for line in lines:
            print(line)


def _validation(args, validation):
    """Aspetta la validazione e la riassume: (dati, righe, codice di uscita)."""
    results = validation.wait(timeout=args.wait_timeout).results()
    valid = bool(results.get("valid"))
    where = f"derivatives/bids-validator/reports/ of dataset {validation.folder_id}"
    lines = [f"validation: {'valid' if valid else 'NOT VALID'}, {results.get('errors', 0)} error(s), "
             f"{results.get('warnings', 0)} warning(s)"]
    lines += [f"  {c.get('severity')} {c.get('code')} ({c.get('count')})" for c in results.get("codes") or []]
    lines += [f"report: {where} (girder-bids download-derivatives {validation.folder_id} bids-validator DEST)"]
    data = {"job_id": validation.job_id, "report": where,
            **{k: results.get(k) for k in ("valid", "errors", "warnings", "codes")}}
    return data, lines, OK if valid else INVALID


def _cmd_upload(h, args):
    quiet = args.quiet
    # con --json niente progresso ne' avvisi (con i percorsi): gli avvisi sono nel JSON
    ds = h.upload(args.local_dir, args.destination, name=args.name, validate=not args.no_validate,
                  verbose=not (quiet or getattr(args, "json", False)), prune=args.prune)
    data = {"dataset_id": ds.id, "warnings": ds.warnings, "validation": None,
            "repeated_promotion": ds.repeated_promotion}
    lines = [f"published dataset {ds.id}"]
    if quiet and ds.warnings:
        lines.append(f"{len(ds.warnings)} structure warning(s)")
    code = OK
    if ds.validation:
        try:
            data["validation"], more, code = _validation(args, ds.validation)
            lines += more
        except GirderBidsError as e:  # il dataset e' pubblicato: non e' un upload fallito
            data["validation"] = {"job_id": ds.validation.job_id, "error": _text(e)}
            lines.append(f"validation not completed: {_text(e)}")
            code = INVALID
    elif not args.no_validate:
        lines.append("validation not run")
    _emit(args, data, *lines)
    return code


def _cmd_validate(h, args):
    validation = h.validate(h.dataset(args.dataset), force=args.force)
    return _report(h, args, validation)


def _report(h, args, run, retry_for=RETRY_FOR):
    """Esito di un lancio o di un riaggancio, con l'attesa se chiesta."""
    if isinstance(run, Validation) and args.wait:
        data, lines, code = _validation(args, run)
        _emit(args, data, f"job {run.job_id}", *lines)
        return code
    if args.wait:
        run.wait(timeout=args.wait_timeout)
    status = run.status(retry_for=retry_for)
    data = {"job_id": run.job_id, "tool": run.tool, "folder_id": run.folder_id, "status": status}
    reason = run.queue_reason() if status == "queued" else ""
    if reason:
        data["message"] = reason
    _emit(args, data, f"job {run.job_id} {run.tool}: {status}" + (f" ({reason})" if reason else ""))
    return OK


def _label(args, path):
    """"sub-XX/ses-YY" di un bersaglio (dati dell'utente), oscurato con --mask."""
    return redact(path) if args.mask and path else path


def _batch_rows(args, targets):
    """(dati, righe) dei bersagli di un batch: dizionari con session, folder_id, job_id, ..."""
    jobs, lines = [], []
    for t in targets:
        t = {**t, "session": _label(args, t["session"])}
        if t.get("message"):  # testo del server: anche in --json senza etichette
            t["message"] = _text(t["message"])
        jobs.append(t)
        where = f"{t['session'] or '-'} folder {t['folder_id']}"
        job = f"job {t['job_id']}" if t["job_id"] else "no job"
        detail = ": ".join(x for x in (t.get("status"), t.get("message")) if x)
        lines.append(f"  {where} {job}" + (f" {detail}" if detail else ""))
    return jobs, lines


def _batch_status(h, args, batch):
    """`job <batch_id>`."""
    if args.log or args.tail is not None:
        raise ParameterError("A batch has no log: pass the id of one of its jobs (girder-bids job ID)")
    if args.wait:
        batch.wait(timeout=args.wait_timeout)
    state = batch.status(retry_for=RETRY_FOR if args.wait else 0)
    targets, lines = _batch_rows(args, [
        {"session": t.get("path"), "folder_id": t["folderId"], "job_id": t.get("jobId"), "status": t.get("status"),
         "message": "" if t.get("jobId") else t.get("message")} for t in state["targets"]])
    summary = ", ".join(f"{v} {k}" for k, v in state["summary"].items() if k != "total")
    hidden = state.get("notAccessible") or 0
    _emit(args, {"batch_id": batch.id, "tool": batch.tool, "summary": state["summary"], "done": state["done"],
                 "targets": targets, "not_accessible": hidden},
          f"batch {batch.id} {batch.tool}: {summary}" + (f", {hidden} not accessible" if hidden else ""), *lines)
    return OK


def _cmd_cancel(h, args):
    run = h.job(args.job_id)
    if isinstance(run, Batch):
        out = run.cancel()
        _emit(args, out, f"batch {run.id}: {out['cancelled']} job(s) cancelled, {out['skipped']} skipped",
              *(f"  folder {t['folderId']}: {_text(t['reason'])}" for t in out["details"]["skipped"]))
        return OK
    run.cancel()
    _emit(args, {"job_id": run.job_id, "tool": run.tool, "folder_id": run.folder_id, "cancel_requested": True},
          f"job {run.job_id} {run.tool}: cancel requested")
    return OK


def _cmd_datasets(h, args):
    found = h.datasets(**({"name": args.name} if args.name else {}))
    _emit(args, [{"id": d.id, "name": d.doc["name"]} for d in found], *(f"{d.id}  {d.doc['name']}" for d in found))
    return OK


def _cmd_job(h, args):
    run = h.job(args.job_id)
    if isinstance(run, Batch):
        return _batch_status(h, args, run)
    if not args.log and args.tail is None:
        if args.wait:
            run.wait(timeout=args.wait_timeout)
        retry_for = RETRY_FOR if args.wait else 0  # senza --wait lo stato e' una sola lettura, senza ritentativi
        args.wait = False  # solo lo stato: niente riassunto della validazione
        return _report(h, args, run, retry_for=retry_for)
    failed = None
    if args.wait:
        try:
            run.wait(timeout=args.wait_timeout)
        except JobFailed as e:  # il log serve proprio quando fallisce
            failed = e
    status, text = run.status(retry_for=RETRY_FOR if args.wait else 0), run.log(tail=args.tail)
    data = {"job_id": run.job_id, "tool": run.tool, "folder_id": run.folder_id, "status": status, "log": text}
    if failed:
        data["error"] = _text(failed)
    reason = run.queue_reason() if status == "queued" else ""
    if reason:
        data["message"] = reason
    _emit(args, data, f"job {run.job_id} {run.tool}: {status}" + (f" ({reason})" if reason else ""), text)
    if failed and getattr(args, "json", False):  # un solo documento su stdout
        return ERROR
    if failed:
        raise failed
    return OK


def _cmd_download(h, args):
    paths = h.dataset(args.dataset).download_derivatives(args.tool, args.dest, variant=args.variant)
    dest = Path(args.dest).resolve()
    # senza contare i metadati della pipeline e i log: un job fallito lascia solo quelli
    if not any(p.relative_to(dest).parts[0] != "logs" and p.name not in _PIPELINE_FILES for p in paths):
        raise ResultsNotAvailable(f"No results to download: {len(paths)} file(s) of metadata and logs only in "
                                  f"{args.dest}" if paths else "No results to download: the folder is empty")
    _emit(args, {"dest": args.dest, "files": [str(p) for p in paths]}, f"{len(paths)} file(s) in {args.dest}")
    return OK


def _cmd_mount(h, args):
    from . import mount  # qui: `python -m girder_bids.mount` importa il pacchetto

    folder_id = h.dataset(args.folder).id
    options = {"cache_dir": args.cache_dir, "cache_size": args.cache_size, "keep_cache": args.keep_cache,
               "debug": getattr(args, "debug", False)}

    def ready():
        _emit(args, {"folder_id": folder_id, "mountpoint": os.path.abspath(args.mountpoint)},
              f"folder {folder_id} mounted read-only; unmount with: girder-bids umount MOUNTPOINT")
        sys.stdout.flush()

    if args.foreground:
        mount.serve(h.gc, folder_id, args.mountpoint, on_ready=ready, **options)
        return OK
    # staccato: i messaggi restano sul terminale; una pipe ereditata terrebbe in attesa chi la legge
    stderr = None if sys.stderr.isatty() else subprocess.DEVNULL
    mount.start(h.gc, folder_id, args.mountpoint, stderr=stderr, **options)
    ready()
    return OK


def _cmd_umount(h, args):
    fuse_os.unmount(args.mountpoint)
    _emit(args, {"mountpoint": os.path.abspath(args.mountpoint)}, "unmounted")
    return OK


def _tool(h, name):
    tool = h.tools().get(h._tool_id(name))
    if not tool:
        raise ParameterError(f"No approved tool named '{name}'. Available: {sorted(h.tools())}")
    return tool


def _cmd_tools(h, args):
    if args.tool:
        tool = _tool(h, args.tool)
        _emit(args, {"id": tool.id, "params": tool.params()}, tool._usage(cli=True))
    else:
        tools = h.tools()
        def row(name, tool, indent=""):
            return f"{indent}{name:<20} {tool.manifest.get('description') or ''}"

        lines = [row(t, x) for t, x in tools.items() if not x.manifest.get("suite")]
        for suite in h.suites().values():
            lines += ["", f"{suite.title} (h.{suite.id.replace('-', '_')}):"]
            lines += [row(x.cli or x.id, x, "  ") for x in suite.commands.values()]
        _emit(args, {t: x.manifest.get("description") for t, x in tools.items()}, *lines)
    return OK


def _tool_params(tool, argv, typed=()):
    """Le opzioni dopo TARGET, secondo il manifest: {nome Python: valore}. I valori li controlla `Tool`.
    `typed`: tutta la riga di comando, per le opzioni gia' prese da `girder-bids`."""
    if "--" in typed:  # argparse lo scarta in silenzio: non si lancia un job su una riga scritta a meta'
        raise ParameterError("'--' is not a tool parameter")
    used = {a.split("=")[0].lstrip("-").replace("-", "_") for a in typed if a.startswith("--")}
    clash = sorted(used & _RESERVED & set(tool.params()))
    if clash:
        raise ParameterError(f"{tool.id} has parameter(s) {clash} with the same name as girder-bids options: "
                             "launch it from Python")
    parser = _ToolParser(prog=f"girder-bids run {tool.id}", add_help=False, argument_default=argparse.SUPPRESS)
    extra = {r: {"type": "role"} for r in tool._roles}
    if tool._roles:
        extra["selection"] = {"type": "string"}
    for name, spec in {**tool.params(), **extra}.items():
        if name in _RESERVED:
            continue
        options = list(dict.fromkeys((f"--{name}", f"--{name.replace('_', '-')}")))
        kind = spec["type"]
        if kind == "boolean":
            parser.add_argument(*options, dest=name, action=argparse.BooleanOptionalAction)
        elif kind in ("flags", "role") or spec.get("multiple"):
            parser.add_argument(*options, dest=name, action="append")
        else:
            parser.add_argument(*options, dest=name, type={"integer": int, "float": float}.get(kind, str))
    values, unknown = parser.parse_known_args(argv)
    if unknown:
        if unknown[0].startswith("-"):
            raise tool._unknown(unknown[0].split("=")[0].lstrip("-"))
        raise ParameterError("Unexpected value after the tool parameters")
    out = vars(values)
    for name, spec in tool.params().items():
        if spec.get("multiple") and len(out.get(name) or ()) == 1:
            out[name] = out[name][0]  # un solo valore: stringa (vale anche per i manifest senza `multiple`)
    return out


def _target(h, ref):
    """Sessione, soggetto o dataset dal nome della cartella."""
    folder = h.dataset(ref)
    for prefix, cls in (("ses", Session), ("sub", Subject)):
        if re.match(rf"{prefix}-", folder.doc["name"], re.IGNORECASE):
            target = cls(h, folder.doc)
            if cls is Subject:  # senza sessioni l'unita' e' il soggetto: come Session, accetta i ruoli
                units = target.units()
                if [u.id for u in units] == [target.id]:
                    return units[0]
            return target
    return Dataset(h, folder.doc)


def _cmd_run(h, args):
    tool = _tool(h, args.tool)
    params = _tool_params(tool, args.extra, args.argv)
    run = tool.run(_target(h, args.target), force=args.force, skip_completed=not args.no_skip_completed,
                   variant=args.variant, replace=args.replace, **params)
    if not isinstance(run, Batch):
        if not args.wait:
            _emit(args, {"job_id": run.job_id, "tool": run.tool, "folder_id": run.folder_id,
                         **({"destination": run.destination} if run.destination else {})},
                  f"job {run.job_id} queued" + (f" -> {run.destination}" if run.destination else ""))
            return OK
        return _report(h, args, run)
    jobs, rows = _batch_rows(args, [{"session": run._sessions.get(r.folder_id), "folder_id": r.folder_id,
                                     "job_id": r.job_id} for r in run.runs])
    skipped, more = _batch_rows(args, [
        {"session": t["session"], "folder_id": t["folderId"], "job_id": None, "dispatch": t["dispatch"],
         "status": t["dispatch"], "message": _text(t["message"]), "active_job_id": t["activeJobId"]}
        for t in run.skipped])
    data = {"batch_id": run.id, "jobs": jobs, "skipped": skipped}
    lines = [f"batch {run.id}: {len(run.runs)} queued, {len(run.skipped)} skipped", *rows, *more,
             f"status: girder-bids job {run.id}; cancel: girder-bids cancel {run.id}"]
    if args.wait:
        run.wait(timeout=args.wait_timeout)
        lines.append("all queued jobs completed")
        data["completed"] = True
    _emit(args, data, *lines)
    return OK


def _fail(args, message, code, *details):
    message = _text(_LONG_WORD.sub("***", str(message)))
    if getattr(args, "json", False):
        print(json.dumps({"error": message, "details": list(details)}))
    print(f"error: {message}", file=sys.stderr)
    for line in details:
        print(f"  {line}", file=sys.stderr)
    return code


def main(argv=None):
    argv = sys.argv[1:] if argv is None else list(argv)
    if any(a.startswith("-") and _SECRET_OPTION.search(a.split("=")[0]) for a in argv):
        print("error: credentials are never accepted on the command line (they end up in 'ps' and in the shell "
              "history): set GIRDER_API_KEY or GIRDER_TOKEN, or run without them to be asked. If you typed a real "
              "one, revoke it. A tool parameter with such a name can only be passed from Python.", file=sys.stderr)
        return USAGE
    parser = build_parser()
    args, extra = parser.parse_known_args(argv)
    if extra and args.command != "run":
        # solo i nomi delle opzioni: un valore potrebbe essere una credenziale
        names = " ".join(a.split("=")[0] for a in extra if a.startswith("-"))
        parser.error(f"unrecognized arguments {names}".strip())
    args.extra, args.argv = extra, argv
    logging.basicConfig(format="warning: %(message)s")
    try:
        return args.func(None if getattr(args, "offline", False) else _connect(args), args)
    except KeyboardInterrupt:
        return _fail(args, "Interrupted; jobs already launched keep running", INTERRUPTED)
    except Exception as e:
        if getattr(args, "debug", False):
            raise
        if isinstance(e, ParameterError):
            return _fail(args, e, USAGE)
        if isinstance(e, BatchFailed):
            return _fail(args, e, ERROR, *(f"folder {t['folderId']} job {t['jobId']} {t['status']}: "
                                           f"{_text(t['message'])}" for t in e.failed))
        if isinstance(e, JobFailed):
            return _fail(args, e, ERROR, f"log: girder-bids job {e.job_id} --log")
        if isinstance(e, GirderBidsError):
            return _fail(args, e, ERROR)
        if isinstance(e, OSError):  # senza il nome del file, che puo' essere un dato del paziente
            return _fail(args, f"{type(e).__name__}: {e.strerror or 'I/O error'}", ERROR)
        return _fail(args, f"Unexpected error ({type(e).__name__}): run again with --debug", ERROR)


if __name__ == "__main__":
    sys.exit(main())
