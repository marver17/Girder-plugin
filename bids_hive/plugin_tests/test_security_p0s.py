"""
Test di sicurezza P0.s: controlli di accesso su processing di sessione,
derivatives_root e cancel batch. Descrivono il comportamento CORRETTO.
"""

import json

import pytest

pytestmark = pytest.mark.plugin("bids_hive")
from girder.constants import AccessType
from girder.models.folder import Folder
from girder.models.item import Item
from girder.models.user import User
from girder_jobs.models.job import Job

from .test_batch import (  # noqa: F401
    _make_dataset,
    _pull_jobs,
    _run_batch,
    _set_status,
)


@pytest.fixture
def admin_user(admin):
    return admin


@pytest.fixture
def user(user):
    return user


@pytest.fixture
def other(db):
    return User().createUser("other", "password", "Other", "User", "other@example.com")


# freesurfer: lo stato MRIQC lo scrive solo il server (PUT processing -> 403, test_pull_switch)
def _put_processing(server, user, folder_id, tool="freesurfer", data=None):
    return server.request(
        path=f"/bids_hive/session/{folder_id}/processing/{tool}",
        method="PUT",
        user=user,
        type="application/json",
        body=json.dumps(data or {"status": "running"}),
    )


def _diadema(folder):
    return Folder().load(folder["_id"], force=True).get("diadema")


@pytest.fixture
def folder_of_owner(user):
    """Sessione con un job Celery rimasto dall'upgrade: l'unico caso in cui il PUT processing scrive."""
    folder = Folder().createFolder(user, "ses-01", parentType="user", creator=user)
    job = Job().createJob(title="t", type="diadema_freesurfer", user=user)
    Folder().update({"_id": folder["_id"]}, {"$set": {"diadema.freesurfer.job_id": str(job["_id"])}})
    return Folder().load(folder["_id"], force=True)


# ── 1. updateSessionProcessing ───────────────────────────────────────────────


def test_session_processing_no_access_is_403_and_unchanged(server, folder_of_owner, other):
    before = _diadema(folder_of_owner)
    resp = _put_processing(server, other, folder_of_owner["_id"])
    assert resp.status == "403 Forbidden"
    assert _diadema(folder_of_owner) == before


def test_session_processing_read_only_is_403_and_unchanged(server, folder_of_owner, other):
    Folder().setUserAccess(folder_of_owner, other, AccessType.READ, save=True)
    before = _diadema(folder_of_owner)
    resp = _put_processing(server, other, folder_of_owner["_id"])
    assert resp.status == "403 Forbidden"
    assert _diadema(folder_of_owner) == before


def test_session_processing_owner_ok(server, folder_of_owner, user):
    resp = _put_processing(server, user, folder_of_owner["_id"])
    assert resp.status == "200 OK"
    assert _diadema(folder_of_owner)["freesurfer"]["status"] == "running"


def test_session_processing_invalid_id_is_400(server, user):
    resp = _put_processing(server, user, "non-un-id")
    assert resp.status == "400 Bad Request"


def test_session_processing_anonymous_is_401(server, folder_of_owner):
    resp = _put_processing(server, None, folder_of_owner["_id"])
    assert resp.status == "401 Unauthorized"


# ── 2. derivatives_root con overrideId ───────────────────────────────────────


def _derivatives_root(server, user, item, override):
    return server.request(
        path=f"/bids_hive/{item['_id']}/derivatives_root",
        method="GET",
        user=user,
        params={"overrideId": str(override)},
    )


@pytest.fixture
def own_item(user):
    folder = Folder().createFolder(user, "mia", parentType="user", creator=user)
    return Item().createItem("a.nii.gz", user, folder)


def test_derivatives_root_override_unreadable_folder_is_403(server, own_item, user, admin_user):
    secret = Folder().createFolder(
        admin_user, "SEGRETO-paziente", parentType="user", creator=admin_user
    )
    resp = _derivatives_root(server, user, own_item, secret["_id"])
    assert resp.status == "403 Forbidden"
    assert "SEGRETO" not in json.dumps(resp.json)


def test_derivatives_root_override_missing_folder_is_not_500(server, own_item, user):
    resp = _derivatives_root(server, user, own_item, "5f0000000000000000000000")
    assert resp.status in ("400 Bad Request", "404 Not Found")


def test_derivatives_root_override_malformed_id_is_not_500(server, own_item, user):
    resp = _derivatives_root(server, user, own_item, "non-un-id")
    assert resp.status in ("400 Bad Request", "404 Not Found")


# ── 4. cancelBatch con target non scrivibile ─────────────────────────────────


