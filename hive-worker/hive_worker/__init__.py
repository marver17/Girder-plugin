"""Worker DIADEMA (F1.g): riceve i job da Girder con `POST /jobs`, li esegue, stato col job token.

Girder conosce il worker solo per URL (setting `diadema.workers`) e lo autentica col secret
condiviso (`WORKER_SECRET`, header `X-Diadema-Worker-Secret`). Un job alla volta: 409 se occupato.
Con `WORKER_MODE=pull` (macchine remote, F1.i) non ascolta: chiede i job a Girder (`poll`).
Il log del job (fasi, output del tool, causa dell'errore) lo vedono proprietario e admin; il log
completo del tool e' caricato tra i derivati della sessione (lo legge chi ha READ sul dataset, che
vede gia' le stesse etichette). Il log va sempre nel corpo dei PUT, mai nella query string.
Nel logger del processo solo ID job/tool e tipo d'eccezione (clinical-data-rules).
Contratto: `tests/test_worker.py`. Dipende da `girder_client`, PyYAML (manifest) e dalla stdlib.
"""

import ctypes
import hmac
import ipaddress
import json
import logging
import os
import queue
import random
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import metadata
from pathlib import Path
from urllib.parse import urlparse

import girder_client
import requests

from hive_worker import limits

log = logging.getLogger("hive_worker")

TASKS = {}  # tool_id -> run(ctx, params)
DISABLED = {}  # tool_id -> motivo per cui non si offre (vedi checks.py)

QUEUED, RUNNING, SUCCESS, ERROR, CANCELED = 1, 2, 3, 4, 5
SECRET_HEADER = "X-Diadema-Worker-Secret"
JOB_LOG_LIMIT = 1_000_000  # caratteri nel log del job (documento Mongo max 16 MB); il resto nel file
LOG_CHUNK = 64_000  # caratteri per PUT: blocchi uniformi (girder_jobs tiene n voci = 4 MB / ultima voce)
LOG_RETRY = (1, 3)  # secondi: attese prima di ritentare un PUT col log; poi il testo resta in coda (#68)
TRUNCATED = "\n[job log truncated: the full log is saved with the derivatives]\n"
_ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")  # colori del terminale: illeggibili nella pagina del job
# (connessione, lettura) in secondi. La lettura e' il silenzio massimo, non la durata totale. In urllib3 il primo
# valore vale anche per l'invio del corpo: 120 s lasciano spazio a un assetstore lento durante gli upload. La
# lettura lunga e' per file grandi (Girder risponde dopo averli salvati); quella breve per stato e rilascio, che
# non devono superare la lease (300 s) ne' lo stop del contenitore.
HTTP_TIMEOUT, JOB_TIMEOUT = (120, 600), (30, 60)
RUN_GRACE_SECONDS = 3600  # download e upload, oltre al timeout del tool (come TARGET_GRACE_SECONDS di Girder)
MAX_RUN_SECONDS = 23 * 3600  # senza `timeout` nei kwargs (come runner.MAX_TIMEOUT)


class _Client(girder_client.GirderClient):
    """`girder_client` non ha timeout: una connessione rimasta a meta' bloccherebbe il job per sempre."""

    def sendRestRequest(self, *args, **kwargs):
        kwargs.setdefault("timeout", HTTP_TIMEOUT)
        return super().sendRestRequest(*args, **kwargs)


def _why(e):
    """Causa di un errore per il log del processo: tipo e, per le risposte HTTP, il codice (es. `HttpError 400`).
    Mai il testo della risposta ne' l'URL: possono contenere nomi di file (solo id nel log del processo)."""
    status = getattr(e, "status", None)
    return f"{type(e).__name__} {status}" if isinstance(status, int) else type(e).__name__


_SECRET_NAME = re.compile(r"SECRET|TOKEN|KEY|PASSWORD|^GIRDER_", re.IGNORECASE)


