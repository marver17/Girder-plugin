"""
Consegna dei job DIADEMA ai worker registrati dall'admin (F1.g, push), costruita su `girder_jobs`.

Un job con `handler="diadema_pull"` resta QUEUED nella collection `job` finche' il dispatcher
(thread del processo Girder) non lo consegna con `POST {url}/jobs` a un worker libero di
`diadema.workers` che ha i tool richiesti; un job alla volta per worker. Stato, progresso e log
passano da `PUT /job/:id` col job token; la lease (`diademaLeaseUntil`) e' rinnovata a ogni
update e un reaper rimette in coda i job il cui worker e' sparito.
I worker con `mode: pull` (F1.i, remoti: solo HTTPS in uscita, nessuna porta) non sono chiamati
dal dispatcher: chiedono il lavoro con `POST /bids_hive/workers/claim`, autenticati dal loro secret.

Contratto: `plugin_tests/test_pull_jobs.py`, `test_pull_push.py` e `test_pull_workers.py`.
"""

import datetime
import hmac
import json
import logging
import os
import threading

import cherrypy
import requests

from girder import events
from girder.api import access
from girder.api.describe import Description, autoDescribeRoute
from girder.api.rest import Resource
from girder.exceptions import RestException, ValidationException
from girder.models.setting import Setting
from girder.models.token import Token
from girder_jobs.constants import JobStatus
from girder_jobs.models.job import Job

from .manifest import _TOOL_RE, digest, validate_manifest
from .manifest import digest as manifest_digest  # il parametro `digest` di approveManifest lo nasconde
from .models.worker_contact import WorkerContact, worker_key

logger = logging.getLogger(__name__)

HANDLER = "diadema_pull"
LEASE_SECONDS = 300
DISPATCH_SECONDS = 5  # giro a vuoto economico: /health solo se c'e' un job compatibile in coda
SECRET_HEADER = "X-Diadema-Worker-Secret"
MAX_ATTEMPTS = 3
MAX_MEMORY_GIB = 1_000_000
NO_WORKER = "No enabled worker offers '{}': ask an admin (Workers page)"
NOT_APPROVED = "A worker offers a manifest for '{}' that differs from the approved one: an admin can check it (Workers page)"
# messaggi d'attesa che dipendono da worker e manifest: si tolgono quando l'admin salva l'uno o l'altro
_WAITING_RE = "^(A worker offers a manifest for |Waiting for a worker with at least )"
# oltre, la memoria dell'ultimo contatto non filtra la coda: l'admin puo' aver alzato i limiti, e senza un pod
# nessuno lo direbbe (al massimo un pod di sonda per periodo)
MEMORY_CONTACT_SECONDS = 3600
TARGET_GRACE_SECONDS = 3600  # download e upload, oltre al timeout del tool sul dataset
# Backstop di scadenza dei token: la revoca vera avviene a fine job o al requeue
TOKEN_DAYS = 1


def _now():
    return datetime.datetime.now(datetime.timezone.utc)


def _revoke_tokens(job, data_only=False):
    """Revoca i token del job (fencing). `data_only`: solo quelli oltre il job token, cioe' il token
    dati dei job presi prima che il worker leggesse i file col solo job token."""
    # id riletti dal DB: il dict di un evento/cancel concorrente puo' precedere la scrittura dei token
    current = Job().load(job["_id"], force=True, fields=["diademaTokens"])
    ids = (current or {}).get("diademaTokens")
    if ids and data_only:
        ids = ids[1:]
    if ids:
        Token().removeWithQuery({"_id": {"$in": ids}})


# ── handler di eventi ────────────────────────────────────────────────────────


def _schedule(event):
    """`jobs.schedule`: il job diventa QUEUED e aspetta un claim; nessun altro handler."""
    job = event.info
    if job["handler"] == HANDLER:
        Job().updateJob(job, status=JobStatus.QUEUED)
        event.stopPropagation()
        _wake.set()


def _valid_transitions(event):
    """Abilita RUNNING -> QUEUED (requeue del reaper) solo per `diadema_pull`."""
    if event.info["job"]["handler"] == HANDLER and event.info["status"] == JobStatus.QUEUED:
        event.preventDefault().addResponse(
            list(JobStatus.valid_transitions[JobStatus.QUEUED]) + [JobStatus.RUNNING]
        )