def test_cancel_batch_skips_unwritable_target(server, fsAssetstore, admin_user, user):
    own_root = _make_dataset(user, subjects=("sub-009",))
    own_folder = Folder().findOne({"name": "ses-01", "creatorId": user["_id"]})
    foreign_root = _make_dataset(admin_user, subjects=("sub-001",))
    foreign_folder = Folder().findOne({"name": "ses-01", "creatorId": admin_user["_id"]})

    # Batch costruito direttamente: runBatch oggi fallisce con 403 sul target altrui.
    from girder_bids_hive.models.batch import DiademaBatch
    own_job = Job().createJob(title="y", type="diadema", user=user, public=False)
    Folder().update(
        {"_id": own_folder["_id"]},
        {"$set": {
            "diadema.mriqc.status": "running",
            "diadema.mriqc.job_id": str(own_job["_id"]),
        }},
        multi=False,
    )
    created = DiademaBatch().createBatch(
        creator=user, tool_id="mriqc", root_folder=own_root, params={},
        targets=[{"folderId": str(own_folder["_id"]), "dispatch": "queued"},
                 {"folderId": str(foreign_folder["_id"]), "dispatch": "queued"}],
    )
    batch = {"batch_id": str(created["_id"])}

    # Il target altrui ha un job attivo che l'utente non deve poter annullare.
    foreign_job = Job().createJob(
        title="x", type="diadema", user=admin_user, public=False
    )
    Folder().update(
        {"_id": foreign_folder["_id"]},
        {"$set": {
            "diadema.mriqc.status": "running",
            "diadema.mriqc.job_id": str(foreign_job["_id"]),
        }},
        multi=False,
    )

    resp = server.request(
        path=f"/bids_hive/batch/{batch['batch_id']}/cancel",
        method="POST", user=user,
    )
    assert resp.status == "200 OK"
    assert resp.json["cancelled"] == 1
    assert resp.json["skipped"] == 1
    assert _diadema(foreign_folder)["mriqc"]["status"] == "running"
    assert Job().load(foreign_job["_id"], force=True)["status"] != 824


# ── Round 2 ──────────────────────────────────────────────────────────────────


def test_batch_run_malformed_folder_id_is_skipped_not_400(
    server, fsAssetstore, user
):
    """Un folderId malformato a metà lista viene saltato; gli altri partono e il batch esiste."""
    root = _make_dataset(user, subjects=("sub-001", "sub-002"), with_files=True)
    targets = server.request(
        path="/bids_hive/batch/targets", method="GET", user=user,
        params={"folderId": str(root["_id"]), "toolId": "mriqc"},
    ).json["targets"]
    assert len(targets) == 2

    resp = _run_batch(
        server, user, "mriqc", root,
        [{"folderId": targets[0]["folder_id"]}, {"folderId": "xyz"},
         {"folderId": targets[1]["folder_id"]}],
    )
    assert resp.status == "200 OK"
    assert resp.json["queued"] == 2
    assert resp.json["skipped"] == 1
    assert len(_pull_jobs()) == 2  # due job pull
    from girder_bids_hive.models.batch import DiademaBatch
    assert DiademaBatch().load(resp.json["batch_id"], force=True) is not None


@pytest.fixture
def private_chain(admin_user, user):
    """Collection privata > sub > ses-01; l'utente ha READ solo su ses-01."""
    from girder.models.collection import Collection

    coll = Collection().createCollection("COLL-riservata-xyz", admin_user, public=False)
    sub = Folder().createFolder(
        coll, "sub-RISERVATO-777", parentType="collection", creator=admin_user, public=False
    )
    ses = Folder().createFolder(
        sub, "ses-01", parentType="folder", creator=admin_user, public=False
    )
    Folder().setUserAccess(ses, user, AccessType.READ, save=True)
    return coll, sub, ses


def _assert_no_leak(resp):
    body = json.dumps(resp.json)
    assert "COLL-riservata-xyz" not in body
    assert "sub-RISERVATO-777" not in body


def test_derivatives_root_override_does_not_leak_ancestor_names(
    server, user, admin_user, private_chain
):
    _, _, ses = private_chain
    item = Item().createItem("a.nii.gz", admin_user, ses)
    resp = _derivatives_root(server, user, item, ses["_id"])
    assert resp.status == "200 OK"
    _assert_no_leak(resp)


def test_derivatives_root_auto_does_not_leak_ancestor_names(
    server, user, admin_user, private_chain
):
    _, sub, ses = private_chain
    Item().createItem("dataset_description.json", admin_user, sub)
    item = Item().createItem("a.nii.gz", admin_user, ses)
    resp = server.request(
        path=f"/bids_hive/{item['_id']}/derivatives_root", method="GET", user=user
    )
    assert resp.status == "200 OK"
    _assert_no_leak(resp)


def test_derivatives_root_auto_collection_fallback_does_not_leak_names(
    server, user, admin_user, private_chain
):
    _, _, ses = private_chain
    item = Item().createItem("a.nii.gz", admin_user, ses)
    resp = server.request(
        path=f"/bids_hive/{item['_id']}/derivatives_root", method="GET", user=user
    )
    _assert_no_leak(resp)
