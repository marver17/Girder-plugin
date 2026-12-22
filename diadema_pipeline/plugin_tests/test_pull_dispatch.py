"""
Test F1.c1 (passo 1): stato DIADEMA di una sessione guidato dagli eventi del job pull,
annullamento, reset, cleanup, race del claim e rotte label.
Descrivono il comportamento CORRETTO (design F1.c, sezioni 3 e 6): sul codice attuale falliscono.

Il dispatch (`runSessionTool` -> job `diadema_pull`) non esiste ancora: qui il job pull viene
creato a mano con `Job().createJob` + `scheduleJob` e legato alla sessione scrivendo a mano
`diadema.mriqc.status` / `job_id` sul folder (e `queued` sugli item), come farebbe il dispatch.

Numeri = sezione 7 del design: 9-14 (sync dagli eventi), 21-27 (cancel, reset, force_cancelled,
cleanup, race del claim, rotte label).

Solo dati sintetici.
"""

import json

import pytest

pytestmark = [
    pytest.mark.plugin("jobs"),
    pytest.mark.plugin("worker"),
    pytest.mark.plugin("diadema_pipeline"),
]

from girder import events
from girder.models.folder import Folder
from girder.models.item import Item
from girder.models.token import Token
from girder_jobs.constants import JobStatus
from girder_jobs.models.job import Job

# fixture (incluse le autouse) e helper del contratto pull
from .test_batch import _make_dataset
from .test_pull_jobs import (  # noqa: F401
    CANCELED,
    ERROR,
    QUEUED,
    RUNNING,
    SUCCESS,
    _claim,
    _claimed,
    _expire_lease,
    _key_token,
    _make_worker,
    _reload,
    _token_alive,
    _worker_api_url,
    admin_user,
    outsider,
    owner,
    worker,
    worker2,
)

TOOL = "mriqc"
GENERIC_ERROR = "Error while running the job."


# ── helper ───────────────────────────────────────────────────────────────────


@pytest.fixture
def session(server, owner):
    """Sessione sub-001/ses-01 con un NIfTI sintetico; ritorna (cartella, [item])."""
    _make_dataset(owner, subjects=("sub-001",), sessions=("ses-01",))
    folder = Folder().findOne({"name": "ses-01"})
    items = list(Item().find({"name": {"$regex": r"\.nii\.gz$"}}))
    assert len(items) == 1
    return folder, items


def _pull_job(owner, folder, schedule=True):
    """Job pull legato alla sessione come lo lascerebbe il dispatch (design sez. 1-2)."""
    from girder_diadema_pipeline.rest import _session_nifti_query

    # input = tutti i NIfTI della sessione sintetica (come li lascerebbe il dispatch)
    inputs = sorted(
        (
            {"item_id": str(i["_id"]), "file_id": None, "modality": "T1w", "datatype": "anat"}
            for i in Item().find(_session_nifti_query(folder))
        ),
        key=lambda r: r["item_id"],
    )
    job = Job().createJob(
        title="DIADEMA MRI QC – sessione " + str(folder["_id"]),
        type="diadema_mriqc",
        user=owner,
        handler="diadema_pull",
        public=False,
        kwargs={"tool_id": TOOL, "participant_label": "001", "session_label": "01", "inputs": inputs},
        otherFields={
            "diademaCaps": [TOOL],
            "sessionFolderId": str(folder["_id"]),
            "tool": TOOL,
        },
    )
    _bind(folder, job)
    if schedule:
        Job().scheduleJob(Job().load(job["_id"], force=True))
    return Job().load(job["_id"], force=True)


def _bind(folder, job, status="queued"):
    """Scrive stato e job_id sulla sessione e sugli item (come il dispatch, prima di scheduleJob)."""
    Folder().update(
        {"_id": folder["_id"]},
        {"$set": {f"diadema.{TOOL}.status": status, f"diadema.{TOOL}.job_id": str(job["_id"])}},
    )
    Item().update(
        {"folderId": {"$exists": True}, "name": {"$regex": r"\.nii\.gz$"}},
        {"$set": {f"diadema.{TOOL}.status": status}},
        multi=True,
    )


def _sess(folder):
    return (Folder().load(folder["_id"], force=True).get("diadema") or {}).get(TOOL) or {}


def _item_status(item):
    return ((Item().load(item["_id"], force=True).get("diadema") or {}).get(TOOL) or {}).get("status")


