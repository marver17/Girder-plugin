"""
Test F1.a: consegna dei job DIADEMA via HTTPS ("opzione B"), costruita su `girder_jobs`.
Descrivono il comportamento CORRETTO: sul codice attuale falliscono.

CONTRATTO API (fissato qui; lo usa anche il worker `diadema-worker`, F1.b)
=========================================================================

Job
    `Job().createJob(handler="diadema_pull", otherFields={"diademaCaps": [...]})` + `scheduleJob`.
    Un handler di `jobs.schedule` porta il job a QUEUED con `updateJob` e ferma la propagazione.
    Campi del job usati dal protocollo:
      - `diademaCaps`        lista di capacita' richieste (vuota = qualunque worker)
      - `diademaAttempts`    intero, incrementato a ogni claim (1 al primo claim)
      - `diademaLeaseUntil`  datetime, impostato al claim e rinnovato da ogni `PUT /job/:id`
                             fatto col job token (binding su `jobs.job.update`)

Autenticazione
    Il worker e' un utente di servizio del gruppo `remote-workers`; usa una API key (token di
    sessione ottenuto dalla key) nell'header `Girder-Token`.

POST /diadema_pipeline/job/claim
    Parametro `caps`: lista JSON di stringhe, le capacita' del worker (es. '["mriqc","gpu"]').
    Un job e' compatibile se `diademaCaps` e' sottoinsieme di `caps`.
    Prima di scegliere il job gira il reaper (vedi sotto). Si prende il QUEUED compatibile piu'
    vecchio (campo `created`) e lo si porta a RUNNING con `Job().updateJob` (update condizionato
    sullo stato: chi perde la corsa prova il successivo).
    Risposte:
      - 200 `{"job": {...}, "jobToken": str, "dataToken": str, "leaseSeconds": int}`
        `job` contiene almeno `_id`, `status` (2), `kwargs`, `diademaCaps`, `diademaAttempts`.
        `jobToken`: scope esattamente `jobs.job_<id>`, senza utente (si usa per PUT/GET /job/:id).
        `dataToken`: token breve (<= 24 h) dell'utente proprietario del job, per i dati:
        scope solo `core.data.read` e `core.data.write` (mai USER_AUTH: niente API key, ecc.).
      - 200 `{"job": null}` se non c'e' nessun job compatibile (niente 204: il client JSON
        del worker non deve gestire corpi vuoti).
      - 400 se `caps` non e' una lista JSON di stringhe.
      - 401 anonimo; 403 utente autenticato non nel gruppo `remote-workers` (nemmeno admin).

Reaper (all'inizio di ogni claim)
    Job `diadema_pull` RUNNING con `diademaLeaseUntil` nel passato:
      - `diademaAttempts` < 3  -> QUEUED, job token e token dati revocati (fencing);
      (anche un job RUNNING senza lease, p.es. portato a RUNNING via REST, e' recuperato)
      - altrimenti             -> ERROR.
    La transizione RUNNING -> QUEUED e' ammessa solo per `diadema_pull`, tramite
    `jobs.status.validTransitions` (per ogni altro handler resta invalida).

Fine job
    A SUCCESS o ERROR (via `PUT /job/:id`) job token e token dati vengono revocati; lo stesso
    se il job torna QUEUED (anche via REST), e il claim successivo revoca comunque i token vecchi.
    La cancellazione (`Job().cancelJob`) porta il job a CANCELED, revoca il token dati ma NON
    il job token:
    il worker lo legge con `GET /job/:id` (campo `status` == 5) e si ferma.

GET /diadema_pipeline/job/stats   (per KEDA `metrics-api`)
    Solo utenti del gruppo `remote-workers` o admin (401 anonimo, 403 altri).
    200 `{"queued": {"<cap>": n, ...}, "running": {"<cap>": n, ...}}`: conta i job
    `diadema_pull` per ciascuna capacita' in `diademaCaps` (un job con piu' capacita' conta in
    ciascuna). Gli altri handler non contano.

Sicurezza del documento job
    Il documento letto via REST da un utente con READ non espone token: niente `jobInfoSpec`
    (il plugin `worker` lo aggancerebbe a ogni job senza `module`, con un job token valido
    sin dalla creazione, che aggirerebbe claim e revoca).

Solo dati sintetici: nessun dato clinico.
"""

