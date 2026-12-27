"""
Revisione di sicurezza di F1.i: il worker ha solo il job token.

GET  /bids_hive/job/:jobId/file/:fileId   un file che il job puo' leggere
GET  /bids_hive/job/:jobId/files          una cartella dell'albero di un job sul bersaglio
POST /bids_hive/job/:jobId/release        il worker che si spegne restituisce il job

Solo dati sintetici.
"""

import io

import pytest

pytestmark = [
    pytest.mark.plugin("jobs"),
    pytest.mark.plugin("worker"),
    pytest.mark.plugin("bids_hive"),
]

from girder.exceptions import ValidationException
from girder.models.folder import Folder
from girder.models.item import Item
from girder.models.setting import Setting
from girder.models.upload import Upload
from girder.models.user import User
from girder_jobs.models.job import Job

from girder_bids_hive import pull_jobs, targets
from girder_bids_hive.models.worker_contact import WorkerContact
from girder_bids_hive.settings import PluginSettings

from .test_pull_jobs import (  # noqa: F401  (fixture)
    ERROR,
    QUEUED,
    RUNNING,
    SUCCESS,
    _job,
    _reload,
    _token_alive,
    _worker_api_url,
    owner,
)
from .test_pull_workers import OTHER, _approve_raw, _claim, _manifest, _pull, _queue, _set
from .test_targets import KIND, TOOL, target  # noqa: F401  (fixture)


@pytest.fixture
def user(owner):
    """Proprietario non admin (il primo utente, `owner`, e' admin e leggerebbe tutto)."""
    return User().createUser("plain", "password", "Plain", "User", "plain@example.com")


def _file(who, folder, name, data):
    item = Item().createItem(name, who, folder)
    return Upload().uploadFromFile(io.BytesIO(data), len(data), name, "item", item, who)


def _folder(who, parent, name, parent_type="folder"):
    return Folder().createFolder(parent, name, parentType=parent_type, creator=who)


@pytest.fixture
def session(server, user, fsAssetstore):
    """Job di sessione preso dal worker `remote`: (cartella, job, token, {ruolo: file})."""
    ses = _folder(user, user, "ses-01", "user")
    files = {n: _file(user, ses, f"{n}.bin", n.encode()) for n in ("input", "sidecar", "aux", "other")}
    job = Job().createJob(
        title="t", type="diadema_mriqc", user=user, handler="diadema_pull", public=False,
        kwargs={"tool_id": "mriqc", "participant_label": "001", "session_label": "01",
                "inputs": [{"item_id": str(files["input"]["itemId"]), "file_id": str(files["input"]["_id"]),
                            "sidecars": [{"file_id": str(files["sidecar"]["_id"]), "ext": ".json"}]}],
                "aux": [{"file_id": str(files["aux"]["_id"]), "path": "dataset_description.json"}]},
        otherFields={"diademaCaps": ["mriqc"], "tool": "mriqc", "sessionFolderId": str(ses["_id"])},
    )
    Folder().update({"_id": ses["_id"]}, {"$set": {"diadema.mriqc.status": "queued",
                                                   "diadema.mriqc.job_id": str(job["_id"])}})
    Job().scheduleJob(job)
    _set(_pull())
    token = _claim(server).json["jobToken"]
    return ses, Job().load(job["_id"], force=True), token, files


def _get(server, job, path, token=None, **kw):
    return server.request(path=f"/bids_hive/job/{job['_id']}/{path}", token=token, isJson=False,
                          exception=True, **kw)


def _status(resp):
    return int(resp.output_status.split()[0])


def _body(resp):
    return b"".join(c if isinstance(c, bytes) else c.encode() for c in resp.body)


def _put(server, job, token, **params):
    return server.request(path=f"/job/{job['_id']}", method="PUT", token=token,
                          params={k: str(v) for k, v in params.items()}, exception=True)


# ── niente token del proprietario ────────────────────────────────────────────


def test_claim_gives_only_the_job_token(server, session):
    _, job, _, _ = session
    _job(User().findOne({"login": "plain"}))
    payload = _claim(server).json
    assert "dataToken" not in payload
    assert len(_reload(job)["diademaTokens"]) == 1