def _put(server, token, job, **params):
    return server.request(
        path=f"/job/{job['_id']}",
        method="PUT",
        token=token,
        params={k: str(v) for k, v in params.items()},
        exception=True,
    )


def _statuses_in_timestamps(job):
    return [t["status"] for t in _reload(job).get("timestamps", [])]


def _live_tokens_of(user):
    return Token().find({"userId": user["_id"]}).count()


# ── 9-14: stato DIADEMA scritto dal server dagli eventi del job ──────────────


def test_claim_sets_session_and_items_running(server, owner, worker, session):
    """9: il claim (job RUNNING) porta sessione e item a `running`."""
    folder, items = session
    job = _pull_job(owner, folder)
    assert _sess(folder)["status"] == "queued"

    resp = _claim(server, _key_token(worker))
    assert resp.json["job"]["_id"] == str(job["_id"])

    assert _sess(folder)["status"] == "running"
    assert _item_status(items[0]) == "running"


def test_expired_lease_requeues_session(server, owner, worker, session):
    """10a: lease scaduta -> job QUEUED -> sessione e item tornano `queued`."""
    folder, items = session
    job = _pull_job(owner, folder)
    _claim(server, _key_token(worker))
    assert _sess(folder)["status"] == "running"

    _expire_lease(job)
    # un claim con capacita' non compatibili fa girare il reaper senza riprendere il job
    assert _claim(server, _key_token(worker), caps=("gpu",)).json == {"job": None}
    assert _reload(job)["status"] == QUEUED
    assert _sess(folder)["status"] == "queued"
    assert _item_status(items[0]) == "queued"


def test_attempts_exhausted_sets_session_error(server, owner, worker, session):
    """10b: tentativi esauriti -> job ERROR -> sessione e item `error`."""
    folder, items = session
    job = _pull_job(owner, folder)
    _claim(server, _key_token(worker))

    _expire_lease(job, attempts=3)
    _claim(server, _key_token(worker), caps=("gpu",))
    assert _reload(job)["status"] == ERROR
    assert _sess(folder)["status"] == "error"
    assert _item_status(items[0]) == "error"


def test_job_error_sets_session_error_with_generic_message(server, owner, worker, session):
    """11: PUT ERROR col job token -> `error`, messaggio generico (mai il log del worker)."""
    folder, items = session
    job = _pull_job(owner, folder)
    body = _claim(server, _key_token(worker)).json

    resp = _put(server, body["jobToken"], job, status=ERROR, log="stderr riservato /data/sub-001")
    assert resp.status == "200 OK"

    state = _sess(folder)
    assert state["status"] == "error"
    assert state["error"]["message"] == GENERIC_ERROR
    assert state["error"]["timestamp"]
    assert "riservato" not in json.dumps(state)
    assert _item_status(items[0]) == "error"


def test_success_without_results_sets_session_error(server, owner, worker, session):
    """12: SUCCESS senza che i risultati siano arrivati -> `error`, non `completed`."""
    folder, items = session
    job = _pull_job(owner, folder)
    body = _claim(server, _key_token(worker)).json

    assert _put(server, body["jobToken"], job, status=SUCCESS).status == "200 OK"

    state = _sess(folder)
    assert state["status"] == "error"
    assert state["error"]["message"] == "Job finished without results."
    assert _item_status(items[0]) == "error"


@pytest.mark.parametrize("final", [ERROR, CANCELED])
def test_old_job_end_does_not_touch_relaunched_session(server, owner, worker, session, final):
    """13: un vecchio job (job_id diverso) che finisce non tocca la sessione rilanciata."""
    folder, items = session
    old = _pull_job(owner, folder)
    old_body = _claim(server, _key_token(worker)).json  # old RUNNING

    new = _pull_job(owner, folder)  # rilancio: la sessione punta al nuovo job
    assert _sess(folder)["job_id"] == str(new["_id"])
    assert _sess(folder)["status"] == "queued"

    if final == ERROR:
        _put(server, old_body["jobToken"], old, status=ERROR)
    else:
        Job().cancelJob(_reload(old))
    assert _reload(old)["status"] == final

    assert _sess(folder)["status"] == "queued"
    assert _sess(folder)["job_id"] == str(new["_id"])
    assert _item_status(items[0]) == "queued"