import datetime
import json

import pytest

pytestmark = [
    pytest.mark.plugin("jobs"),
    pytest.mark.plugin("worker"),
    pytest.mark.plugin("diadema_pipeline"),
]

from girder import events
from girder.models.api_key import ApiKey
from girder.models.group import Group
from girder.models.token import Token
from girder.models.user import User
from girder_jobs.constants import JobStatus
from girder_jobs.models.job import Job

QUEUED, RUNNING, SUCCESS, ERROR, CANCELED = (
    JobStatus.QUEUED,
    JobStatus.RUNNING,
    JobStatus.SUCCESS,
    JobStatus.ERROR,
    JobStatus.CANCELED,
)
FAKE_FOLDER = "0" * 24  # id sintetico


# ── helper ───────────────────────────────────────────────────────────────────


@pytest.fixture(autouse=True)
def _worker_api_url(server):
    # il plugin `worker` costruisce jobInfoSpec al salvataggio: serve un URL d'API noto
    from girder.models.setting import Setting

    Setting().set("worker.api_url", "http://girder.test/api/v1")


@pytest.fixture
def owner(db):
    return User().createUser("owner", "password", "Owner", "User", "owner@example.com")


@pytest.fixture
def outsider(db):
    return User().createUser("outsider", "password", "Out", "Sider", "out@example.com")


@pytest.fixture
def admin_user(admin):
    return admin


def _make_worker(name):
    worker = User().createUser(name, "password", "Wk", name, f"{name}@example.com")
    grp = Group().findOne({"name": "remote-workers"}) or Group().createGroup(
        "remote-workers", worker
    )
    Group().addUser(grp, worker)
    return worker


@pytest.fixture
def worker(owner):
    return _make_worker("worker1")


@pytest.fixture
def worker2(worker):
    return _make_worker("worker2")


def _key_token(user):
    """Token di sessione ottenuto da una API key dell'utente (come fa il worker)."""
    key = ApiKey().createApiKey(user, "worker-key")
    return str(ApiKey().createToken(key["key"])[1]["_id"])


def _job(owner, caps=("mriqc",), handler="diadema_pull", age=0):
    """Job schedulato; `age` (secondi) lo rende piu' vecchio per fissare l'ordine."""
    job = Job().createJob(
        title="t",
        type="diadema_mriqc",
        user=owner,
        handler=handler,
        kwargs={"folder_id": FAKE_FOLDER, "tool_id": "mriqc"},
        otherFields={"diademaCaps": list(caps)} if handler == "diadema_pull" else {},
    )
    created = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(seconds=age)
    Job().update({"_id": job["_id"]}, {"$set": {"created": created}})
    Job().scheduleJob(Job().load(job["_id"], force=True))
    return Job().load(job["_id"], force=True)


def _reload(job):
    return Job().load(job["_id"], force=True)


def _claim(server, token, caps=("mriqc",), raw_caps=None):
    return server.request(
        path="/diadema_pipeline/job/claim",
        method="POST",
        token=token,
        params={"caps": raw_caps if raw_caps is not None else json.dumps(list(caps))},
        exception=True,
    )


def _utc(dt):
    return dt if dt.tzinfo else dt.replace(tzinfo=datetime.timezone.utc)


def _now():
    return datetime.datetime.now(datetime.timezone.utc)


def _expire_lease(job, attempts=None):
    fields = {"diademaLeaseUntil": _now() - datetime.timedelta(minutes=10)}
    if attempts is not None:
        fields["diademaAttempts"] = attempts
    Job().update({"_id": job["_id"]}, {"$set": fields})


def _token_alive(tok):
    return Token().load(tok, force=True, objectId=False) is not None