def test_job_token_cannot_write_or_delete_data(server, user, session):
    ses, _, token, files = session
    for kw in ({"path": "/folder", "method": "POST", "params": {"parentId": str(ses["_id"]), "name": "x"}},
               {"path": f"/item/{files['input']['itemId']}", "method": "DELETE"},
               {"path": f"/file/{files['input']['_id']}/download", "isJson": False}):
        assert _status(server.request(token=token, exception=True, **kw)) in (401, 403), kw
    assert Item().load(files["input"]["itemId"], force=True)


# ── file del job di sessione ─────────────────────────────────────────────────


def test_job_reads_exactly_its_files(server, session):
    _, job, token, files = session
    for name in ("input", "sidecar", "aux"):
        resp = _get(server, job, f"file/{files[name]['_id']}", token)
        assert _status(resp) == 200 and _body(resp) == name.encode()
    assert _status(_get(server, job, f"file/{files['other']['_id']}", token)) == 403
    assert _status(_get(server, job, "files", token)) == 400  # un job di sessione non ha un albero


def test_file_needs_the_job_token(server, user, session):
    _, job, _, files = session
    path = f"file/{files['input']['_id']}"
    assert _status(_get(server, job, path)) == 401
    assert _status(_get(server, job, path, user=user)) == 403


@pytest.mark.parametrize("end,code", [("success", 401), ("cancel", 409), ("requeue", 401)])
def test_token_reads_nothing_after_the_job(server, session, end, code):
    _, job, token, files = session
    if end == "success":
        _put(server, job, token, status=SUCCESS)
    elif end == "cancel":
        Job().cancelJob(_reload(job))
    else:
        _put(server, job, token, status=QUEUED)
    assert _status(_get(server, job, f"file/{files['input']['_id']}", token)) == code


def test_owner_who_lost_read_blocks_the_download(server, owner, user, session):
    ses, job, token, files = session
    Folder().setUserAccess(Folder().load(ses["_id"], force=True), user, level=None, save=True)
    assert _status(_get(server, job, f"file/{files['input']['_id']}", token)) == 403


# ── albero del job sul bersaglio ─────────────────────────────────────────────


@pytest.fixture
def tree(target, owner, user, fsAssetstore):
    """Dataset con sottocartelle (una non leggibile dal proprietario del job) e un file fuori."""
    ds = _folder(user, user, "ds", "user")
    sub = _folder(user, ds, "sub-01")
    hidden = _folder(owner, ds, "hidden")
    Folder().setUserAccess(hidden, user, level=None, save=True)
    files = {"top": _file(user, ds, "top.json", b"top"), "deep": _file(user, sub, "deep.json", b"deep"),
             "hidden": _file(owner, hidden, "h.json", b"h"),
             "outside": _file(user, _folder(user, user, "out", "user"), "o.json", b"o")}
    out = targets.launch(KIND, Folder().load(ds["_id"], force=True), TOOL, user)
    token = pull_jobs.claim_job([TOOL], worker="w1")["jobToken"]
    return Job().load(out["job_id"], force=True), token, {"ds": ds, "sub": sub, "hidden": hidden}, files


def _list(server, job, token, folder=None):
    resp = server.request(path=f"/bids_hive/job/{job['_id']}/files", token=token, exception=True,
                          params={"folderId": str(folder["_id"])} if folder else {})
    return _status(resp), resp.json


def test_tree_is_listed_folder_by_folder(server, tree):
    job, token, folders, files = tree
    code, root = _list(server, job, token)
    assert code == 200
    assert [f["name"] for f in root["folders"]] == ["sub-01"]
    assert [(f["_id"], f["name"], f["link"]) for f in root["files"]] == [(str(files["top"]["_id"]), "top.json", False)]
    code, sub = _list(server, job, token, folders["sub"])
    assert code == 200 and [f["name"] for f in sub["files"]] == ["deep.json"]
    assert _list(server, job, token, folders["hidden"])[0] == 403
    assert _list(server, job, token, Folder().load(files["outside"]["itemId"], force=True, exc=False)
                 or Folder().findOne({"name": "out"}))[0] == 403


def test_tree_download_stays_inside_the_target(server, tree):
    job, token, _, files = tree
    for name, code in (("top", 200), ("deep", 200), ("hidden", 403), ("outside", 403)):
        assert _status(_get(server, job, f"file/{files[name]['_id']}", token)) == code, name


