"""
Consegna dei job DIADEMA ai worker registrati dall'admin (F1.g, push), costruita su `girder_jobs`.

Un job con `handler="diadema_pull"` resta QUEUED nella collection `job` finche' il dispatcher
(thread del processo Girder) non lo consegna con `POST {url}/jobs` a un worker libero di
`diadema.workers` che ha i tool richiesti; un job alla volta per worker. Stato, progresso e log
passano da `PUT /job/:id` col job token; la lease (`diademaLeaseUntil`) e' rinnovata a ogni
update e un reaper rimette in coda i job il cui worker e' sparito.
Contratto: `plugin_tests/test_pull_jobs.py` e `plugin_tests/test_pull_push.py`.
"""

import datetime
import json
import logging
import os
import threading

import requests

from girder import events
from girder.api import access
from girder.api.describe import Description, autoDescribeRoute
from girder.api.rest import Resource
from girder.constants import TokenScope
from girder.exceptions import RestException, ValidationException
from girder.models.setting import Setting
from girder.models.token import Token
from girder.models.user import User
from girder_jobs.constants import JobStatus
from girder_jobs.models.job import Job

from .manifest import digest
from .manifest import digest as manifest_digest  # il parametro `digest` di approveManifest lo nasconde

logger = logging.getLogger(__name__)

HANDLER = "diadema_pull"
LEASE_SECONDS = 300
DISPATCH_SECONDS = 5  # giro a vuoto economico: /health solo se c'e' un job compatibile in coda
SECRET_HEADER = "X-Diadema-Worker-Secret"
MAX_ATTEMPTS = 3
# Backstop di scadenza dei token: la revoca vera avviene a fine job o al requeue
TOKEN_DAYS = 1


def _now():
    return datetime.datetime.now(datetime.timezone.utc)


def _revoke_tokens(job, data_only=False):
    """Revoca job token e token dati del job (fencing); `data_only`: solo il token dati."""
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
    """`jobs.job.update.after`: a SUCCESS/ERROR/QUEUED revoca tutto; a CANCELED solo i dati.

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
    # L'handler del worker aggancerebbe jobInfoSpec (job token valido) a ogni job senza `module`
    events.unbind("model.job.save.after", "worker")
    events.bind("model.job.save.after", "diadema_pull", _attach_job_info_spec)
    _start_dispatcher()


# ── reaper, claim e consegna ───────────────────────────────────────────────────────────


def reap_expired():
    """RUNNING con lease scaduta: QUEUED (tentativi < MAX_ATTEMPTS) oppure ERROR."""
    expired = Job().find(
        {"handler": HANDLER, "status": JobStatus.RUNNING, "diademaLeaseUntil": {"$not": {"$gte": _now()}}}  # anche senza lease
    )
    for job in expired:
        _revoke_tokens(job)  # prima della transizione: il worker zombie non scrive piu'
        retry = job.get("diademaAttempts", 0) < MAX_ATTEMPTS
        try:
            Job().updateJob(
                job,
                status=JobStatus.QUEUED if retry else JobStatus.ERROR,
                log="Lease expired: worker unreachable."
                + ("" if retry else " Tentativi esauriti."),
                otherFields={"diademaTokens": []},
            )
        except ValidationException:
            continue  # il job e' cambiato nel frattempo (fine job o cancel)


def claim_job(caps, worker=None):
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
                otherFields={
                    "diademaAttempts": job.get("diademaAttempts", 0) + 1,
                    "diademaLeaseUntil": _now() + datetime.timedelta(seconds=LEASE_SECONDS),
                    "diademaWorker": worker,
                    "diademaTreeItems": [],  # un tentativo nuovo riparte da zero (rest._prune_tree)
                    "meta": {**(job.get("meta") or {}), "worker": worker},
                },
            )
        except ValidationException:
            continue
        owner = User().load(job["userId"], force=True)  # token del proprietario
        _revoke_tokens(job)  # difesa: token di un claim precedente (requeue via REST)
        job_token = Job().createJobToken(job, days=TOKEN_DAYS)
        # solo dati: con USER_AUTH un nodo compromesso potrebbe creare API key persistenti
        data_token = Token().createToken(
            user=owner,
            days=TOKEN_DAYS,
            scope=[TokenScope.DATA_READ, TokenScope.DATA_WRITE],
        )
        Job().updateJob(
            job, otherFields={"diademaTokens": [job_token["_id"], data_token["_id"]]}
        )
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
            "dataToken": data_token["_id"],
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


def _has_queued(caps):
    return Job().findOne(
        {"handler": HANDLER, "status": JobStatus.QUEUED,
         "diademaCaps": {"$not": {"$elemMatch": {"$nin": caps}}}},
        fields=["_id"],
    ) is not None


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
        busy = set(Job().collection.distinct(
            "diademaWorker", {"handler": HANDLER, "status": JobStatus.RUNNING}
        ))
        for worker in Setting().get(PluginSettings.WORKERS) or []:
            if not worker.get("enabled") or worker["name"] in busy:
                continue
            # prima di toccare il job: senza un job compatibile o con il worker giu'/occupato il
            # job resta QUEUED (niente RUNNING->QUEUED a ogni giro, niente notifiche a vuoto)
            if not _has_queued(worker["tools"]):
                continue
            health = _health(worker)
            if health.get("status") != "idle":
                continue
            # tool con manifest approvato: solo ai worker che ne hanno lo stesso contenuto
            approved = Setting().get(PluginSettings.TOOL_MANIFESTS) or {}
            offered = health.get("manifests") if isinstance(health.get("manifests"), dict) else {}
            tools = [t for t in worker["tools"]
                     if t not in approved or offered.get(t) == approved[t].get("digest")]
            if not tools:
                continue
            payload = claim_job(tools, worker=worker["name"])
            if not payload["job"]:
                continue
            kwargs = payload["job"]["kwargs"] or {}
            if kwargs.get("tool_id") in approved:  # alla consegna: vale anche per i job gia' in coda
                kwargs["manifest_digest"] = approved[kwargs["tool_id"]]["digest"]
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
        body = _health(worker, timeout=(3, 5))
        if "error" in body:
            return {"ok": False, "message": body["error"]}
        tools = body.get("tools") or []
        missing = [t for t in worker["tools"] if t not in tools]
        approved = Setting().get(PluginSettings.TOOL_MANIFESTS) or {}
        offered = _worker_get(worker, "/manifest")
        manifests = {
            t: {"version": m.get("version"), "approved": (approved.get(t) or {}).get("version"),
                "current": (approved.get(t) or {}).get("digest") == digest(m),
                # per l'admin: cosa approverebbe (impronta da rimandare ad Approve, comando eseguito)
                "digest": digest(m), "command": m.get("command")}
            for t, m in offered.items() if t in worker["tools"] and isinstance(m, dict)
        }
        out = {
            "ok": not missing,
            "status": body.get("status"),
            "tools": tools,
            "manifests": manifests,
            "message": f"Missing tools on the worker: {', '.join(missing)}" if missing else "OK",
        }
        if "error" in offered:  # es. worker precedente a F1.h, senza GET /manifest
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