def clean_env():
    """Ambiente dei sottoprocessi: senza segreti del worker ne' GIRDER_*. I tool lo scrivono nei loro
    file (es. scripts/recon-all.env di recon-all), che finiscono tra i derivati leggibili da chi ha READ.
    Senza PWD/OLDPWD: sono quelli del worker (es. /root della base FreeSurfer, illeggibile) e tcsh li usa
    al posto della cartella vera del sottoprocesso ("/root: Permission denied.")."""
    return {k: v for k, v in os.environ.items() if not _SECRET_NAME.search(k) and k not in ("PWD", "OLDPWD")}


_VERSION = re.compile(r"\d+(?:\.\d+)+\S*")  # come Girder (variants.short_version)


VERSION_SECONDS = 120  # `mriqc --version` importa mezzo ambiente: su un nodo carico 10 s non bastano


def run_version(cmd, timeout=VERSION_SECONDS):
    """Uscita di `cmd` (mai stderr di un comando fallito), con un ritentativo; poi la versione dichiarata
    dall'immagine (`WORKER_TOOL_VERSION`), altrimenti "unknown"."""
    for _ in range(2):
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=clean_env())
            if r.returncode == 0:
                return r.stdout.strip() or r.stderr.strip()
        except Exception as e:  # scadenza compresa
            log.warning("version command failed: %s", type(e).__name__)
    return os.environ.get("WORKER_TOOL_VERSION") or "unknown"


def check_version(ctx, params, raw):
    """La versione del tool accompagna ogni derivato; se la variante ne ha gia' un'altra ci si ferma subito,
    prima di ore di calcolo (F4). `params["tool_version"]` lo manda Girder."""
    found = _VERSION.search(str(raw or ""))
    ctx.tool_version = found.group(0)[:100] if found else None
    wanted = params.get("tool_version")
    if wanted and ctx.tool_version and ctx.tool_version != wanted:
        raise RuntimeError(f"Tool version changed: the variant was produced with {wanted}, this worker runs "
                           f"{ctx.tool_version}. Run again with a new variant name.")


def protect_process():
    """Processo non "dumpable": `/proc/<pid>/environ` e `mem` (secret, token) diventano illeggibili ai tool, che
    girano con lo stesso uid, qualunque sia `ptrace_scope`. I figli tornano normali all'exec. Solo Linux.
    Non copre un genitore con lo stesso ambiente (tini, `docker run --init`, uno script di avvio)."""
    try:
        ctypes.CDLL(None).prctl(4, 0, 0, 0, 0)  # PR_SET_DUMPABLE
    except (OSError, AttributeError) as e:
        log.warning("process not protected: %s", type(e).__name__)


def load_secret():
    """Il secret del worker: da `WORKER_SECRET_FILE`, cancellato subito (prima di qualunque tool), altrimenti
    da `WORKER_SECRET` (compatibilita'). "" se manca."""
    path = os.environ.get("WORKER_SECRET_FILE")
    if not path:
        secret = os.environ.get("WORKER_SECRET", "")
        if secret:
            log.warning("WORKER_SECRET comes from the environment: prefer WORKER_SECRET_FILE")
        return secret
    try:
        secret = Path(path).read_text().strip()
    except OSError as e:
        log.warning("WORKER_SECRET_FILE not readable: %s", type(e).__name__)
        return ""
    try:
        os.unlink(path)
    except OSError as e:  # volume in sola lettura: il tool potrebbe leggerlo
        log.warning("WORKER_SECRET_FILE not removed (%s): the tools can read it", type(e).__name__)
    return secret


def register(tool_id):
    """Decoratore: registra `run(ctx, params)` come task di `tool_id`."""

    def deco(fn):
        TASKS[tool_id] = fn
        return fn

    return deco


def reap_orphans():
    """Il worker e' PID 1 del contenitore: i nipoti del tool (dopo un annullamento) restano zombie finche' non
    li raccoglie (#84). Solo dal thread principale e senza un tool in esecuzione: altrimenti ruberebbe il
    codice d'uscita a `subprocess`. Niente tini: avrebbe il secret nel suo ambiente, leggibile dai tool."""
    try:
        while os.waitpid(-1, os.WNOHANG)[0]:
            pass
    except ChildProcessError:  # nessun figlio
        pass