def _claimed(server, owner, wtoken, caps=("mriqc",)):
    """Crea un job, lo fa prendere e ritorna (job, risposta json)."""
    job = _job(owner, caps)
    resp = _claim(server, wtoken, caps)
    assert resp.status == "200 OK"
    body = resp.json
    assert body["job"]["_id"] == str(job["_id"])
    return job, body


# ── schedule ─────────────────────────────────────────────────────────────────


def test_schedule_moves_pull_job_to_queued(server, owner):
    job = _job(owner)
    assert _reload(job)["status"] == QUEUED


# ── permessi del claim ───────────────────────────────────────────────────────


def test_claim_anonymous_is_401(server, owner):
    job = _job(owner)
    resp = server.request(
        path="/diadema_pipeline/job/claim", method="POST", params={"caps": '["mriqc"]'}, exception=True
    )
    assert resp.status == "401 Unauthorized"
    assert _reload(job)["status"] == QUEUED


@pytest.mark.parametrize("who", ["outsider", "owner", "admin_user"])
def test_claim_not_in_remote_workers_is_403(server, owner, outsider, admin_user, who):
    job = _job(owner)
    user = {"outsider": outsider, "owner": owner, "admin_user": admin_user}[who]
    resp = _claim(server, _key_token(user))
    assert resp.status == "403 Forbidden"
    assert _reload(job)["status"] == QUEUED


@pytest.mark.parametrize("raw", ["not-json", '"mriqc"', "[1, 2]", '{"a": 1}'])
def test_claim_invalid_caps_is_400(server, owner, worker, raw):
    job = _job(owner)
    resp = _claim(server, _key_token(worker), raw_caps=raw)
    assert resp.status == "400 Bad Request"
    assert "caps" in resp.json["message"]  # non il 400 generico di rotta inesistente
    assert _reload(job)["status"] == QUEUED


# ── claim nominale ───────────────────────────────────────────────────────────


def test_claim_returns_running_job_with_tokens(server, owner, worker):
    job, body = _claimed(server, owner, _key_token(worker))
    assert body["job"]["status"] == RUNNING
    assert body["job"]["kwargs"] == {"folder_id": FAKE_FOLDER, "tool_id": "mriqc"}
    assert body["job"]["diademaCaps"] == ["mriqc"]
    assert body["job"]["diademaAttempts"] == 1
    assert body["leaseSeconds"] > 0

    doc = _reload(job)
    assert doc["status"] == RUNNING
    assert doc["diademaAttempts"] == 1
    assert _utc(doc["diademaLeaseUntil"]) > _now()

    jt = Token().load(body["jobToken"], force=True, objectId=False)
    assert jt["scope"] == [f"jobs.job_{job['_id']}"]
    assert jt.get("userId") is None

    dt = Token().load(body["dataToken"], force=True, objectId=False)
    assert dt["userId"] == owner["_id"]
    assert _utc(dt["expires"]) - _now() <= datetime.timedelta(hours=24)
    # solo dati: niente USER_AUTH (con USER_AUTH un nodo compromesso potrebbe creare API key)
    assert sorted(dt["scope"]) == ["core.data.read", "core.data.write"]


def test_claim_empty_queue_returns_null_job(server, worker):
    resp = _claim(server, _key_token(worker))
    assert resp.status == "200 OK"
    assert resp.json == {"job": None}


def test_claim_takes_oldest_first_and_only_once(server, owner, worker):
    new = _job(owner, age=10)
    old = _job(owner, age=100)
    tok = _key_token(worker)
    assert _claim(server, tok).json["job"]["_id"] == str(old["_id"])
    assert _claim(server, tok).json["job"]["_id"] == str(new["_id"])
    assert _claim(server, tok).json == {"job": None}


def test_claim_ignores_other_handlers(server, owner, worker):
    other = Job().createJob(title="x", type="t", user=owner, handler="worker_handler")
    Job().updateJob(other, status=QUEUED)
    assert _claim(server, _key_token(worker)).json == {"job": None}