def _renew_lease(event):
    """`jobs.job.update.after`: ogni update valido di un job RUNNING rinnova la lease."""
    job = event.info["job"]
    if job["handler"] == HANDLER and job["status"] == JobStatus.RUNNING:
        # lease non e' uno stato: update diretto del solo campo, senza ri-triggerare l'evento
        Job().update(
            {"_id": job["_id"]},
            {"$set": {"diademaLeaseUntil": _now() + datetime.timedelta(seconds=LEASE_SECONDS)}},
        )


def _revoke_at_end(event):
    """`jobs.job.update.after`: a SUCCESS/ERROR/QUEUED revoca tutto; a CANCELED il job token resta.

    Il job token resta a CANCELED: il worker lo usa per leggere status 5 e fermarsi.
    """
    job = event.info["job"]
    if job["handler"] != HANDLER:
        return
    if job["status"] in (JobStatus.SUCCESS, JobStatus.ERROR, JobStatus.QUEUED):
        _revoke_tokens(job)
    elif job["status"] == JobStatus.CANCELED:
        _revoke_tokens(job, data_only=True)
    if job["status"] in (JobStatus.SUCCESS, JobStatus.ERROR, JobStatus.CANCELED):
        _wake.set()  # un worker si e' liberato


def _attach_job_info_spec(event):
    """Come l'handler del plugin `worker`, ma salta `diadema_pull`: niente job token nel documento."""
    from girder_plugin_worker import event_handlers

    if event.info.get("handler") != HANDLER:
        event_handlers.attachJobInfoSpec(event)


def bind(info):
    """Collega indice ed eventi; da chiamare in `load()` dopo i plugin `jobs` e `worker`."""
    Job().ensureIndex(((("handler", 1), ("status", 1), ("created", 1)), {}))
    Job().ensureIndex(((("sessionFolderId", 1), ("created", -1)), {}))  # storico per cartella
    Job().ensureIndex(((("diademaTarget.folderId", 1), ("created", -1)), {}))  # storico: job sui dataset
    events.bind("jobs.schedule", "diadema_pull", _schedule)
    events.bind("jobs.status.validTransitions", "diadema_pull", _valid_transitions)
    events.bind("jobs.job.update.after", "diadema_pull_lease", _renew_lease)
    events.bind("jobs.job.update.after", "diadema_pull", _revoke_at_end)
    events.bind("model.setting.save.after", "diadema_pull", _workers_saved)
    # L'handler del worker aggancerebbe jobInfoSpec (job token valido) a ogni job senza `module`
    events.unbind("model.job.save.after", "worker")
    events.bind("model.job.save.after", "diadema_pull", _attach_job_info_spec)
    _start_dispatcher()


# ── reaper, claim e consegna ───────────────────────────────────────────────────────────


def _deadline(job):
    """Solo job su un bersaglio (es. validazione): il heartbeat rinnova la lease anche se il worker e' fermo
    fuori dal comando (l'unico tratto col suo timeout), quindi il limite lo mette il server."""
    if not job.get("diademaTarget"):
        return {}
    kwargs = job.get("kwargs") or {}
    timeout = (json.loads(kwargs) if isinstance(kwargs, str) else kwargs).get("timeout")
    if not timeout:
        return {}
    return {"diademaDeadline": _now() + datetime.timedelta(seconds=timeout + TARGET_GRACE_SECONDS)}


def reap_expired():
    """RUNNING oltre la scadenza del bersaglio: ERROR. Con lease scaduta: QUEUED (tentativi < MAX_ATTEMPTS)
    oppure ERROR."""
    for job in Job().find({"handler": HANDLER, "status": JobStatus.RUNNING, "diademaDeadline": {"$lt": _now()}}):
        _requeue(job, "Time limit exceeded.", diademaAttempts=MAX_ATTEMPTS)
    expired = Job().find(
        {"handler": HANDLER, "status": JobStatus.RUNNING, "diademaLeaseUntil": {"$not": {"$gte": _now()}}}  # anche senza lease
    )
    for job in expired:
        _requeue(job, "Lease expired: worker unreachable.",
                 message=f"Worker lost, attempt {job.get('diademaAttempts', 0)} of {MAX_ATTEMPTS}")