# ── revoca con job in corso ──────────────────────────────────────────────────


@pytest.mark.parametrize("workers", [[], [_pull(enabled=False)], [_pull(secret=OTHER)]],
                         ids=["removed", "disabled", "new secret"])
def test_revoking_a_worker_requeues_its_running_jobs(server, session, workers):
    _, job, token, files = session
    _set(*workers)
    doc = _reload(job)
    assert doc["status"] == QUEUED and doc["diademaTokens"] == []
    assert not _token_alive(token)
    assert _status(_put(server, job, token, progressMessage="x")) == 401
    assert bool(WorkerContact().collection.find_one({"_id": "remote"})) == bool(workers)


def test_revoking_with_no_attempts_left_is_error(server, session):
    _, job, _, _ = session
    Job().update({"_id": job["_id"]}, {"$set": {"diademaAttempts": pull_jobs.MAX_ATTEMPTS}})
    _set()
    assert _reload(job)["status"] == ERROR


def test_unrelated_setting_change_leaves_the_job_running(server, session):
    _, job, token, _ = session
    _set(_pull(), _pull("second", secret=OTHER))
    assert _reload(job)["status"] == RUNNING and _token_alive(token)


def test_removing_a_push_worker_leaves_its_job(server, owner):
    _set({"name": "p", "url": "http://p:8000", "tools": ["mriqc"]})
    job = _job(owner)
    pull_jobs.claim_job(["mriqc"], worker="p")
    _set()
    assert _reload(job)["status"] == RUNNING


# ── il worker restituisce il job ─────────────────────────────────────────────


def _release(server, job, token):
    return server.request(path=f"/bids_hive/job/{job['_id']}/release", method="POST", token=token,
                          exception=True)


def test_release_requeues_at_once_without_spending_an_attempt(server, session):
    _, job, token, _ = session
    Job().updateJob(job, progressMessage="MRIQC running", progressCurrent=20, progressTotal=100)
    assert _status(_release(server, job, token)) == 200
    doc = _reload(job)
    assert doc["status"] == QUEUED and doc["diademaAttempts"] == 0 and not _token_alive(token)
    assert doc["progress"]["message"] == "Worker terminated: job released."  # non l'ultimo progresso del tool
    assert doc["progress"]["current"] == 0


def test_releases_are_bounded(server, session):
    """activeDeadlineSeconds manda SIGTERM: un job piu' lungo del limite non deve girare per sempre."""
    _, job, token, _ = session
    for _ in range(2 * pull_jobs.MAX_ATTEMPTS):
        assert _status(_release(server, job, token)) == 200
        if _reload(job)["status"] == ERROR:
            return
        token = _claim(server).json["jobToken"]
    pytest.fail("release senza fine")


def test_release_needs_the_job_token(server, user, session):
    _, job, _, _ = session
    assert _status(server.request(path=f"/bids_hive/job/{job['_id']}/release", method="POST", user=user,
                                  exception=True)) == 403
    assert _reload(job)["status"] == RUNNING


# ── coda per KEDA ────────────────────────────────────────────────────────────


def test_queue_counts_only_what_the_last_contact_can_take(server, owner):
    _set(_pull(tools=["mriqc", "lstai"]))
    _approve_raw(_manifest("1"))
    _job(owner), _job(owner, caps=["lstai"])
    assert _queue(server).json == {"queued": 2}  # nessun contatto: serve il primo pod
    body = {"tools": ["mriqc"], "manifests": {"mriqc": _manifest("2")}}
    assert _claim(server, body=body).json == {"job": None}
    assert _queue(server).json == {"queued": 0}  # manifest diverso, e lstai non dichiarato
    _approve_raw(_manifest("2"))
    assert _queue(server).json == {"queued": 1}


@pytest.mark.parametrize("url", ["http://[2002:808:808::1]:8000", "http://[2001:0:1::1]:8000"])
def test_tunnelled_ipv6_is_not_internal(db, url):
    with pytest.raises(ValidationException):
        Setting().set(PluginSettings.WORKERS, [{"name": "a", "url": url, "tools": ["mriqc"]}])