class Context:
    """Passato a `run`: lettura dei file del job, progresso/heartbeat, cancellazione, cartella temporanea.
    Tutto col job token: il worker non ha token del proprietario."""

    class Cancelled(Exception):
        """Il server ha rifiutato (401/409) un upload o i risultati: job cancellato, non e' un errore."""

    def __init__(self, api_url, job, job_token, tmpdir):
        self._id = job["_id"]
        self._jobgc = _Client(apiUrl=api_url)
        self._jobgc.setToken(job_token)
        self.tmpdir = tmpdir
        self.tool_version = None  # vedi `check_version`
        self.resources = {}  # nprocs, mem_gb... davvero usati (dal cgroup), per la provenienza
        self._cancelled = False
        self._stop = threading.Event()
        self._thread = None
        self._lock = threading.Lock()
        self._last = {"progressCurrent": 0, "progressTotal": 0}  # valori neutri prima del primo progress
        self._log_sent = 0
        self._log_done = False
        self._pending = ""  # log non ancora accettato da Girder
        self._last_message = None
        self.tool_log = None  # percorso dell'output del tool (vedi `open_tool_log`)
        # job su un bersaglio (I3, mode dataset): risultati e file vanno sulle rotte target/
        self.target = bool((job.get("kwargs") or {}).get("target"))
        self._tool_log_pos = 0

    def start_heartbeat(self, interval, limit):
        """Thread daemon: ogni `interval` secondi rimanda l'ultimo progresso (senza notifica), per al piu'
        `limit` secondi: oltre, un job fermo non deve restare in lease (i PUT di `progress` la rinnovano ancora).

        Un PUT vuoto non rinnoverebbe la lease: girder_jobs lancia l'evento di update solo se c'e' un $set.
        """
        self._thread = threading.Thread(target=self._beat, args=(interval, time.monotonic() + limit), daemon=True)
        self._thread.start()

    def _beat(self, interval, deadline):
        while not self._stop.wait(interval) and not self._cancelled:
            if time.monotonic() >= deadline:
                log.warning("job %s: time limit exceeded, heartbeat stopped", self._id)
                return
            try:
                with self._lock:
                    last = dict(self._last)
                self._call("put", notify="false", **last)
            except Exception as e:
                log.warning("job %s: heartbeat failed: %s", self._id, _why(e))

    def stop_heartbeat(self):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5)
            if self._thread.is_alive():
                log.warning("job %s: heartbeat thread still alive", self._id)

    def _call(self, method, **params):
        """PUT/GET sul job col job token; 401 o status CANCELED => cancellato, mai eccezione. False se un PUT
        senza stato non e' arrivato (rete, 5xx)."""
        try:
            if method == "put":
                # nel corpo (form), mai nella query string: il log finirebbe nei log di accesso e
                # oltre ~8 KB nginx/uvicorn rifiuterebbero la richiesta
                res = self._jobgc.sendRestRequest("put", f"job/{self._id}", data=params, timeout=JOB_TIMEOUT)
            else:
                res = self._jobgc.sendRestRequest("get", f"job/{self._id}", timeout=JOB_TIMEOUT)
        except (OSError, girder_client.HttpError) as e:
            status = getattr(e, "status", None)
            if status == 401:
                self._cancelled = True
                return
            # un heartbeat perso non fa fallire il job (la lease scade solo se i PUT mancano a lungo)
            if "status" not in params and (status is None or status >= 500):
                log.warning("job %s: PUT failed: %s", self._id, _why(e))
                return False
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

    def _send_log(self, **params):
        """Il primo blocco della coda del log, insieme a `params`; tolto dalla coda solo se accettato.
        Una risposta persa dopo la scrittura puo' duplicare il blocco: meglio di perderlo."""
        chunk = self._pending[:LOG_CHUNK]
        if chunk:
            params["log"] = chunk
        for wait in (0, *LOG_RETRY) if chunk else (0,):
            if wait:
                time.sleep(wait)
            if self._call("put", **params) is not False:
                self._pending = self._pending[len(chunk):]
                return True
        return False

    def _flush_log(self):
        while self._pending and not self._cancelled and self._send_log():
            pass

    def progress(self, current, total, message):
        with self._lock:
            self._last = {"progressCurrent": current, "progressTotal": total, "progressMessage": message}
        params = {"progressCurrent": current, "progressTotal": total, "progressMessage": message}
        if message != self._last_message:  # una riga di log per fase
            self._last_message = message
            self._pending += self._clip(f"{message}\n")
        self._send_log(**params)

    def log(self, text):
        """Aggiunge testo al log del job (oltre `JOB_LOG_LIMIT` solo nel file dei derivati)."""
        self._pending += self._clip(text)
        self._flush_log()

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

    def download(self, file_id):
        """Iteratore sui byte di un file che il job puo' leggere."""
        return self._job_route("get", f"file/{file_id}", jsonResp=False, stream=True).iter_content(1 << 16)

    def list_folder(self, folder_id):
        """Job su un bersaglio: {"folders": [{_id, name}], "files": [{_id, name, link}]} di una cartella."""
        return self._job_route("get", "files", parameters={"folderId": folder_id})

    def release(self):
        """Il worker si spegne: Girder rimette subito in coda il job, senza aspettare la lease."""
        try:
            self._job_route("post", "release", timeout=JOB_TIMEOUT)
        except Exception as e:  # la lease scade comunque
            log.warning("job %s: not released: %s", self._id, _why(e))

    def _post(self, path, **kw):
        return self._job_route("post", path, **kw)

    def _job_route(self, method, path, **kw):
        """Rotte del job col job token; 401 (token revocato) o 409 con job CANCELED => Cancelled."""
        try:
            return self._jobgc.sendRestRequest(method, f"bids_hive/job/{self._id}/{path}", **kw)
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
        if self.tool_version:
            params["toolVersion"] = self.tool_version
        return self._upload("derivative", file_path, params)

    def upload_target_file(self, path, dir):
        """Job su un bersaglio: file in derivatives/<tool>/<dir>/ della cartella (dir: reports | logs)."""
        return self._upload("target/file", path, {"name": os.path.basename(path), "dir": dir})

    def _upload(self, route, file_path, params):
        size = os.path.getsize(file_path)
        with open(file_path, "rb") as f:
            # file vuoto: requests manderebbe anche Transfer-Encoding: chunked accanto a Content-Length: 0 e
            # uvicorn rifiuta la richiesta ("Invalid HTTP request received", es. stats/synthseg.tiv.dat)
            res = self._post(route, parameters=params, data=f if size else b"",
                             headers={"Content-Type": "application/octet-stream", "Content-Length": str(size)})
        return res["item_id"]

    def post_results(self, payload):
        self._post("target/results" if self.target else "results", json=payload)

    def finish(self, status, log_text=None):
        self._flush_log()  # prima dello stato finale, a blocchi: dopo, il job token e' revocato
        if self._cancelled:
            return
        # il progresso insieme allo stato finale: Girder rimanda la notifica di progresso solo se cambia
        # il progresso, altrimenti la notifica resta "in corso" all'ultimo valore (es. 95%)
        with self._lock:
            last = dict(self._last or {})
        params = {"status": status, **last}
        if status == SUCCESS:
            params.update(progressCurrent=100, progressTotal=100, progressMessage="Done")
        # le righe che `_flush_log` non e' riuscito a mandare viaggiano con lo stato finale (#68)
        # shortcut: un blocco solo anche se grande; girder_jobs, con voci grandi, ne tiene meno delle vecchie
        if self._pending or log_text:
            params["log"] = self._pending + (log_text or "")
        try:
            self._call("put", **params)
        except girder_client.HttpError as e:
            if e.status != 400:
                raise
            self._call("get")  # transizione rifiutata: se il job e' CANCELED e' un esito normale
            if not self._cancelled:
                raise