def _requeue(job, reason, message=None, **fields):
    """Toglie il job al worker: QUEUED, oppure ERROR se i tentativi sono esauriti. `message`: la causa nel
    progresso del job (la mostra la sessione se finisce in ERROR, vedi rest.update_folder_from_job)."""
    _revoke_tokens(job)  # prima della transizione: il worker di prima non scrive piu'
    retry = fields.get("diademaAttempts", job.get("diademaAttempts", 0)) < MAX_ATTEMPTS
    try:
        Job().updateJob(
            job,
            status=JobStatus.QUEUED if retry else JobStatus.ERROR,
            log=reason + ("" if retry else " No attempts left.") + "\n",
            progressMessage=message or reason,  # mai l'ultimo progresso del tool come motivo della coda
            progressCurrent=0,
            otherFields={"diademaTokens": [], **fields},
        )
    except ValidationException:
        pass  # il job e' cambiato nel frattempo (fine job o cancel)


def release_job(job):
    """Il worker si sta spegnendo: il job torna subito in coda. Il tentativo non conta, ma solo per
    le prime MAX_ATTEMPTS volte: un SIGTERM da activeDeadlineSeconds girerebbe altrimenti all'infinito."""
    releases = job.get("diademaReleases", 0) + 1
    attempts = job.get("diademaAttempts", 1) - (releases <= MAX_ATTEMPTS)
    _requeue(job, "Worker terminated: job released.", diademaAttempts=attempts, diademaReleases=releases)


def revoke_orphans():
    """Job RUNNING presi da un worker pull poi rimosso, disattivato o con un altro secret."""
    from .settings import PluginSettings

    valid = {(w["name"], worker_key(w)) for w in Setting().get(PluginSettings.WORKERS) or []
             if w.get("mode") == "pull" and w.get("enabled")}
    for job in Job().find({"handler": HANDLER, "status": JobStatus.RUNNING,
                           "diademaWorkerKey": {"$type": "string"}}):
        if (job.get("diademaWorker"), job["diademaWorkerKey"]) not in valid:
            _requeue(job, "Worker revoked by an administrator.")


def _workers_saved(event):
    """`model.setting.save.after`: la revoca di un worker vale subito anche per i job in corso."""
    from .settings import PluginSettings

    if event.info.get("key") not in (PluginSettings.WORKERS, PluginSettings.TOOL_MANIFESTS):
        return
    # il prossimo giro del dispatcher li riscrive se il motivo resta (anche con un worker occupato a lungo)
    Job().update({"handler": HANDLER, "status": JobStatus.QUEUED, "progress.message": {"$regex": _WAITING_RE}},
                 {"$set": {"progress.message": ""}})
    if event.info.get("key") != PluginSettings.WORKERS:
        return
    revoke_orphans()
    WorkerContact().collection.delete_many({"_id": {"$nin": [w["name"] for w in event.info["value"]]}})