def test_celery_diadema_job_does_not_touch_session(server, owner, session):
    """14: il cambio di stato di un job DIADEMA non-pull (Celery) non tocca la sessione."""
    folder, items = session
    job = Job().createJob(
        title="t",
        type="diadema_mriqc",
        user=owner,
        handler="worker_handler",
        otherFields={"sessionFolderId": str(folder["_id"]), "tool": TOOL},
    )
    _bind(folder, job, status="running")
    Job().updateJob(job, status=QUEUED)
    Job().updateJob(Job().load(job["_id"], force=True), status=RUNNING)
    Job().updateJob(Job().load(job["_id"], force=True), status=ERROR)

    assert _sess(folder)["status"] == "running"
    assert _item_status(items[0]) == "running"


# ── 21-23: cancel e reset ────────────────────────────────────────────────────


def test_cancel_queued_pull_job(server, owner, worker, session):
    """21: cancel di un job QUEUED -> CANCELED (niente 824), sessione e item cancelled, mai claimato."""
    folder, items = session
    job = _pull_job(owner, folder)

    resp = server.request(
        path=f"/diadema_pipeline/session/{folder['_id']}/cancel/{TOOL}",
        method="POST",
        user=owner,
        exception=True,
    )
    assert resp.status == "200 OK"

    assert _reload(job)["status"] == CANCELED
    assert 824 not in _statuses_in_timestamps(job)
    assert _sess(folder)["status"] == "cancelled"
    assert _item_status(items[0]) == "cancelled"
    assert _claim(server, _key_token(worker)).json == {"job": None}


def test_cancel_running_pull_job_is_seen_by_worker(server, owner, worker, session):
    """22a: cancel di un job RUNNING -> il worker legge status 5, il token dati e' revocato."""
    folder, items = session
    job = _pull_job(owner, folder)
    body = _claim(server, _key_token(worker)).json

    resp = server.request(
        path=f"/diadema_pipeline/session/{folder['_id']}/cancel/{TOOL}",
        method="POST",
        user=owner,
        exception=True,
    )
    assert resp.status == "200 OK"

    got = server.request(path=f"/job/{job['_id']}", token=body["jobToken"], exception=True)
    assert got.json["status"] == CANCELED
    assert 824 not in _statuses_in_timestamps(job)
    assert not _token_alive(body["dataToken"])
    assert _sess(folder)["status"] == "cancelled"
    assert _item_status(items[0]) == "cancelled"


@pytest.mark.parametrize("route", ["derivative", "results"])
def test_cancelled_job_rejects_results_endpoints(server, owner, worker, session, route):
    """22b: dopo il cancel derivato e risultati danno 409 (richiede gli endpoint del passo 3)."""
    folder, _ = session
    job = _pull_job(owner, folder)
    body = _claim(server, _key_token(worker)).json
    Job().cancelJob(_reload(job))

    if route == "derivative":
        resp = server.request(
            path=f"/diadema_pipeline/job/{job['_id']}/derivative",
            method="POST",
            token=body["jobToken"],
            params={"name": "x_T1w.json", "datatype": "anat"},
            body=b"{}",
            type="application/octet-stream",
            exception=True,
        )
    else:
        resp = server.request(
            path=f"/diadema_pipeline/job/{job['_id']}/results",
            method="POST",
            token=body["jobToken"],
            body=json.dumps({"results": {}, "items": {}}),
            type="application/json",
            exception=True,
        )
    assert resp.status == "409 Conflict"


@pytest.mark.parametrize("claimed", [False, True])
def test_reset_active_pull_job_cancels_it_properly(server, owner, worker, session, claimed):
    """23: reset di un job pull attivo -> CANCELED con timestamps validi, token dati revocato, item liberi."""
    folder, items = session
    job = _pull_job(owner, folder)
    body = _claim(server, _key_token(worker)).json if claimed else None

    resp = server.request(
        path=f"/diadema_pipeline/session/{folder['_id']}/reset/{TOOL}",
        method="POST",
        user=owner,
        exception=True,
    )
    assert resp.status == "200 OK"

    assert _reload(job)["status"] == CANCELED
    assert _statuses_in_timestamps(job)[-1] == CANCELED  # transizione vera, non $set forzato
    if body:
        assert not _token_alive(body["dataToken"])
    assert _sess(folder)["status"] == "cancelled"
    assert _item_status(items[0]) is None


# ── 24: force_cancelled ──────────────────────────────────────────────────────


def _force(server, user, job):
    return server.request(
        path=f"/diadema_pipeline/job/{job['_id']}/force_cancelled",
        method="POST",
        user=user,
        exception=True,
    )


