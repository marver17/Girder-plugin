"""Worker DIADEMA (F1.g): riceve i job da Girder con `POST /jobs`, li esegue, stato col job token.

Girder conosce il worker solo per URL (setting `diadema.workers`) e lo autentica col secret
condiviso (`WORKER_SECRET`, header `X-Diadema-Worker-Secret`). Un job alla volta: 409 se occupato.
Il log del job (fasi, output del tool, causa dell'errore) lo vedono proprietario e admin; il log
completo del tool e' caricato tra i derivati della sessione (lo legge chi ha READ sul dataset, che
vede gia' le stesse etichette). Il log va sempre nel corpo dei PUT, mai nella query string.
Nel logger del processo solo ID job/tool e tipo d'eccezione (clinical-data-rules).
Contratto: `tests/test_worker.py`. Dipende da `girder_client`, PyYAML (manifest) e dalla stdlib.
"""

import hmac
import json
import logging
import os
import re
import shutil
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import girder_client

log = logging.getLogger("hive_worker")

TASKS = {}  # tool_id -> run(ctx, params)

QUEUED, RUNNING, SUCCESS, ERROR, CANCELED = 1, 2, 3, 4, 5
SECRET_HEADER = "X-Diadema-Worker-Secret"
JOB_LOG_LIMIT = 1_000_000  # caratteri nel log del job (documento Mongo max 16 MB); il resto nel file
LOG_CHUNK = 64_000  # caratteri per PUT: blocchi uniformi (girder_jobs tiene n voci = 4 MB / ultima voce)
TRUNCATED = "\n[job log truncated: the full log is saved with the derivatives]\n"
_ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")  # colori del terminale: illeggibili nella pagina del job


_SECRET_NAME = re.compile(r"SECRET|TOKEN|KEY|PASSWORD|^GIRDER_", re.IGNORECASE)


def clean_env():
    """Ambiente dei sottoprocessi: senza segreti del worker ne' GIRDER_*. I tool lo scrivono nei loro
    file (es. scripts/recon-all.env di recon-all), che finiscono tra i derivati leggibili da chi ha READ."""
    return {k: v for k, v in os.environ.items() if not _SECRET_NAME.search(k)}


def register(tool_id):
    """Decoratore: registra `run(ctx, params)` come task di `tool_id`."""

    def deco(fn):
        TASKS[tool_id] = fn
        return fn

    return deco