def claim_job(caps, worker=None, key=None):
    """Prende il QUEUED piu' vecchio compatibile con `caps`: RUNNING, lease e token per job.

    Ritorna il payload consegnato al worker ({"job": None} se non c'e' niente da fare).
    """
    candidates = Job().find(
        {
            "handler": HANDLER,
            "status": JobStatus.QUEUED,
            "diademaCaps": {"$not": {"$elemMatch": {"$nin": caps}}},
        },
        sort=[("created", 1)],
    )
    for job in candidates:
        try:
            # update condizionato sullo stato (validTransitions): chi perde passa al successivo
            Job().updateJob(
                job,
                status=JobStatus.RUNNING,
                # la causa del tentativo di prima non deve passare per quella di un errore di questo
                progressMessage="" if job.get("progress") else None,
                otherFields={
                    "diademaAttempts": job.get("diademaAttempts", 0) + 1,
                    "diademaLeaseUntil": _now() + datetime.timedelta(seconds=LEASE_SECONDS),
                    "diademaWorker": worker,
                    "diademaWorkerKey": key,  # solo i claim pull (vedi revoke_orphans)
                    "diademaTreeItems": [],  # un tentativo nuovo riparte da zero (rest._prune_tree)
                    **_deadline(job),
                    "meta": {**(job.get("meta") or {}), "worker": worker},
                },
            )
        except ValidationException:
            continue
        _revoke_tokens(job)  # difesa: token di un claim precedente (requeue via REST)
        # solo il job token: il worker legge i file del job con le rotte bids_hive/job/:id/file(s),
        # nessun token del proprietario esce da Girder
        job_token = Job().createJobToken(job, days=TOKEN_DAYS)
        Job().updateJob(job, otherFields={"diademaTokens": [job_token["_id"]]})
        # Race: un cancel durante l'update a RUNNING ha girato prima che i token fossero
        # registrati (non li ha revocati): se il job non e' piu' RUNNING li revoca il claim.
        current = Job().load(job["_id"], force=True)
        if current["status"] != JobStatus.RUNNING:
            _revoke_tokens(current)
            continue
        return {
            "job": {
                **{k: job.get(k) for k in ("_id", "status", "type", "diademaCaps", "diademaAttempts")},
                # nel documento grezzo `kwargs` e' una stringa JSON
                "kwargs": json.loads(job["kwargs"])
                if isinstance(job.get("kwargs"), str)
                else job.get("kwargs"),
            },
            "jobToken": job_token["_id"],
            "leaseSeconds": LEASE_SECONDS,
        }
    return {"job": None}


def _release(job_id, attempts):
    """Consegna fallita: il job torna QUEUED senza consumare un tentativo; token revocati prima."""
    job = Job().load(job_id, force=True)
    if not job or job["status"] != JobStatus.RUNNING:
        return
    _revoke_tokens(job)
    try:
        Job().updateJob(
            job,
            status=JobStatus.QUEUED,
            otherFields={
                "diademaAttempts": attempts,
                "diademaWorker": None,
                "diademaTokens": [],
                "meta": {k: v for k, v in (job.get("meta") or {}).items() if k != "worker"},
            },
        )
    except ValidationException:
        pass  # cancellato nel frattempo


def _deliver(worker, payload):
    """`POST {url}/jobs`; True solo con 202 (409 = occupato)."""
    try:
        resp = requests.post(
            f"{worker['url']}/jobs",
            data=json.dumps(payload, default=str),
            headers={SECRET_HEADER: worker["secret"], "Content-Type": "application/json"},
            timeout=(3, 10),
            allow_redirects=False,  # un redirect rimanderebbe token e secret a un altro host
        )
    except requests.RequestException as e:
        logger.warning("worker %s unreachable: %s", worker["name"], type(e).__name__)
        return False
    if resp.status_code != 202:
        logger.warning("worker %s refused the job: HTTP %s", worker["name"], resp.status_code)
    return resp.status_code == 202


def _queued_query(caps):
    return {"handler": HANDLER, "status": JobStatus.QUEUED,
            "diademaCaps": {"$not": {"$elemMatch": {"$nin": caps}}}}


def _has_queued(caps):
    return Job().findOne(_queued_query(caps), fields=["_id"]) is not None


def _eligible(tools, offered):
    """Di `tools` quelli consegnabili: un tool con manifest approvato solo se `offered`
    ({tool: impronta}) coincide."""
    from .settings import PluginSettings

    approved = Setting().get(PluginSettings.TOOL_MANIFESTS) or {}
    ok = [t for t in tools if t not in approved or offered.get(t) == approved[t].get("digest")]
    for tool in set(tools) - set(ok):  # senza motivo il job resterebbe in coda in silenzio (#70)
        _say_waiting(tool, NOT_APPROVED.format(tool))
    return ok


def _memory(value):
    """La memoria (GiB) dichiarata da un worker; None se non dichiarata o non valida (nessun filtro)."""
    # il tetto esclude anche inf, nan e interi che Mongo non sa scrivere
    return value if type(value) in (int, float) and 0 < value < MAX_MEMORY_GIB else None