def _strip_ansi(path):
    """Toglie dal file i codici colore del terminale (#75), a righe: un log puo' essere grande."""
    plain = f"{path}.plain"
    with open(path, encoding="utf-8", errors="replace", newline="") as src, \
            open(plain, "w", encoding="utf-8", newline="") as out:
        for line in src:
            out.write(_ANSI.sub("", line))
    os.replace(plain, path)


def _upload_tool_log(ctx, tool, job):
    """Log completo del tool tra i derivati (`derivatives/<tool>/logs/sub-<pl>_[ses-<sl>_]<tool>-<job>.log`,
    escluso da .bidsignore); un errore qui non cambia l'esito."""
    job_id = job["_id"]
    if not ctx.tool_log or not os.path.exists(ctx.tool_log) or ctx._cancelled:
        return
    try:
        ctx.flush_tool_log()
        _strip_ansi(ctx.tool_log)
        if ctx.target:  # dataset intero: nessuna etichetta sub/ses nel nome
            dest = os.path.join(ctx.tmpdir, f"{tool}-{job_id}.log")
            os.replace(ctx.tool_log, dest)
            ctx.tool_log = None
            ctx.upload_target_file(dest, "logs")
            return
        kw = job.get("kwargs") or {}
        pl, sl = str(kw.get("participant_label", "")), str(kw.get("session_label") or "")
        if not (re.fullmatch(r"[A-Za-z0-9]+", pl) and re.fullmatch(r"[A-Za-z0-9]*", sl)):  # vuota: senza sessione
            raise ValueError("labels")
        dest = os.path.join(ctx.tmpdir, f"sub-{pl}_" + (f"ses-{sl}_" if sl else "") + f"{tool}-{job_id}.log")
        os.replace(ctx.tool_log, dest)
        ctx.tool_log = None
        ctx.upload_derivative(dest, "logs")
    except Exception as e:
        log.warning("job %s: tool log not uploaded: %s", job_id, _why(e))


