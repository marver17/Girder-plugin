"""Worker pull DIADEMA (opzione B): claim dei job via HTTPS, esecuzione, stato col job token.

Il `progressMessage` di `ctx.progress` non deve contenere percorsi, nomi di file o etichette
sub-/ses- (clinical-data-rules).
Contratto: `tests/test_worker.py`. Dipende solo da `girder_client` e dalla stdlib.
Nei log solo ID job/tool e tipo d'eccezione (clinical-data-rules).
"""

import argparse
import json
import logging
import os
import random
import shutil
import tempfile
import threading
import time

import girder_client

log = logging.getLogger("diadema_worker")

TASKS = {}  # tool_id -> run(ctx, params)

QUEUED, RUNNING, SUCCESS, ERROR, CANCELED = 1, 2, 3, 4, 5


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
                res = self._jobgc.put(f"job/{self._id}", parameters=params)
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

    def progress(self, current, total, message):
        with self._lock:
            self._last = {"progressCurrent": current, "progressTotal": total, "progressMessage": message}
        self._call("put", progressCurrent=current, progressTotal=total, progressMessage=message)

    def cancelled(self):
        if not self._cancelled:
            self._call("get")
        return self._cancelled

    def _post(self, path, **kw):
        """POST col job token; 401 (token revocato) o 409 con job CANCELED => Cancelled."""
        try:
            return self._jobgc.sendRestRequest("post", f"diadema_pipeline/job/{self._id}/{path}", **kw)
        except girder_client.HttpError as e:
            if e.status == 409:  # anche una sessione rilanciata da' 409 col job ancora RUNNING: e' un errore
                self._call("get")
                if self._cancelled:
                    raise self.Cancelled() from None
            elif e.status == 401:
                self._cancelled = True
                raise self.Cancelled() from None
            raise

    def upload_derivative(self, path, datatype):
        """Carica un file come derivato (corpo grezzo, job token); ritorna l'item_id creato."""
        with open(path, "rb") as f:
            res = self._post("derivative", parameters={"name": os.path.basename(path), "datatype": datatype},
                             data=f, headers={"Content-Type": "application/octet-stream",
                                              "Content-Length": str(os.path.getsize(path))})
        return res["item_id"]

    def post_results(self, payload):
        self._post("results", json=payload)

    def finish(self, status, log_text=None):
        if self._cancelled:
            return
        params = {"status": status}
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


def _handle(api_url, claim):
    job = claim["job"]
    tool = (job.get("kwargs") or {}).get("tool_id")
    ctx = Context(api_url, job, claim["jobToken"], claim["dataToken"], None)
    try:
        ctx.tmpdir = tempfile.mkdtemp(prefix="diadema-")
        if tool not in TASKS:
            raise LookupError("unknown tool")
        ctx.start_heartbeat(claim.get("leaseSeconds", 300) / 3)
        try:
            out = TASKS[tool](ctx, job["kwargs"])
            if out is not None and not ctx.cancelled():
                ctx.post_results(out)  # dentro la finestra heartbeat: la lease resta viva
        finally:
            ctx.stop_heartbeat()
        ctx.finish(SUCCESS)
    except Context.Cancelled:
        log.info("job %s tool %s cancelled", job["_id"], tool)
    except Exception as e:
        log.error("job %s tool %s failed: %s", job["_id"], tool, type(e).__name__)
        try:
            ctx.finish(ERROR, "Error while running the job.")
        except Exception as e2:
            log.error("job %s: final status not sent: %s", job["_id"], type(e2).__name__)
    finally:
        if ctx.tmpdir:
            shutil.rmtree(ctx.tmpdir, ignore_errors=True)


def main(argv=None, *, sleep=time.sleep, clock=time.monotonic):
    ap = argparse.ArgumentParser(prog="diadema-worker")
    ap.add_argument("--max-tasks", type=int)
    ap.add_argument("--max-idle", type=float)
    args = ap.parse_args(argv)

    api_url, key = os.environ.get("GIRDER_API_URL"), os.environ.get("GIRDER_API_KEY")
    if not api_url or not key:
        log.error("missing configuration: GIRDER_API_URL and GIRDER_API_KEY")
        return 2
    caps = [c.strip() for c in os.environ.get("WORKER_CAPS", "").split(",") if c.strip()]

    gc = girder_client.GirderClient(apiUrl=api_url)
    gc.authenticate(apiKey=key)

    done, n, last_work = 0, 0, clock()
    while True:
        if args.max_tasks is not None and done >= args.max_tasks:
            return 0
        try:
            claim = gc.post("diadema_pipeline/job/claim", parameters={"caps": json.dumps(caps)})
        except (OSError, girder_client.HttpError) as e:
            log.warning("claim failed: %s", type(e).__name__)
            claim = None
            status = getattr(e, "status", None)
            if status == 403:  # non nel gruppo remote-workers: inutile riprovare
                return 1
            if status == 401:  # sessione scaduta: nuovo login, il claim si ripete dopo il backoff
                try:
                    gc.authenticate(apiKey=key)
                except (OSError, girder_client.HttpError) as e2:
                    log.warning("login failed: %s", type(e2).__name__)
        if claim and claim.get("job"):
            _handle(api_url, claim)
            done, n, last_work = done + 1, 0, clock()
            continue
        # jitter in (0, cap]
        sleep(min(60, 2 * 2**n) * (1 - random.random()))
        n += 1
        if args.max_idle is not None and clock() - last_work >= args.max_idle:
            return 0