def _fits(tools, memory):
    """Di `tools` quelli il cui manifest approvato sta nella memoria del worker (`resources.memory_gb` e' il
    picco). Sui job in coda degli altri scrive perche' aspettano."""
    from .settings import PluginSettings

    if memory is None:  # worker che non la dichiara: come prima
        return tools
    approved = Setting().get(PluginSettings.TOOL_MANIFESTS) or {}
    fit = []
    for tool in tools:
        need = ((approved.get(tool) or {}).get("resources") or {}).get("memory_gb") or 0
        if need <= memory:
            fit.append(tool)
            continue
        message = f"Waiting for a worker with at least {need:g} GiB of memory"
        _say_waiting(tool, message)
    return fit


def _say_waiting(tool, message):
    """Scrive nel progresso dei job in coda di `tool` perche' aspettano."""
    # update diretto condizionato, senza eventi (come _renew_lease): con updateJob su un documento letto prima,
    # un claim concorrente di un altro worker perderebbe il job token e la cartella tornerebbe queued
    queued = {"handler": HANDLER, "status": JobStatus.QUEUED, "diademaCaps": tool}
    Job().update({**queued, "progress": None},
                 {"$set": {"progress": {"message": message, "current": 0, "total": 0}}})
    Job().update({**queued, "progress": {"$ne": None}}, {"$set": {"progress.message": message}})


def _notice_unoffered():
    """Sui job in coda di un tool che nessun worker abilitato (push o pull) offre scrive il motivo; lo toglie
    quando un worker torna disponibile."""
    from .settings import PluginSettings

    offered = {t for w in Setting().get(PluginSettings.WORKERS) or [] if w.get("enabled") for t in w["tools"]}
    queued = {"handler": HANDLER, "status": JobStatus.QUEUED}
    for tool in Job().collection.distinct("diademaCaps", queued):
        message = NO_WORKER.format(tool)
        if tool not in offered:
            _say_waiting(tool, message)
        else:
            Job().update({**queued, "diademaCaps": tool, "progress.message": message},
                         {"$set": {"progress.message": ""}})


def _claim_for(name, tools, offered, key=None, memory=None):
    """Claim per il worker `name` (consegna push e richiesta pull): un tool con manifest approvato
    solo se `offered` ({tool: impronta}) coincide, e l'impronta va nei kwargs."""
    from .settings import PluginSettings

    approved = Setting().get(PluginSettings.TOOL_MANIFESTS) or {}
    tools = _fits(_eligible(tools, offered), _memory(memory))
    if not tools:  # con `caps` vuoto claim_job prenderebbe i job senza capacita'
        return {"job": None}
    payload = claim_job(tools, worker=name, key=key)
    if payload["job"]:
        kwargs = payload["job"]["kwargs"] or {}
        if kwargs.get("tool_id") in approved:  # alla consegna: vale anche per i job gia' in coda
            manifest = approved[kwargs["tool_id"]]
            kwargs["manifest_digest"] = manifest["digest"]
            Job().update({"_id": payload["job"]["_id"]}, {"$set": {"diademaManifest": {  # per la provenienza
                "version": manifest.get("version"), "digest": manifest["digest"]}}}, multi=False)
    return payload


def _str_list(value):
    """`command` dichiarato da un worker pull: solo una lista di stringhe arriva alla pagina admin."""
    return value if isinstance(value, list) and all(isinstance(v, str) for v in value) else None


def _offer(tool, m, approved):
    """Un manifest offerto, per la pagina admin: impronta e cio' che l'admin deve leggere prima di approvare.
    Il testo arriva dal worker: i dettagli solo dalla forma validata (schema chiuso), altrimenti l'errore."""
    current = digest(m)
    out = {"version": m.get("version"), "approved": (approved.get(tool) or {}).get("version"),
           "current": (approved.get(tool) or {}).get("digest") == current,
           "digest": current, "command": _str_list(m.get("command"))}
    try:
        norm = validate_manifest(m, tool)
    except ValidationException as exc:
        out["error"] = str(exc)[:500]
    except Exception:  # noqa: BLE001 (tipi assurdi dal worker: il Test deve rispondere lo stesso)
        out["error"] = "Invalid manifest"
    else:
        out.update({k: norm[k] for k in ("title", "description", "suite", "cli", "inputs", "params", "resources",
                                         "results", "version_command", "exit_codes") if k in norm})
        # stessa impronta ma contenuto diverso (`advanced`): il setting si aggiorna solo riapprovando
        if out["current"] and {**norm, "digest": None} != {**approved[tool], "digest": None}:
            out["refresh"] = True
    return out


