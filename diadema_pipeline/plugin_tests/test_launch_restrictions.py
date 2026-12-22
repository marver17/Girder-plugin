"""
Comparsa dei pannelli e utenti abilitati al lancio (diadema.panel_modes, diadema.launch_users).
Lista vuota = nessuna restrizione oltre a WRITE; gli admin sono sempre abilitati.
"""

import json

import pytest

pytestmark = pytest.mark.plugin("diadema_pipeline")
from girder.constants import AccessType, TokenScope
from girder.models.folder import Folder
from girder.models.item import Item
from girder.models.setting import Setting
from girder.models.token import Token
from girder.models.user import User

from .test_basic import _make_session
from .test_batch import _make_dataset, _run_batch, no_dispatch  # noqa: F401

LAUNCH = "diadema.launch_users"


@pytest.fixture
def other(db):
    return User().createUser("other", "password", "Other", "User", "other@example.com")


@pytest.fixture
def shared_session(admin, other):
    """Sessione dell'admin su cui `other` ha WRITE."""
    ses, _ = _make_session(admin, "sub-001")
    acl = Folder().getFullAccessList(ses)
    acl["users"].append({"id": other["_id"], "level": AccessType.WRITE})
    # ricorsivo: anche anat/ e i suoi item (rotta processing a livello item)
    return Folder().setAccessList(ses, acl, save=True, recurse=True, user=admin)


def _run(server, user, ses, tool="freesurfer"):
    return server.request(path=f"/diadema_pipeline/session/{ses['_id']}/run/{tool}",
                          method="POST", user=user)


def _put_settings(server, admin, value):
    return server.request(path="/diadema_pipeline/settings", method="PUT", user=admin,
                          type="application/json", body=json.dumps(value))


def test_no_restriction_by_default(server, fsAssetstore, shared_session, other, no_dispatch):
    assert _run(server, other, shared_session).status == "200 OK"
    assert len(no_dispatch) == 1


def test_restricted_user_cannot_run(server, fsAssetstore, admin, shared_session, other, no_dispatch):
    Setting().set(LAUNCH, [str(admin["_id"])])
    assert _run(server, other, shared_session).status == "403 Forbidden"
    assert no_dispatch == []


def test_listed_user_can_run(server, fsAssetstore, shared_session, other, no_dispatch):
    Setting().set(LAUNCH, [str(other["_id"])])
    assert _run(server, other, shared_session).status == "200 OK"


def test_admin_always_allowed(server, fsAssetstore, admin, shared_session, other, no_dispatch):
    Setting().set(LAUNCH, [str(other["_id"])])
    assert _run(server, admin, shared_session).status == "200 OK"


@pytest.mark.parametrize("action", ["cancel", "reset"])
def test_restricted_user_cannot_cancel_or_reset(server, fsAssetstore, shared_session, admin, other,
                                                no_dispatch, action):
    assert _run(server, admin, shared_session).status == "200 OK"
    Setting().set(LAUNCH, [str(admin["_id"])])
    resp = server.request(path=f"/diadema_pipeline/session/{shared_session['_id']}/{action}/freesurfer",
                          method="POST", user=other)
    assert resp.status == "403 Forbidden"
    status = Folder().load(shared_session["_id"], force=True)["diadema"]["freesurfer"]["status"]
    assert status == "queued"


def test_restricted_user_cannot_run_batch(server, fsAssetstore, admin, other, no_dispatch):
    root = _make_dataset(other)
    Setting().set(LAUNCH, [str(admin["_id"])])
    sessions = list(Folder().find({"name": "ses-01"}))
    resp = _run_batch(server, other, "freesurfer", root, [{"folderId": str(s["_id"])} for s in sessions])
    assert resp.status == "403 Forbidden"
    assert no_dispatch == []


def test_widget_settings_can_launch(server, fsAssetstore, admin, other):
    Setting().set(LAUNCH, [str(admin["_id"])])
    body = server.request(path="/diadema_pipeline/widget_settings", user=other).json
    assert body["can_launch"] is False
    assert LAUNCH not in body
    assert server.request(path="/diadema_pipeline/widget_settings", user=admin).json["can_launch"] is True


def test_panel_modes_default(server, fsAssetstore, other):
    body = server.request(path="/diadema_pipeline/widget_settings", user=other).json
    assert body["diadema.panel_modes"] == {
        "dataset": "open", "subject": "collapsed", "session": "collapsed", "item": "hidden"}


@pytest.mark.parametrize("value", [
    {"diadema.panel_modes": {"dataset": "open"}},  # livelli mancanti
    {"diadema.panel_modes": {"dataset": "open", "subject": "x", "session": "open", "item": "open"}},
    {LAUNCH: ["non-un-id"]},
    {LAUNCH: "stringa"},
])
def test_invalid_settings_rejected(server, fsAssetstore, admin, value):
    assert _put_settings(server, admin, value).status == "400 Bad Request"