class Context:
    """Passato a `run`: client dati, progresso/heartbeat, cancellazione, cartella temporanea."""

    class Cancelled(Exception):
        """Il server ha rifiutato (401/409) un upload o i risultati: job cancellato, non e' un errore."""

    def __init__(self, api_url, job, job_token, data_token, tmpdir):
        self._id = job["_id"]
        self._jobgc = girder_client.GirderClient(apiUrl=api_url)
        self._jobgc.setToken(job_token)
        self.gc = girder_client.GirderClient(apiUrl=api_url)
        self.gc.setToken(data_token)
        self.tmpdir = tmpdir
        self._cancelled = False
        self._stop = threading.Event()
        self._thread = None
        self._lock = threading.Lock()
        self._last = {"progressCurrent": 0, "progressTotal": 0}  # valori neutri prima del primo progress
        self._log_sent = 0
        self._log_done = False
        self._last_message = None
        self.tool_log = None  # percorso dell'output del tool (vedi `open_tool_log`)
        # job su un bersaglio (I3, mode dataset): risultati e file vanno sulle rotte target/
        self.target = bool((job.get("kwargs") or {}).get("target"))
        self._tool_log_pos = 0

    def start_heartbeat(self, interval):
        """Thread daemon: ogni `interval` secondi rimanda l'ultimo progresso (senza notifica).

        Un PUT vuoto non rinnoverebbe la lease: girder_jobs lancia l'evento di update solo se c'e' un $set.
        """
        self._thread = threading.Thread(target=self._beat, args=(interval,), daemon=True)
        self._thread.start()

    def _beat(self, interval):
        while not self._stop.wait(interval) and not self._cancelled:
            try:
                with self._lock:
                    last = dict(self._last)
                self._call("put", notify="false", **last)
            except Exception as e:
                log.warning("job %s: heartbeat failed: %s", self._id, type(e).__name__)

    def stop_heartbeat(self):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5)
            if self._thread.is_alive():
                log.warning("job %s: heartbeat thread still alive", self._id)

    def _call(self, method, **params):
        """PUT/GET sul job col job token; 401 o status CANCELED => cancellato, mai eccezione."""
        try:
            if method == "put":
                # nel corpo (form), mai nella query string: il log finirebbe nei log di accesso e
                # oltre ~8 KB nginx/uvicorn rifiuterebbero la richiesta
                res = self._jobgc.put(f"job/{self._id}", data=params)
            else:
                res = self._jobgc.get(f"job/{self._id}")
        except (OSError, girder_client.HttpError) as e:
            status = getattr(e, "status", None)
            if status == 401:
                self._cancelled = True
                return
            # un heartbeat perso non fa fallire il job (la lease scade solo se i PUT mancano a lungo)
            if "status" not in params and (status is None or status >= 500):
                log.warning("job %s: PUT failed: %s", self._id, type(e).__name__)
                return
            raise
        if res.get("status") == CANCELED:
            self._cancelled = True

    def _clip(self, text):
        """Testo da aggiungere al log del job entro `JOB_LOG_LIMIT` ("" oltre il limite)."""
        if self._log_done or not text:
            return ""
        room = JOB_LOG_LIMIT - self._log_sent
        if len(text) > room:
            text, self._log_done = text[:room] + TRUNCATED, True
        self._log_sent += len(text)
        return text

    def progress(self, current, total, message):
        with self._lock:
            self._last = {"progressCurrent": current, "progressTotal": total, "progressMessage": message}
        params = {"progressCurrent": current, "progressTotal": total, "progressMessage": message}
        if message != self._last_message:  # una riga di log per fase
            self._last_message = message
            line = self._clip(f"{message}\n")
            if line:
                params["log"] = line
        self._call("put", **params)

    def log(self, text):
        """Aggiunge testo al log del job (oltre `JOB_LOG_LIMIT` solo nel file dei derivati)."""
        text = self._clip(text)
        for i in range(0, len(text), LOG_CHUNK):
            self._call("put", log=text[i:i + LOG_CHUNK])

    def open_tool_log(self):
        """File binario per stdout/stderr del tool; `flush_tool_log` ne manda le righe nuove al job."""
        self.tool_log = os.path.join(self.tmpdir, "tool.log")
        return open(self.tool_log, "ab")

    def flush_tool_log(self):
        if not self.tool_log or not os.path.exists(self.tool_log):
            return
        with open(self.tool_log, "rb") as f:
            f.seek(self._tool_log_pos)
            chunk = f.read()
        self._tool_log_pos += len(chunk)
        self.log(_ANSI.sub("", chunk.decode("utf-8", "replace")))

    def cancelled(self):
        if not self._cancelled:
            self._call("get")
        return self._cancelled

    def _post(self, path, **kw):
        """POST col job token; 401 (token revocato) o 409 con job CANCELED => Cancelled."""
        try:
            return self._jobgc.sendRestRequest("post", f"bids_hive/job/{self._id}/{path}", **kw)
        except girder_client.HttpError as e:
            if e.status == 409:  # anche una sessione rilanciata da' 409 col job ancora RUNNING: e' un errore
                self._call("get")
                if self._cancelled:
                    raise self.Cancelled() from None
            elif e.status == 401:
                self._cancelled = True
                raise self.Cancelled() from None
            raise

    def upload_derivative(self, file_path, datatype, path=None):
        """Carica un file come derivato (corpo grezzo, job token); ritorna l'item_id creato.
        `path` (solo datatype "tree"): sottocartella dentro la cartella del soggetto."""
        params = {"name": os.path.basename(file_path), "datatype": datatype}
        if path:
            params["path"] = path
        with open(file_path, "rb") as f:
            res = self._post("derivative", parameters=params, data=f,
                             headers={"Content-Type": "application/octet-stream",
                                      "Content-Length": str(os.path.getsize(file_path))})
        return res["item_id"]

    def upload_target_file(self, path, dir):
        """Job su un bersaglio: file in derivatives/<tool>/<dir>/ della cartella (dir: reports | logs)."""
        with open(path, "rb") as f:
            res = self._post("target/file", parameters={"name": os.path.basename(path), "dir": dir},
                             data=f, headers={"Content-Type": "application/octet-stream",
                                              "Content-Length": str(os.path.getsize(path))})
        return res["item_id"]

    def post_results(self, payload):
        self._post("target/results" if self.target else "results", json=payload)

    def finish(self, status, log_text=None):
        if self._cancelled:
            return
        # il progresso insieme allo stato finale: Girder rimanda la notifica di progresso solo se cambia
        # il progresso, altrimenti la notifica resta "in corso" all'ultimo valore (es. 95%)
        with self._lock:
            last = dict(self._last or {})
        params = {"status": status, **last}
        if status == SUCCESS:
            params.update(progressCurrent=100, progressTotal=100, progressMessage="Done")
        if log_text:
            params["log"] = log_text
        try:
            self._call("put", **params)
        except girder_client.HttpError as e:
            if e.status != 400:
                raise
            self._call("get")  # transizione rifiutata: se il job e' CANCELED e' un esito normale
            if not self._cancelled:
                raise