MARKER = "job.json"  # nella cartella del job: chi era in corso se il processo viene ucciso (OOM, SIGKILL)


def _boot_id():
    try:
        return Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    except OSError:
        return ""


def _write_marker(path, job_id, token):
    """Il job token e' un segreto: file 0600, cancellato a fine job, mai nei log.
    shortcut: il tool gira con lo stesso uid e puo' leggerlo (vale fino a fine job, e il tool ha gia' quei dati);
    chiuderlo richiede un uid separato per i tool."""
    try:
        with open(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
            json.dump({"id": job_id, "token": token, "boot_id": _boot_id(), "limit": limits.memory_limit()}, f)
    except OSError as e:  # senza marcatore resta la lease
        log.warning("job %s: marker not written: %s", job_id, type(e).__name__)


def _log_memory(ctx):
    peak = limits.memory_peak()
    if peak:  # vale per la vita del contenitore: esatto per job con WORKER_MAX_JOBS=1
        used, limit = limits.describe_memory(limits.memory_limit(), peak)
        ctx.log(f"Container memory peak {used} (limit {limit})\n")
    return peak


def _handle(api_url, claim):
    job = claim["job"]
    tool = (job.get("kwargs") or {}).get("tool_id")
    ctx = Context(api_url, job, claim["jobToken"], None)
    kills = limits.oom_kills()
    try:
        ctx.tmpdir = tempfile.mkdtemp(prefix="diadema-")
        _write_marker(os.path.join(ctx.tmpdir, MARKER), job["_id"], claim["jobToken"])
        if tool not in TASKS:
            raise LookupError(DISABLED.get(tool) or f"unknown tool {tool!r}")
        limit = min(int(job["kwargs"].get("timeout") or MAX_RUN_SECONDS), MAX_RUN_SECONDS) + RUN_GRACE_SECONDS
        ctx.start_heartbeat(claim.get("leaseSeconds", 300) / 3, limit)
        try:
            out = TASKS[tool](ctx, job["kwargs"])
            if out is not None and not ctx.cancelled():
                peak = _log_memory(ctx)
                if isinstance(out.get("results"), dict):  # per la provenienza del derivato
                    if peak:
                        out["results"]["memory_peak_gib"] = round(peak / 1024 ** 3, 1)
                    if os.environ.get("WORKER_IMAGE"):
                        out["results"]["container_image"] = os.environ["WORKER_IMAGE"]
                    if ctx.resources:
                        out["results"]["resources"] = ctx.resources
                ctx.post_results(out)  # dentro la finestra heartbeat: la lease resta viva
        finally:
            ctx.stop_heartbeat()
        _upload_tool_log(ctx, tool, job)
        ctx.finish(SUCCESS)
    except SystemExit:  # SIGTERM (vedi `_terminate`): il subprocess e' gia' stato fermato dal task
        log.info("job %s tool %s released: worker terminating", job["_id"], tool)
        ctx.release()
        raise
    except Context.Cancelled:
        log.info("job %s tool %s cancelled", job["_id"], tool)
    except Exception as e:
        log.error("job %s tool %s failed: %s", job["_id"], tool, _why(e))
        try:
            _upload_tool_log(ctx, tool, job)
            _log_memory(ctx)
            text = f"Error: {type(e).__name__}: {e}\n"
            # il contatore e non il codice d'uscita: in recon-all muore un nipote e lo script esce con un codice suo
            if limits.oom_kills() > kills:
                used, limit = limits.describe_memory(limits.memory_limit(), limits.memory_peak())
                message = f"Out of memory: limit {limit}, peak {used}"
                ctx._last["progressMessage"] = message  # la mostra la pagina della sessione
                text = f"{message}\n{text}"
            ctx.finish(ERROR, ctx._clip(text) or None)
        except Exception as e2:
            log.error("job %s: final status not sent: %s", job["_id"], type(e2).__name__)
    finally:
        if ctx.tmpdir:
            # prima e a parte: se rmtree si fermasse a meta' il job finito risulterebbe ucciso al riavvio
            Path(ctx.tmpdir, MARKER).unlink(missing_ok=True)
            shutil.rmtree(ctx.tmpdir, ignore_errors=True)
        reap_orphans()


MAX_BODY = 1_000_000


def _offered():
    """Manifest dei tool che questo processo esegue: {tool: manifest}."""
    from hive_worker.runner import MANIFESTS  # qui: runner importa questo modulo

    return {t: m for t, m in MANIFESTS.items() if t in TASKS}


POLL_MIN, POLL_MAX = 2, 30  # secondi: attesa fra due claim a vuoto, raddoppia fino al massimo


def poll(api_url, secret, max_jobs=0, max_idle=0, handle=None, ready_file=None):
    """Modo pull: claim, esecuzione, di nuovo. `max_jobs`/`max_idle` (secondi) a 0 = senza limite.

    Ritorna il codice d'uscita: 1 se si esce per inattivita' e l'ultimo claim era fallito.
    """
    handle = handle or _handle
    try:
        version = metadata.version("hive-worker")
    except metadata.PackageNotFoundError:  # sorgente montato
        version = "dev"
    memory = limits.declared_memory_gib()
    body = {"version": version, "tools": sorted(TASKS), "manifests": _offered(),
            **({"memory_gib": memory} if memory else {})}
    done, delay, idle_since = 0, POLL_MIN, time.monotonic()
    while True:
        reap_orphans()  # i nipoti morti dopo la fine del job
        claim, failed = None, False
        try:
            # certificato sempre verificato (REQUESTS_CA_BUNDLE per una CA interna); un redirect
            # porterebbe il secret a un altro host
            resp = requests.post(f"{api_url.rstrip('/')}/bids_hive/workers/claim", json=body,
                                 headers={SECRET_HEADER: secret}, timeout=(10, 60), allow_redirects=False)
            if resp.status_code != 200:
                raise ValueError(f"HTTP {resp.status_code}")
            data = resp.json()
            claim = data if data["job"] else None
        except (requests.RequestException, ValueError, KeyError, TypeError) as e:
            failed = True
            log.warning("claim failed: %s", e if type(e) is ValueError else type(e).__name__)
        if claim:
            # sonda di prontezza del pod (k8s): pronto = ha un job; KEDA conta come "in attesa" i pod non pronti
            # (pendingPodConditions: ["Ready"]) e non ne crea altri finche' la coda non e' scesa
            if ready_file:
                try:  # la prontezza non deve far perdere il job appena preso
                    Path(ready_file).touch()
                except OSError as e:
                    log.warning("WORKER_READY_FILE not writable: %s", type(e).__name__)
            handle(api_url, claim)
            if ready_file:  # di nuovo "in attesa" tra un job e l'altro (WORKER_MAX_JOBS > 1)
                Path(ready_file).unlink(missing_ok=True)
            done += 1
            if max_jobs and done >= max_jobs:
                return 0
            delay, idle_since = POLL_MIN, time.monotonic()
            continue
        if max_idle and time.monotonic() - idle_since >= max_idle:
            log.info("no work for %s seconds, exiting", max_idle)
            return int(failed)
        time.sleep(delay * random.uniform(0.5, 1.5))  # jitter: le repliche non bussano insieme
        delay = min(delay * 2, POLL_MAX)


def _internal_host(host):
    """Stessa regola di Girder (settings._internal_host): servizio Docker, Service Kubernetes, IP privato."""
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return "." not in host or host.endswith((".svc", ".svc.cluster.local"))
    # 6to4 e Teredo risultano "privati" ma incapsulano indirizzi pubblici
    return ip.is_private and getattr(ip, "sixtofour", None) is None and getattr(ip, "teredo", None) is None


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
            from hive_worker.runner import digest

            offered, memory = _offered(), limits.declared_memory_gib()
            if self.path == "/manifest":
                return self._reply(200, offered)
            # impronte dei manifest: Girder consegna un tool solo se coincide con quella approvata
            self._reply(200, {"status": "busy" if busy.locked() else "idle", "tools": sorted(TASKS),
                              "manifests": {t: digest(m) for t, m in offered.items()},
                              **({"disabled": DISABLED} if DISABLED else {}),
                              **({"memory_gib": memory} if memory else {})})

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
                if not (claim["job"]["_id"] and claim["jobToken"]):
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


def _report_killed(api_url, marker):
    """Il job del processo precedente, ucciso senza scrivere lo stato: ERROR (mai rilanciato con le stesse
    risorse); se intanto il nodo si e' riavviato non e' stata la memoria e il job torna in coda. True se il job
    era di questo avvio del nodo, anche quando il rapporto non arriva a Girder (resta la lease)."""
    same_boot = False
    try:
        data = json.loads(marker.read_text())
        ctx = Context(api_url, {"_id": str(data["id"])}, str(data["token"]), None)
        same_boot = data.get("boot_id") == _boot_id()
        if not same_boot:
            ctx.release()
            return False
        limit = limits.describe_memory(data.get("limit"))[1]
        # "probably": un SIGKILL non dovuto alla memoria arriva allo stesso modo; il prefisso lo legge Girder
        message = f"Out of memory (worker killed, probably for lack of memory): limit {limit}"
        ctx._last["progressMessage"] = message
        # shortcut: un solo tentativo; se Girder non risponde resta la lease (il job torna in coda)
        ctx.finish(ERROR, f"{message}. The worker process was killed while the job was running.\n")
        log.warning("job %s: reported as killed", data["id"])
    except Exception as e:
        log.warning("killed job not reported: %s", _why(e))
    return same_boot


def _purge_job_dirs(api_url):
    """All'avvio: un processo ucciso (OOM, SIGKILL) salta il finally di _handle. Lo si dice a Girder (marcatore)
    e i dati di quel job non restano sul disco. True se c'era un job ucciso in questo avvio del nodo."""
    # shortcut: presume una /tmp per worker (volume del contenitore, emptyDir del pod); due worker sullo
    # stesso host senza contenitore si cancellerebbero il lavoro a vicenda: in quel caso usare un flock per cartella
    killed = False
    for stale in Path(tempfile.gettempdir()).glob("diadema-*"):
        if (stale / MARKER).is_file():
            killed = _report_killed(api_url, stale / MARKER) or killed
        shutil.rmtree(stale, ignore_errors=True)
    return killed


def _terminate(*_):
    """SIGTERM: si esce, cancellando la cartella del job (dati paziente) e restituendolo."""
    signal.signal(signal.SIGTERM, signal.SIG_IGN)  # un secondo segnale non deve interrompere il rilascio
    sys.exit(143)


def main(argv=None, secret=None):
    api_url = os.environ.get("GIRDER_API_URL")
    if secret is None:
        secret = load_secret()
    if not api_url:
        log.error("missing configuration: GIRDER_API_URL")
        return 2
    mode = os.environ.get("WORKER_MODE") or "push"
    if mode not in ("push", "pull"):
        log.error("WORKER_MODE must be push or pull")
        return 2
    if mode == "pull":
        url = urlparse(api_url)
        if not (url.scheme == "https" and url.hostname
                or url.scheme == "http" and url.hostname and _internal_host(url.hostname)):
            log.error("GIRDER_API_URL must be https (plain http only for internal hosts)")
            return 2
    if len(secret) < 32:
        # contenitore ripartito dopo un OOM: il file del secret e' gia' stato cancellato e l'initContainer non
        # riparte. Il job ucciso si segnala col suo job token, il secret non serve.
        if os.environ.get("WORKER_SECRET_FILE") and _purge_job_dirs(api_url):
            return 0
        log.error("missing configuration: WORKER_SECRET_FILE or WORKER_SECRET (at least 32 characters)")
        return 2
    signal.signal(signal.SIGTERM, _terminate)  # come PID 1 sarebbe altrimenti ignorato
    if mode == "pull":
        ready_file = os.environ.get("WORKER_READY_FILE") or None
        if ready_file:  # resta nel volume fra un riavvio e l'altro del contenitore: il pod parrebbe occupato
            Path(ready_file).unlink(missing_ok=True)
        max_jobs = int(os.environ.get("WORKER_MAX_JOBS") or 0)
        if _purge_job_dirs(api_url) and max_jobs == 1:
            return 0  # l'unico job di questo pod era quello ucciso: niente altro lavoro
        log.info("pull mode, tools: %s", ",".join(sorted(TASKS)))
        return poll(api_url, secret, max_jobs=max_jobs, max_idle=int(os.environ.get("WORKER_MAX_IDLE") or 0),
                    ready_file=ready_file)
    # il job gira nel thread principale, come in pull: il SystemExit di SIGTERM ferma il tool, restituisce il
    # job e cancella la cartella (un thread daemon morirebbe senza eseguire i finally)
    jobs = queue.Queue()

    def delegate(url, claim):  # nel thread del server, che resta "busy" finche' il job non e' finito
        done = threading.Event()
        jobs.put((url, claim, done))
        done.wait()

    server = make_server(api_url, secret, int(os.environ.get("WORKER_PORT", "8000")), handle=delegate)
    # dopo il bind: un secondo avvio nello stesso contenitore fallisce sulla porta prima di cancellare il job del primo
    _purge_job_dirs(api_url)
    log.info("listening on port %s, tools: %s", server.server_address[1], ",".join(sorted(TASKS)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    while True:
        try:
            url, claim, done = jobs.get(timeout=60)
        except queue.Empty:
            reap_orphans()
            continue
        try:
            _handle(url, claim)
        except Exception as e:  # un job non deve fermare il worker
            log.error("job handling failed: %s", _why(e))
        finally:
            done.set()