def test_force_cancelled_rejects_pull_job(server, owner, worker, session):
    """24a: force_cancelled su un job diadema_pull -> 400, nessuna modifica."""
    folder, _ = session
    job = _pull_job(owner, folder)
    _claim(server, _key_token(worker))

    assert _force(server, owner, job).status == "400 Bad Request"
    assert _reload(job)["status"] == RUNNING


def test_force_cancelled_rejects_other_job_type(server, owner):
    """24b: force_cancelled su un job di un altro tipo -> 400, nessuna modifica."""
    job = Job().createJob(title="t", type="altro_tipo", user=owner, handler="worker_handler")
    Job().updateJob(job, status=QUEUED)

    assert _force(server, owner, job).status == "400 Bad Request"
    assert _reload(job)["status"] == QUEUED


def test_force_cancelled_celery_diadema_job_in_824(server, owner):
    """24c: un job Celery DIADEMA in 824 si forza ancora a CANCELED (200)."""
    job = Job().createJob(title="t", type="diadema_mriqc", user=owner, handler="worker_handler")
    Job().update({"_id": job["_id"]}, {"$set": {"status": 824}})

    resp = _force(server, owner, job)
    assert resp.status == "200 OK"
    assert _reload(job)["status"] == CANCELED


# ── 25: cleanupStuckJobs ─────────────────────────────────────────────────────


def _cleanup(server, admin_user, dry_run):
    return server.request(
        path="/diadema_pipeline/cleanup_stuck_jobs",
        method="POST",
        user=admin_user,
        params={"dryRun": "true" if dry_run else "false"},
        exception=True,
    )


def _celery_stuck_job(owner):
    job = Job().createJob(title="t", type="diadema_mriqc", user=owner, handler="worker_handler")
    Job().updateJob(job, status=QUEUED)
    Job().updateJob(Job().load(job["_id"], force=True), status=RUNNING)
    return job


def test_cleanup_leaves_pull_jobs_to_the_reaper(server, owner, worker, admin_user, session):
    """25: pull con lease valida intatto; lease scaduta rimessa in coda (non ERROR); Celery fermi -> ERROR."""
    folder, _ = session
    valid = _pull_job(owner, folder)
    _claim(server, _key_token(worker))  # valid RUNNING con lease valida
    expired = Job().createJob(
        title="t", type="diadema_mriqc", user=owner, handler="diadema_pull",
        otherFields={"diademaCaps": ["lst"]},
    )
    Job().scheduleJob(Job().load(expired["_id"], force=True))
    _claim(server, _key_token(worker), caps=("lst",))
    _expire_lease(expired)
    celery = _celery_stuck_job(owner)

    resp = _cleanup(server, admin_user, dry_run=False)
    assert resp.status == "200 OK"

    assert _reload(valid)["status"] == RUNNING
    assert _reload(expired)["status"] == QUEUED
    assert _reload(celery)["status"] == ERROR
    assert str(valid["_id"]) not in [j["id"] for j in resp.json["jobs"]]


def test_cleanup_queued_pull_job_untouched(server, owner, admin_user, session):
    """25b: un pull job QUEUED non e' "bloccato": cleanup non lo porta a ERROR."""
    folder, _ = session
    job = _pull_job(owner, folder)
    _cleanup(server, admin_user, dry_run=False)
    assert _reload(job)["status"] == QUEUED


def test_cleanup_dry_run_touches_nothing(server, owner, worker, admin_user, session):
    """25c: dryRun non modifica nulla, nemmeno via reaper."""
    folder, _ = session
    job = _pull_job(owner, folder)
    _claim(server, _key_token(worker))
    _expire_lease(job)
    celery = _celery_stuck_job(owner)

    resp = _cleanup(server, admin_user, dry_run=True)
    assert resp.status == "200 OK"
    assert _reload(job)["status"] == RUNNING
    assert _reload(celery)["status"] == RUNNING
    assert resp.json["jobs_found"] == 1  # solo il job Celery


# ── 26: race del claim ───────────────────────────────────────────────────────


