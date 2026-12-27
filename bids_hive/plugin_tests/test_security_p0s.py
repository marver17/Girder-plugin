"""
Test di sicurezza P0.s: controllo di accesso sul cancel del batch. Descrivono il comportamento CORRETTO.
"""

import json

import pytest

pytestmark = pytest.mark.plugin("bids_hive")
from girder.constants import AccessType
from girder.models.folder import Folder
from girder.models.user import User
from girder_jobs.models.job import Job

from .test_batch import (  # noqa: F401
    _make_dataset,
    _pull_jobs,
    _run_batch,
    _set_status,
)
from .test_pull_jobs import _worker_api_url  # noqa: F401


@pytest.fixture
def admin_user(admin):
    return admin


@pytest.fixture
def user(user):
    return user


@pytest.fixture
def other(db):
    return User().createUser("other", "password", "Other", "User", "other@example.com")


# ── 4. cancelBatch con target non scrivibile ─────────────────────────────────


def _diadema(folder):
    return Folder().load(folder["_id"], force=True).get("diadema")


def test_cancel_batch_skips_unwritable_target(server, fsAssetstore, admin_user, user):
    own_root = _make_dataset(user, subjects=("sub-009",))
    own_folder = Folder().findOne({"name": "ses-01", "creatorId": user["_id"]})
    _make_dataset(admin_user, subjects=("sub-001",))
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
        targets=[{"folderId": str(own_folder["_id"]), "dispatch": "queued", "jobId": str(own_job["_id"])},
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