# ── capacita' ────────────────────────────────────────────────────────────────


def test_claim_respects_capabilities(server, owner, worker):
    job = _job(owner, caps=("freesurfer",))
    tok = _key_token(worker)
    assert _claim(server, tok, caps=("mriqc",)).json == {"job": None}
    assert _reload(job)["status"] == QUEUED
    assert _claim(server, tok, caps=("mriqc", "freesurfer", "gpu")).json["job"]["_id"] == str(
        job["_id"]
    )


def test_claim_requires_all_required_caps(server, owner, worker):
    job = _job(owner, caps=("freesurfer", "gpu"))
    tok = _key_token(worker)
    assert _claim(server, tok, caps=("freesurfer",)).json == {"job": None}
    assert _claim(server, tok, caps=("freesurfer", "gpu")).json["job"]["_id"] == str(job["_id"])


# ── claim concorrente ────────────────────────────────────────────────────────


def test_concurrent_claim_only_one_wins(server, owner, worker, worker2):
    """Un rivale prende il job dopo la lettura ma prima dell'update condizionato di A.

    Simulato in un handler di `jobs.job.update` (scatta prima della query condizionata di
    `updateJob`): A perde, non sovrascrive il rivale e passa al job successivo.
    """
    first = _job(owner, age=100)
    second = _job(owner, age=10)
    fired = []

    def rival(event):
        job, params = event.info["job"], event.info["params"]
        if params["status"] == RUNNING and not fired and job["_id"] == first["_id"]:
            fired.append(1)
            Job().update(
                {"_id": first["_id"]},
                {"$set": {"status": RUNNING, "diademaWorker": "rival"}},
            )

    events.bind("jobs.job.update", "test_pull_race", rival)
    try:
        resp = _claim(server, _key_token(worker))
    finally:
        events.unbind("jobs.job.update", "test_pull_race")

    assert fired
    assert resp.json["job"]["_id"] == str(second["_id"])
    assert _reload(first)["diademaWorker"] == "rival"
    assert _reload(first).get("diademaAttempts", 0) == 0  # A non ha toccato il job perso


def test_concurrent_claim_single_job_loser_gets_nothing(server, owner, worker):
    job = _job(owner)

    def rival(event):
        if event.info["params"]["status"] == RUNNING:
            Job().update({"_id": job["_id"]}, {"$set": {"status": RUNNING}})

    events.bind("jobs.job.update", "test_pull_race", rival)
    try:
        resp = _claim(server, _key_token(worker))
    finally:
        events.unbind("jobs.job.update", "test_pull_race")
    assert resp.status == "200 OK"
    assert resp.json == {"job": None}


# ── lease ────────────────────────────────────────────────────────────────────


def test_job_token_put_renews_lease(server, owner, worker):
    job, body = _claimed(server, owner, _key_token(worker))
    Job().update(
        {"_id": job["_id"]},
        {"$set": {"diademaLeaseUntil": _now() + datetime.timedelta(seconds=1)}},
    )
    resp = server.request(
        path=f"/job/{job['_id']}",
        method="PUT",
        token=body["jobToken"],
        params={"progressTotal": "10", "progressCurrent": "3", "notify": "false"},
        exception=True,
    )
    assert resp.status == "200 OK"
    doc = _reload(job)
    assert doc["progress"]["current"] == 3
    assert _utc(doc["diademaLeaseUntil"]) > _now() + datetime.timedelta(seconds=30)


# ── reaper ───────────────────────────────────────────────────────────────────


def test_expired_lease_requeues_and_revokes_tokens(server, owner, worker):
    job, body = _claimed(server, owner, _key_token(worker))
    _expire_lease(job)
    # caps non compatibili: il claim esegue il reaper ma non riprende il job
    assert _claim(server, _key_token(worker), caps=("lstai",)).json == {"job": None}

    doc = _reload(job)
    assert doc["status"] == QUEUED
    assert doc["diademaAttempts"] == 1
    assert not _token_alive(body["jobToken"])
    assert not _token_alive(body["dataToken"])
    # fencing: il worker zombie non puo' piu' scrivere
    resp = server.request(
        path=f"/job/{job['_id']}",
        method="PUT",
        token=body["jobToken"],
        params={"status": str(SUCCESS)},
        exception=True,
    )
    assert resp.status in ("401 Unauthorized", "403 Forbidden")
    assert _reload(job)["status"] == QUEUED