def test_claim_race_job_cancelled_while_claiming(server, owner, worker, session):
    """26: il job viene cancellato mentre il claim lo porta a RUNNING -> {"job": None}, nessun token vivo."""
    folder, _ = session
    job = _pull_job(owner, folder)

    def _cancel_at_running(event):
        j = event.info["job"]
        if j["handler"] == "diadema_pull" and j["status"] == RUNNING:
            events.unbind("jobs.job.update.after", "test_race")  # una volta sola
            Job().cancelJob(Job().load(j["_id"], force=True))  # dict separato, come due richieste

    events.bind("jobs.job.update.after", "test_race", _cancel_at_running)
    try:
        resp = _claim(server, _key_token(worker))
    finally:
        events.unbind("jobs.job.update.after", "test_race")

    assert resp.json == {"job": None}
    assert _reload(job)["status"] == CANCELED
    assert _live_tokens_of(owner) == 0  # nessun token dati del proprietario
    assert Token().find({"scope": f"jobs.job_{job['_id']}"}).count() == 0


def test_claim_race_cancel_with_stale_dict_revokes_data_token(server, owner, worker, session):
    """26b: cancel con dict caricato PRIMA della scrittura dei token -> il token dati e' gia' revocato."""
    folder, _ = session
    job = _pull_job(owner, folder)
    stale = Job().load(job["_id"], force=True)  # senza diademaTokens
    seen = []

    def _cancel_on_tokens(event):
        j = event.info["job"]
        if j["handler"] == "diadema_pull" and j["status"] == RUNNING and j.get("diademaTokens"):
            events.unbind("jobs.job.update.after", "test_race2")
            Job().cancelJob(stale)
            seen.append(_live_tokens_of(owner))  # subito dopo il cancel, prima del controllo del claim

    events.bind("jobs.job.update.after", "test_race2", _cancel_on_tokens)
    try:
        resp = _claim(server, _key_token(worker))
    finally:
        events.unbind("jobs.job.update.after", "test_race2")

    assert seen == [0]
    assert resp.json == {"job": None}
    assert _reload(job)["status"] == CANCELED
    assert _live_tokens_of(owner) == 0


# ── 27: rotte label con HttpError ────────────────────────────────────────────


@pytest.mark.parametrize("route", ["participant_label", "files"])
def test_label_routes_survive_session_label_httperror(
    server, owner, session, monkeypatch, route
):
    """27: bids_resolve_session_label solleva HttpError(403) -> 200 con session_label null."""
    from girder_client import HttpError

    from girder_diadema_pipeline.tasks import _helpers

    def _boom(gc, folder_id):
        raise HttpError(403, "forbidden", "folder/x", "GET")

    monkeypatch.setattr(_helpers, "bids_resolve_session_label", _boom)
    # niente rete: gli altri helper non devono chiamare il server
    monkeypatch.setattr(_helpers, "bids_resolve_participant_label_from_folder", lambda *a, **k: "001")
    monkeypatch.setattr(_helpers, "bids_list_session_files", lambda *a, **k: [])

    folder, _ = session
    resp = server.request(
        path=f"/diadema_pipeline/session/{folder['_id']}/{route}",
        user=owner,
        exception=True,
    )
    assert resp.status == "200 OK"
    assert resp.json["session_label"] is None


@pytest.mark.parametrize("action", ["cancel", "reset"])
def test_outsider_cannot_cancel_or_reset(server, owner, outsider, worker, session, action):
    """Un utente senza WRITE sulla sessione riceve 403 e il job pull resta com'e'."""
    folder, _ = session
    job = _pull_job(owner, folder)
    _claim(server, _key_token(worker))

    resp = server.request(
        path=f"/diadema_pipeline/session/{folder['_id']}/{action}/{TOOL}",
        method="POST",
        user=outsider,
    )
    assert resp.status == "403 Forbidden"
    assert _reload(job)["status"] == RUNNING
    assert _sess(folder)["status"] == "running"


def test_error_propagates_only_to_input_items(server, owner, worker, session):
    """Dopo claim ed ERROR il FLAIR (non input) resta senza stato mriqc, il T1w va in error."""
    folder, items = session
    job = _pull_job(owner, folder)  # input = solo il T1w presente ora
    anat = Folder().findOne({"name": "anat"})
    flair = Item().createItem("sub-001_ses-01_FLAIR.nii.gz", owner, anat)  # non e' un input
    body = _claim(server, _key_token(worker)).json
    assert _item_status(items[0]) == "running"
    assert _item_status(flair) is None

    _put(server, body["jobToken"], job, status=ERROR)

    assert _sess(folder)["status"] == "error"
    assert _item_status(items[0]) == "error"
    assert _item_status(flair) is None