def _pull_worker():
    """Il worker pull abilitato col secret dell'header (confronto a tempo costante), altrimenti 401."""
    from .settings import PluginSettings

    given = cherrypy.request.headers.get(SECRET_HEADER, "").encode()
    found = None
    if given:
        # shortcut: cache del setting per processo, revoca immediata solo con un processo REST; con piu'
        # processi leggere il setting senza cache (Setting().findOne)
        for w in Setting().get(PluginSettings.WORKERS) or []:
            if w.get("mode") == "pull" and w.get("enabled") and hmac.compare_digest(w["secret"].encode(), given):
                found = w
    if not found:
        raise RestException("Invalid worker secret", 401)
    return found


MAX_CLAIM_BODY = 1_000_000  # i manifest offerti stanno in poche decine di KB


def _claim_body():
    """(version, tools, manifests, memory_gib) del claim; letto a mano, solo dopo l'autenticazione."""
    raw = cherrypy.request.body.read(MAX_CLAIM_BODY + 1)
    try:
        if len(raw) > MAX_CLAIM_BODY:
            raise ValueError("size")
        body = json.loads(raw)
        tools, manifests = body["tools"], body.get("manifests", {})
        version = str(body.get("version") or "")[:64]
        if not isinstance(tools, list) or not all(isinstance(t, str) for t in tools) \
                or not isinstance(manifests, dict) \
                or not all(isinstance(m, dict) for m in manifests.values()):
            raise ValueError("types")
    except (ValueError, KeyError, TypeError, AttributeError):
        raise RestException("Invalid claim body")
    return version, tools, manifests, _memory(body.get("memory_gib"))


def _health(worker, timeout=(2, 3)):
    return _worker_get(worker, "/health", timeout)


def _worker_get(worker, path, timeout=(3, 5)):
    """`GET {url}{path}` col secret: il corpo (dict) o {"error": messaggio per l'admin}."""
    try:
        resp = requests.get(
            f"{worker['url']}{path}",
            headers={SECRET_HEADER: worker["secret"]},
            timeout=timeout,
            allow_redirects=False,
        )
    except requests.RequestException as e:
        return {"error": f"Unreachable ({type(e).__name__})"}
    if resp.status_code != 200:
        return {"error": "The worker rejected the secret" if resp.status_code == 403
                else f"HTTP {resp.status_code}"}
    try:
        body = resp.json()
    except ValueError:
        body = None
    return body if isinstance(body, dict) else {"error": "Not a DIADEMA worker (invalid response)"}


_dispatch_lock = threading.Lock()
_wake = threading.Event()
_dispatcher_started = False


def dispatch():
    """Reaper, poi un job a ogni worker abilitato e libero (nessun RUNNING assegnato)."""
    from .settings import PluginSettings

    with _dispatch_lock:
        reap_expired()
        revoke_orphans()  # un claim arrivato durante il salvataggio che revocava il suo worker
        _notice_unoffered()
        busy = set(Job().collection.distinct(
            "diademaWorker", {"handler": HANDLER, "status": JobStatus.RUNNING}
        ))
        for worker in Setting().get(PluginSettings.WORKERS) or []:
            # i worker pull chiedono loro il lavoro: Girder non li chiama mai
            if worker.get("mode") == "pull" or not worker.get("enabled") or worker["name"] in busy:
                continue
            # prima di toccare il job: senza un job compatibile o con il worker giu'/occupato il
            # job resta QUEUED (niente RUNNING->QUEUED a ogni giro, niente notifiche a vuoto)
            if not _has_queued(worker["tools"]):
                continue
            health = _health(worker)
            if health.get("status") != "idle":
                continue
            offered = health.get("manifests") if isinstance(health.get("manifests"), dict) else {}
            payload = _claim_for(worker["name"], worker["tools"], offered, memory=health.get("memory_gib"))
            if not payload["job"]:
                continue
            if not _deliver(worker, payload):
                _release(payload["job"]["_id"], payload["job"]["diademaAttempts"] - 1)


