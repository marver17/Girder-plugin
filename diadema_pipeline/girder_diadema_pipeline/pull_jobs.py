"""
Consegna dei job DIADEMA via HTTPS ("opzione B"), costruita su `girder_jobs`.

Un job con `handler="diadema_pull"` resta QUEUED nella collection `job` finche' un worker
(utente del gruppo `remote-workers`) lo prende con `POST /diadema_pipeline/job/claim`.
Stato, progresso e log passano da `PUT /job/:id` col job token; la lease
(`diademaLeaseUntil`) e' rinnovata a ogni update e un reaper rimette in coda i job
il cui worker e' sparito. Contratto completo: `plugin_tests/test_pull_jobs.py`.
"""

import datetime
import json

from girder import events
from girder.api import access
from girder.api.describe import Description, autoDescribeRoute
from girder.api.rest import Resource
from girder.constants import TokenScope
from girder.exceptions import AccessException, RestException, ValidationException
from girder.models.group import Group
from girder.models.token import Token
from girder.models.user import User
from girder_jobs.constants import JobStatus
from girder_jobs.models.job import Job

HANDLER = "diadema_pull"
WORKERS_GROUP = "remote-workers"
LEASE_SECONDS = 300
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


def _is_worker(user):
    group = Group().findOne({"name": WORKERS_GROUP})
    return bool(group) and group["_id"] in user.get("groups", [])


# ── handler di eventi ────────────────────────────────────────────────────────


def _schedule(event):
    """`jobs.schedule`: il job diventa QUEUED e aspetta un claim; nessun altro handler."""
    job = event.info
    if job["handler"] == HANDLER:
        Job().updateJob(job, status=JobStatus.QUEUED)
        event.stopPropagation()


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


def _attach_job_info_spec(event):
    """Come l'handler del plugin `worker`, ma salta `diadema_pull`: niente job token nel documento."""
    from girder_plugin_worker import event_handlers

    if event.info.get("handler") != HANDLER:
        event_handlers.attachJobInfoSpec(event)


def bind(info):
    """Collega indice ed eventi; da chiamare in `load()` dopo i plugin `jobs` e `worker`."""
    Job().ensureIndex(((("handler", 1), ("status", 1), ("created", 1)), {}))
    events.bind("jobs.schedule", "diadema_pull", _schedule)
    events.bind("jobs.status.validTransitions", "diadema_pull", _valid_transitions)
    events.bind("jobs.job.update.after", "diadema_pull_lease", _renew_lease)
    events.bind("jobs.job.update.after", "diadema_pull", _revoke_at_end)
    # L'handler del worker aggancerebbe jobInfoSpec (job token valido) a ogni job senza `module`
    events.unbind("model.job.save.after", "worker")
    events.bind("model.job.save.after", "diadema_pull", _attach_job_info_spec)


# ── reaper e claim ───────────────────────────────────────────────────────────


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


class PullJobs(Resource):
    """Endpoint dei worker pull; le rotte sono registrate da `DiademaResource`."""

    @access.user
    @autoDescribeRoute(
        Description("A remote worker claims the oldest compatible queued job.")
        .param("caps", "JSON list of the worker capabilities.", required=True)
        .errorResponse("Invalid capabilities.", 400)
        .errorResponse("Not in the remote-workers group.", 403)
    )
    def claim(self, caps):
        user = self.getCurrentUser()
        if not _is_worker(user):
            raise AccessException("Requires the permissions of the remote-workers group.")
        try:
            caps = json.loads(caps)
        except ValueError:
            caps = None
        if not isinstance(caps, list) or not all(isinstance(c, str) for c in caps):
            raise RestException("The caps parameter must be a JSON list of strings.")

        reap_expired()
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

    @access.user
    @autoDescribeRoute(
        Description("Queued and running diadema_pull jobs per capability (KEDA).")
        .errorResponse("Not in the remote-workers group.", 403)
    )
    def stats(self):
        user = self.getCurrentUser()
        if not (user["admin"] or _is_worker(user)):
            raise AccessException("Requires the permissions of the remote-workers group.")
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