def test_expired_lease_with_attempts_exhausted_goes_to_error(server, owner, worker):
    job, body = _claimed(server, owner, _key_token(worker))
    _expire_lease(job, attempts=3)
    assert _claim(server, _key_token(worker), caps=("lstai",)).json == {"job": None}
    assert _reload(job)["status"] == ERROR
    assert not _token_alive(body["jobToken"])


def test_valid_lease_is_not_reaped(server, owner, worker):
    job, _ = _claimed(server, owner, _key_token(worker))
    assert _claim(server, _key_token(worker), caps=("lstai",)).json == {"job": None}
    assert _reload(job)["status"] == RUNNING


def test_killed_worker_does_not_leave_job_running(server, owner, worker, worker2):
    """Worker ucciso a meta': un altro worker riprende il job con credenziali nuove."""
    job, body = _claimed(server, owner, _key_token(worker))
    _expire_lease(job)
    resp = _claim(server, _key_token(worker2))
    assert resp.json["job"]["_id"] == str(job["_id"])
    assert resp.json["job"]["diademaAttempts"] == 2
    assert resp.json["jobToken"] != body["jobToken"]
    assert not _token_alive(body["jobToken"])
    assert _token_alive(resp.json["jobToken"])
    assert _reload(job)["status"] == RUNNING


def test_running_to_queued_only_for_diadema_pull(server, owner):
    other = Job().createJob(title="x", type="t", user=owner, handler="other")
    Job().updateJob(other, status=RUNNING)
    from girder.exceptions import ValidationException

    with pytest.raises(ValidationException):
        Job().updateJob(_reload(other), status=QUEUED)
    assert _reload(other)["status"] == RUNNING

    pull = _job(owner)
    Job().updateJob(pull, status=RUNNING)
    Job().updateJob(_reload(pull), status=QUEUED)
    assert _reload(pull)["status"] == QUEUED


# ── cancellazione ────────────────────────────────────────────────────────────


def test_cancel_running_job_is_seen_by_worker(server, owner, worker):
    job, body = _claimed(server, owner, _key_token(worker))
    Job().cancelJob(_reload(job))
    assert _reload(job)["status"] == CANCELED

    resp = server.request(
        path=f"/job/{job['_id']}", token=body["jobToken"], exception=True
    )
    assert resp.status == "200 OK"
    assert resp.json["status"] == CANCELED


def test_cancel_queued_job_is_never_claimed(server, owner, worker):
    job = _job(owner)
    Job().cancelJob(_reload(job))
    assert _reload(job)["status"] == CANCELED
    assert _claim(server, _key_token(worker)).json == {"job": None}


def test_cancel_revokes_data_token_but_not_job_token(server, owner, worker):
    job, body = _claimed(server, owner, _key_token(worker))
    Job().cancelJob(_reload(job))
    assert not _token_alive(body["dataToken"])
    assert _token_alive(body["jobToken"])


def test_dataToken_cannot_use_user_auth_routes(server, owner, worker):
    _, body = _claimed(server, owner, _key_token(worker))
    resp = server.request(
        path="/api_key", method="POST", token=body["dataToken"], params={"name": "x"}, exception=True
    )
    assert resp.status in ("401 Unauthorized", "403 Forbidden")


def test_rest_requeue_revokes_old_tokens_and_allows_new_claim(server, owner, worker):
    job, body = _claimed(server, owner, _key_token(worker))
    resp = server.request(
        path=f"/job/{job['_id']}", method="PUT", user=owner, params={"status": str(QUEUED)},
        exception=True,
    )
    assert resp.status == "200 OK"
    assert _reload(job)["status"] == QUEUED
    assert not _token_alive(body["jobToken"])
    assert not _token_alive(body["dataToken"])
    again = _claim(server, _key_token(worker)).json
    assert again["job"]["_id"] == str(job["_id"])
    assert _token_alive(again["jobToken"]) and _token_alive(again["dataToken"])