def _dispatch_loop():
    while True:
        _wake.wait(DISPATCH_SECONDS)
        _wake.clear()
        try:
            dispatch()
        except Exception as e:  # il thread non deve morire; niente traceback (token nei payload)
            logger.warning("dispatch failed: %s", type(e).__name__)


def _start_dispatcher():
    """Un solo processo Girder deve consegnare: gli altri (o i test) mettono DIADEMA_DISPATCHER=0."""
    global _dispatcher_started
    if os.environ.get("DIADEMA_DISPATCHER", "1") == "0":
        return
    if not _dispatcher_started:  # `load()` gira a ogni avvio del server nei test
        _dispatcher_started = True
        threading.Thread(target=_dispatch_loop, name="diadema-dispatch", daemon=True).start()


class PullJobs(Resource):
    """Endpoint dei job DIADEMA; le rotte sono registrate da `DiademaResource`."""

    @access.admin
    @autoDescribeRoute(
        Description("Calls GET {url}/health of a registered worker (admin 'Test' button).")
        .param("name", "Worker name in diadema.workers.")
        .errorResponse("Unknown worker.", 400)
    )
    def testWorker(self, name):
        from .settings import PluginSettings

        worker = next((w for w in Setting().get(PluginSettings.WORKERS) or [] if w["name"] == name), None)
        if not worker:
            raise RestException("Unknown worker; save the configuration first.")
        contact = None
        if worker.get("mode") == "pull":
            contact = WorkerContact().last(worker)
            if not contact:
                return {"ok": False, "message": "The worker has never contacted Girder"}
            body = {"tools": contact["tools"]}
        else:
            body = _health(worker, timeout=(3, 5))
        if "error" in body:
            return {"ok": False, "message": body["error"]}
        tools = body.get("tools") or []
        missing = [t for t in worker["tools"] if t not in tools]
        approved = Setting().get(PluginSettings.TOOL_MANIFESTS) or {}
        offered = contact["manifests"] if contact else _worker_get(worker, "/manifest")
        # nomi validi: finiscono tra i tool del worker se l'admin li assegna
        offers = {t: _offer(t, m, approved) for t, m in offered.items()
                  if isinstance(m, dict) and _TOOL_RE.match(t)}
        manifests = {t: o for t, o in offers.items() if t in worker["tools"]}
        why = body.get("disabled")  # {tool: motivo}: testo del worker, si mostra solo se stringa e troncato
        why = why if isinstance(why, dict) else {}
        missing = [f"{t} ({why[t][:200]})" if isinstance(why.get(t), str) else t for t in missing]
        out = {
            "ok": not missing,
            "status": body.get("status"),
            "tools": tools,
            "manifests": manifests,
            "available": {t: o for t, o in offers.items() if t not in worker["tools"]},
            "message": f"Missing tools on the worker: {', '.join(missing)}" if missing else "OK",
        }
        if contact:
            out.update(lastContact=contact["at"], version=contact["version"])
        elif "error" in offered:  # es. worker precedente a F1.h, senza GET /manifest
            out["manifestError"] = offered["error"]
        return out

    @access.admin
    @autoDescribeRoute(
        Description("Approves the manifest a registered worker offers for a tool (GET {url}/manifest).")
        .param("name", "Worker name in diadema.workers.")
        .param("tool", "Tool whose manifest is approved.")
        .param("digest", "Digest shown by the Test button: the manifest must still be that one.")
        .errorResponse("Unknown worker, tool not assigned to it, or invalid manifest.", 400)
        .errorResponse("The worker's manifest changed after the Test.", 409)
    )
    def approveManifest(self, name, tool, digest):
        from .settings import PluginSettings

        worker = next((w for w in Setting().get(PluginSettings.WORKERS) or [] if w["name"] == name), None)
        if not worker or tool not in worker["tools"]:
            raise RestException("Unknown worker or tool not assigned to it.")
        # letto qui dal server, mai dal browser: si approva cio' che il worker esegue davvero
        if worker.get("mode") == "pull":
            contact = WorkerContact().last(worker)
            offered = contact["manifests"] if contact else {"error": "The worker has never contacted Girder"}
        else:
            offered = _worker_get(worker, "/manifest")
        if "error" in offered:
            raise RestException(offered["error"])
        if not isinstance(offered.get(tool), dict):
            raise RestException(f"The worker offers no manifest for {tool}.")
        current = manifest_digest(offered[tool])
        if current != digest:  # si approva solo cio' che l'admin ha visto nel Test
            raise RestException("The worker's manifest changed since the Test: test it again.", 409)
        approved = dict(Setting().get(PluginSettings.TOOL_MANIFESTS) or {})
        approved[tool] = {**offered[tool], "digest": current}
        doc = Setting().set(PluginSettings.TOOL_MANIFESTS, approved)  # valida; 400 se non valido
        logger.info("[bids_hive] manifest %s v%s approved", tool, doc["value"][tool]["version"])
        return {"tool": tool, "version": doc["value"][tool]["version"]}

    # public: l'autenticazione e' il secret del worker (`_pull_worker`), non un utente Girder.
    # shortcut: nessun rate limit; senza secret valido il costo e' la lettura del setting.
    @access.public
    @autoDescribeRoute(
        Description("A pull worker asks for its next job (worker secret in the X-Diadema-Worker-Secret header).")
        .notes("JSON body: {version, tools: [tool], manifests: {tool: manifest}, memory_gib?: number}.")
        .errorResponse("Invalid worker secret.", 401)
        .errorResponse("Invalid claim body.", 400)
    )
    def claimJob(self):
        worker = _pull_worker()
        version, tools, manifests, memory = _claim_body()
        WorkerContact().record(worker, version, tools, manifests, memory)
        # solo i tool assegnati a questo worker e che il processo dichiara di avere. Niente "un job
        # alla volta per nome": piu' repliche condividono il secret, ogni processo ne esegue uno.
        payload = _claim_for(worker["name"], [t for t in worker["tools"] if t in tools],
                             {t: manifest_digest(m) for t, m in manifests.items()}, key=worker_key(worker),
                             memory=memory)
        if payload["job"]:
            logger.info("worker %s claimed job %s", worker["name"], payload["job"]["_id"])
        return payload

    @access.public
    @autoDescribeRoute(
        Description("Queued jobs a pull worker could take (KEDA metrics-api; worker secret header).")
        .errorResponse("Invalid worker secret.", 401)
    )
    def queuedJobs(self):
        worker = _pull_worker()
        tools, contact = worker["tools"], WorkerContact().last(worker)
        # secondo l'ultimo contatto: senza, KEDA creerebbe pod a vuoto finche' l'immagine non ha il
        # manifest approvato. Mai contattato: conta tutto, serve il primo pod.
        if contact:
            tools = _eligible([t for t in tools if t in contact["tools"]],
                              {t: manifest_digest(m) for t, m in contact["manifests"].items()})
            at = contact["at"] if contact["at"].tzinfo else contact["at"].replace(tzinfo=datetime.timezone.utc)
            if _now() - at < datetime.timedelta(seconds=MEMORY_CONTACT_SECONDS):
                tools = _fits(tools, _memory(contact.get("memory_gib")))
        return {"queued": Job().collection.count_documents(_queued_query(tools)) if tools else 0}

    # shortcut: solo admin; per KEDA (scaling F1.g livello 3) serve una credenziale dedicata
    @access.admin
    @autoDescribeRoute(
        Description("Queued and running diadema_pull jobs per capability (KEDA).")
    )
    def stats(self):
        rows = Job().collection.aggregate(
            [
                {
                    "$match": {
                        "handler": HANDLER,
                        "status": {"$in": [JobStatus.QUEUED, JobStatus.RUNNING]},
                    }
                },
                {"$unwind": "$diademaCaps"},
                {"$group": {"_id": {"s": "$status", "c": "$diademaCaps"}, "n": {"$sum": 1}}},
            ]
        )
        out = {"queued": {}, "running": {}}
        for r in rows:
            key = "queued" if r["_id"]["s"] == JobStatus.QUEUED else "running"
            out[key][r["_id"]["c"]] = r["n"]
        return out