def _upload_tool_log(ctx, tool, job):
    """Log completo del tool tra i derivati (`derivatives/<tool>/logs/sub-<pl>_ses-<sl>_<tool>-<job>.log`,
    escluso da .bidsignore); un errore qui non cambia l'esito."""
    job_id = job["_id"]
    if not ctx.tool_log or not os.path.exists(ctx.tool_log) or ctx._cancelled:
        return
    try:
        ctx.flush_tool_log()
        if ctx.target:  # dataset intero: nessuna etichetta sub/ses nel nome
            dest = os.path.join(ctx.tmpdir, f"{tool}-{job_id}.log")
            os.replace(ctx.tool_log, dest)
            ctx.tool_log = None
            ctx.upload_target_file(dest, "logs")
            return
        kw = job.get("kwargs") or {}
        pl, sl = str(kw.get("participant_label", "")), str(kw.get("session_label", ""))
        if not (re.fullmatch(r"[A-Za-z0-9]+", pl) and re.fullmatch(r"[A-Za-z0-9]+", sl)):
            raise ValueError("labels")
        dest = os.path.join(ctx.tmpdir, f"sub-{pl}_ses-{sl}_{tool}-{job_id}.log")
        os.replace(ctx.tool_log, dest)
        ctx.tool_log = None
        ctx.upload_derivative(dest, "logs")
    except Exception as e:
        log.warning("job %s: tool log not uploaded: %s", job_id, type(e).__name__)


def _handle(api_url, claim):
    job = claim["job"]
    tool = (job.get("kwargs") or {}).get("tool_id")
    ctx = Context(api_url, job, claim["jobToken"], claim["dataToken"], None)
    try:
        ctx.tmpdir = tempfile.mkdtemp(prefix="diadema-")
        if tool not in TASKS:
            raise LookupError(f"unknown tool {tool!r}")
        ctx.start_heartbeat(claim.get("leaseSeconds", 300) / 3)
        try:
            out = TASKS[tool](ctx, job["kwargs"])
            if out is not None and not ctx.cancelled():
                ctx.post_results(out)  # dentro la finestra heartbeat: la lease resta viva
        finally:
            ctx.stop_heartbeat()
        _upload_tool_log(ctx, tool, job)
        ctx.finish(SUCCESS)
    except Context.Cancelled:
        log.info("job %s tool %s cancelled", job["_id"], tool)
    except Exception as e:
        log.error("job %s tool %s failed: %s", job["_id"], tool, type(e).__name__)
        try:
            _upload_tool_log(ctx, tool, job)
            ctx.finish(ERROR, ctx._clip(f"Error: {type(e).__name__}: {e}\n") or None)
        except Exception as e2:
            log.error("job %s: final status not sent: %s", job["_id"], type(e2).__name__)
    finally:
        if ctx.tmpdir:
            shutil.rmtree(ctx.tmpdir, ignore_errors=True)


MAX_BODY = 1_000_000


def make_server(api_url, secret, port=8000, host="0.0.0.0", handle=None):
    """Server HTTP del worker: `GET /health`, `GET /manifest`, `POST /jobs`; un job alla volta."""
    handle = handle or _handle
    busy = threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        def _reply(self, code, body):
            data = json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _authorized(self):
            if hmac.compare_digest(self.headers.get(SECRET_HEADER, "").encode(), secret.encode()):
                return True
            self._reply(403, {"message": "invalid secret"})
            return False

        def do_GET(self):
            if self.path not in ("/health", "/manifest"):
                return self._reply(404, {"message": "not found"})
            if not self._authorized():
                return
            from hive_worker.runner import MANIFESTS, digest  # qui: runner importa questo modulo

            offered = {t: m for t, m in MANIFESTS.items() if t in TASKS}
            if self.path == "/manifest":
                return self._reply(200, offered)
            # impronte dei manifest: Girder consegna un tool solo se coincide con quella approvata
            self._reply(200, {"status": "busy" if busy.locked() else "idle", "tools": sorted(TASKS),
                              "manifests": {t: digest(m) for t, m in offered.items()}})

        def do_POST(self):
            if self.path != "/jobs":
                return self._reply(404, {"message": "not found"})
            if not self._authorized():
                return
            try:
                size = int(self.headers.get("Content-Length", 0))
                if not 0 < size <= MAX_BODY:
                    raise ValueError("size")
                claim = json.loads(self.rfile.read(size))
                if not (claim["job"]["_id"] and claim["jobToken"] and claim["dataToken"]):
                    raise ValueError("payload")
            except (ValueError, KeyError, TypeError):
                return self._reply(400, {"message": "invalid job"})
            if not busy.acquire(blocking=False):
                return self._reply(409, {"message": "busy"})

            def run():
                try:
                    handle(api_url, claim)
                finally:
                    busy.release()

            threading.Thread(target=run, name=f"job-{claim['job']['_id']}", daemon=True).start()
            self._reply(202, {"accepted": claim["job"]["_id"]})

        def log_message(self, fmt, *args):  # solo metodo e percorso: mai header o corpo
            log.info("%s %s", self.command, self.path)

    return ThreadingHTTPServer((host, port), Handler)


def main(argv=None):
    api_url, secret = os.environ.get("GIRDER_API_URL"), os.environ.get("WORKER_SECRET", "")
    if not api_url or len(secret) < 32:
        log.error("missing configuration: GIRDER_API_URL and WORKER_SECRET (at least 32 characters)")
        return 2
    server = make_server(api_url, secret, int(os.environ.get("WORKER_PORT", "8000")))
    log.info("listening on port %s, tools: %s", server.server_address[1], ",".join(sorted(TASKS)))
    server.serve_forever()
    return 0