def test_running_job_without_lease_is_reaped(server, owner, worker):
    job = _job(owner)
    Job().updateJob(job, status=RUNNING)  # come un PUT status=2 su un job QUEUED
    Job().update({"_id": job["_id"]}, {"$unset": {"diademaLeaseUntil": ""}})  # lease assente
    assert "diademaLeaseUntil" not in _reload(job)
    assert _claim(server, _key_token(worker), caps=("lstai",)).json == {"job": None}
    assert _reload(job)["status"] == QUEUED


# ── fine job ─────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("final", [SUCCESS, ERROR])
def test_tokens_revoked_at_end_of_job(server, owner, worker, final):
    job, body = _claimed(server, owner, _key_token(worker))
    resp = server.request(
        path=f"/job/{job['_id']}",
        method="PUT",
        token=body["jobToken"],
        params={"status": str(final)},
        exception=True,
    )
    assert resp.status == "200 OK"
    assert _reload(job)["status"] == final
    assert not _token_alive(body["jobToken"])
    assert not _token_alive(body["dataToken"])


# ── stats (KEDA) ─────────────────────────────────────────────────────────────


def test_stats_counts_by_capability(server, owner, worker):
    _job(owner, caps=("freesurfer",))
    _job(owner, caps=("freesurfer",))
    _job(owner, caps=("mriqc",))
    _claimed_job = _job(owner, caps=("lstai",))  # sara' RUNNING
    other = Job().createJob(title="x", type="t", user=owner, handler="worker_handler")
    Job().updateJob(other, status=QUEUED)  # altro handler: non conta
    assert _claim(server, _key_token(worker), caps=("lstai",)).json["job"]["_id"] == str(
        _claimed_job["_id"]
    )

    resp = server.request(
        path="/diadema_pipeline/job/stats", token=_key_token(worker), exception=True
    )
    assert resp.status == "200 OK"
    assert resp.json == {
        "queued": {"freesurfer": 2, "mriqc": 1},
        "running": {"lstai": 1},
    }


def test_stats_admin_allowed(server, admin_user):
    resp = server.request(path="/diadema_pipeline/job/stats", user=admin_user, exception=True)
    assert resp.status == "200 OK"
    assert resp.json == {"queued": {}, "running": {}}


def test_stats_anonymous_is_401(server):
    resp = server.request(path="/diadema_pipeline/job/stats", exception=True)
    assert resp.status == "401 Unauthorized"


def test_stats_plain_user_is_403(server, owner, outsider):
    resp = server.request(path="/diadema_pipeline/job/stats", user=outsider, exception=True)
    assert resp.status == "403 Forbidden"


# ── nessun token nel documento job ───────────────────────────────────────────


def test_job_document_exposes_no_token_to_reader(server, owner, worker):
    job, body = _claimed(server, owner, _key_token(worker))
    resp = server.request(path=f"/job/{job['_id']}", user=owner, exception=True)
    assert resp.status == "200 OK"
    assert "jobInfoSpec" not in resp.json
    text = json.dumps(resp.json)
    assert body["jobToken"] not in text
    assert body["dataToken"] not in text

    # nemmeno nel documento salvato: niente token valido fuori dal claim
    stored = _reload(job).get("jobInfoSpec")
    if stored:
        assert not _token_alive(stored["headers"]["Girder-Token"])


def test_queued_job_has_no_usable_token_before_claim(server, owner):
    job = _job(owner)
    resp = server.request(path=f"/job/{job['_id']}", user=owner, exception=True)
    assert "jobInfoSpec" not in resp.json
    stored = _reload(job).get("jobInfoSpec")
    if stored:
        assert not _token_alive(stored["headers"]["Girder-Token"])