def test_launch_users_saved_without_duplicates(server, fsAssetstore, admin, other):
    uid = str(other["_id"])
    assert _put_settings(server, admin, {LAUNCH: [uid, uid]}).status == "200 OK"
    assert Setting().get(LAUNCH) == [uid]


def test_can_launch_true_without_restriction(server, fsAssetstore, other):
    assert server.request(path="/diadema_pipeline/widget_settings", user=other).json["can_launch"] is True


def test_restricted_user_cannot_cancel_batch(server, fsAssetstore, admin, other, no_dispatch):
    root = _make_dataset(other)
    sessions = list(Folder().find({"name": "ses-01"}))
    resp = _run_batch(server, other, "freesurfer", root, [{"folderId": str(s["_id"])} for s in sessions])
    assert resp.status == "200 OK", resp.json
    Setting().set(LAUNCH, [str(admin["_id"])])
    resp = server.request(path=f"/diadema_pipeline/batch/{resp.json['batch_id']}/cancel",
                          method="POST", user=other)
    assert resp.status == "403 Forbidden"
    assert {Folder().load(s["_id"], force=True)["diadema"]["freesurfer"]["status"] for s in sessions} == {"queued"}


# ── PUT processing: chi non può lanciare non riscrive lo stato; il token del job sì ────────


def _processing_paths(ses):
    item = Item().findOne({"name": "sub-001_ses-01_T1w.nii.gz"})
    return [f"/diadema_pipeline/session/{ses['_id']}/processing/freesurfer",
            f"/diadema_pipeline/{item['_id']}/processing/freesurfer"]


def _put(server, path, user=None, token=None, status="cancelled"):
    return server.request(path=path, method="PUT", user=user, token=token,
                          type="application/json", body=json.dumps({"status": status}))


@pytest.mark.parametrize("which", [0, 1], ids=["sessione", "item"])
def test_restricted_user_cannot_write_processing(server, fsAssetstore, admin, shared_session, other,
                                                 no_dispatch, which):
    assert _run(server, admin, shared_session).status == "200 OK"
    Setting().set(LAUNCH, [str(admin["_id"])])
    path = _processing_paths(shared_session)[which]
    assert _put(server, path, user=other).status == "403 Forbidden"
    assert Folder().load(shared_session["_id"], force=True)["diadema"]["freesurfer"]["status"] == "queued"


@pytest.mark.parametrize("which", [0, 1], ids=["sessione", "item"])
def test_job_token_writes_processing_even_if_owner_delisted(server, fsAssetstore, admin, shared_session,
                                                            other, no_dispatch, which):
    """Il proprietario esce dalla lista a job avviato: il suo worker deve poter chiudere il job."""
    assert _run(server, other, shared_session).status == "200 OK"
    Setting().set(LAUNCH, [str(admin["_id"])])
    job_id = Folder().load(shared_session["_id"], force=True)["diadema"]["freesurfer"]["job_id"]
    tok = Token().createToken(user=other, days=1,
                              scope=[TokenScope.DATA_READ, TokenScope.DATA_WRITE, f"jobs.job_{job_id}"])
    path = _processing_paths(shared_session)[which]
    assert _put(server, path, token=str(tok["_id"]), status="running").status == "200 OK"
    # un token dello stesso utente senza lo scope del job non basta
    plain = Token().createToken(user=other, days=1, scope=[TokenScope.DATA_READ, TokenScope.DATA_WRITE])
    assert _put(server, path, token=str(plain["_id"])).status == "403 Forbidden"


def test_deleted_user_dropped_from_launch_users(server, fsAssetstore, admin, other):
    gone = User().createUser("gone", "password", "Gone", "User", "gone@example.com")
    Setting().set(LAUNCH, [str(other["_id"]), str(gone["_id"])])
    User().remove(gone)
    # ConfigView rimanda la lista intera: non deve diventare un 400 permanente
    resp = _put_settings(server, admin, {LAUNCH: [str(other["_id"]), str(gone["_id"])],
                                         "diadema.mriqc_output_dir": "/tmp/x"})
    assert resp.status == "200 OK", resp.json
    assert Setting().get(LAUNCH) == [str(other["_id"])]


def test_all_users_deleted_does_not_lift_restriction(server, fsAssetstore, admin):
    gone = User().createUser("gone2", "password", "Gone", "User", "gone2@example.com")
    Setting().set(LAUNCH, [str(gone["_id"])])
    User().remove(gone)
    resp = _put_settings(server, admin, {LAUNCH: [str(gone["_id"])]})
    assert resp.status == "400 Bad Request"
    assert Setting().get(LAUNCH) == [str(gone["_id"])]  # resta fail-closed: solo admin
    # la rimozione esplicita resta possibile
    assert _put_settings(server, admin, {LAUNCH: []}).status == "200 OK"


def test_invalid_key_does_not_save_others(server, fsAssetstore, admin):
    resp = _put_settings(server, admin, {"diadema.mriqc_output_dir": "/tmp/nuovo", LAUNCH: ["non-un-id"]})
    assert resp.status == "400 Bad Request"
    assert Setting().get("diadema.mriqc_output_dir") != "/tmp/nuovo"
