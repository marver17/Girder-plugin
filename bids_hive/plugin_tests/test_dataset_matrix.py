"""
GET /bids_hive/dataset/:id/matrix: unita' (sessioni o soggetti senza sessioni) di un dataset con dati e stati
per tool in una sola risposta, con i permessi di Girder. Solo dati sintetici.
"""

import time

import pytest
from bson import ObjectId

pytestmark = [
    pytest.mark.plugin("jobs"),
    pytest.mark.plugin("worker"),
    pytest.mark.plugin("bids_hive"),
]

from girder.constants import AccessType
from girder.models.folder import Folder
from girder.models.item import Item
from girder.models.setting import Setting
from girder_jobs.models.job import Job

from girder_bids_hive.settings import PluginSettings

from .test_pull_jobs import outsider, owner  # noqa: F401


def _folder(parent, name, user, ptype="folder"):
    return Folder().createFolder(parent, name, parentType=ptype, creator=user, reuseExisting=True)


def _item(folder, name, user, size=10):
    item = Item().createItem(name, user, folder)
    Item().update({"_id": item["_id"]}, {"$set": {"size": size}}, multi=False)


def _unit(parent, sub, ses, user, images):
    unit = _folder(parent, ses, user) if ses else parent
    for datatype, suffix in images:
        stem = "_".join(filter(None, (sub, ses, suffix)))
        folder = _folder(unit, datatype, user)
        _item(folder, f"{stem}.nii.gz", user)
        _item(folder, f"{stem}.json", user, size=1)
    return unit


def _root(user, name="ds"):
    root = _folder(user, name, user, ptype="user")
    _item(root, "dataset_description.json", user, size=5)
    return root


def _state(folder, tool, **state):
    Folder().update({"_id": folder["_id"]}, {"$set": {f"diadema.{tool}": state}}, multi=False)


def _get(server, folder, user, status=200):
    resp = server.request(path=f"/bids_hive/dataset/{folder['_id']}/matrix", user=user)
    assert resp.output_status.startswith(str(status).encode()), resp.json
    return resp.json


def _queued_job(folder, user, message):
    job = Job().createJob(title="t", type="diadema_mriqc", user=user, handler="diadema_pull",
                          otherFields={"sessionFolderId": str(folder["_id"])})
    Job().update({"_id": job["_id"]}, {"$set": {
        "status": 1, "progress": {"message": message, "current": 0, "total": 0}}}, multi=False)
    return str(job["_id"])


def test_matrix_units_counts_and_status(server, owner):
    root = _root(owner)
    s10 = _folder(root, "sub-10", owner)  # senza sessioni
    _unit(s10, "sub-10", None, owner, [("anat", "T1w")])
    s2 = _folder(root, "sub-2", owner)
    ses1 = _unit(s2, "sub-2", "ses-1", owner, [("anat", "T1w"), ("anat", "FLAIR")])
    ses2 = _unit(s2, "sub-2", "ses-2", owner, [("func", "task-a_bold"), ("func", "task-b_bold")])
    s3 = _folder(root, "sub-3", owner)  # misto
    _unit(s3, "sub-3", "ses-1", owner, [("anat", "T1w")])
    _unit(s3, "sub-3", None, owner, [("dwi", "dwi")])
    # derivati, code e sourcedata non entrano in conteggi e dimensioni
    _item(_folder(_folder(root, "derivatives", owner), "x", owner), "big.nii.gz", owner, size=10**9)

    waiting = "Waiting for a worker with at least 30 GiB of memory"
    job_id = _queued_job(ses1, owner, waiting)
    Job().update({"_id": ObjectId(job_id)}, {"$set": {"diademaToolVersion": "MRIQC v26.1.1"}}, multi=False)
    _state(ses1, "mriqc", status="queued", job_id=job_id)
    _state(ses1, "freesurfer", status="error", error={"message": "x" * 500, "timestamp": "2026-01-01T00:00:00"})
    _state(ses1, "lstai", status="completed", error={"message": "vecchio"}, results={"lstai_version": "1.2"})
    _state(ses2, "mriqc", status="queued", job_id=_queued_job(ses2, owner, "patient John Doe"))
    _state(ses2, "freesurfer", status="uploading")
    _state(ses2, "lstai", status="cancelled")

    out = _get(server, root, owner)
    assert out["dataset"] == {"id": str(root["_id"]), "name": "ds", "subjects": 3, "sessions": 3,
                              "datatypes": {"anat": 4, "dwi": 1, "func": 2}, "sizeBytes": 7 * 11 + 5}
    assert [t["id"] for t in out["tools"]] == ["mriqc", "freesurfer", "lstai"]
    assert all(t["title"] for t in out["tools"])
    units = out["units"]
    assert [(u["subject"], u["session"]) for u in units] == [
        ("sub-2", "ses-1"), ("sub-2", "ses-2"), ("sub-3", "ses-1"), ("sub-10", None)]
    assert units[0]["id"] == str(ses1["_id"]) and units[3]["id"] == str(s10["_id"])
    assert units[0]["datatypes"] == {"anat": {"T1w": 1, "FLAIR": 1}} and units[0]["sizeBytes"] == 22
    assert units[1]["datatypes"] == {"func": {"bold": 2}}
    first = units[0]["status"]
    assert first["mriqc"]["message"] == waiting and first["mriqc"]["updated"]
    assert first["freesurfer"] == {"status": "error", "message": "x" * 200, "updated": "2026-01-01T00:00:00",
                                  "version": None}
    assert first["lstai"]["message"] is None  # errore di un run precedente
    assert first["lstai"]["version"] == "1.2" and first["mriqc"]["version"] == "MRIQC v26.1.1"
    assert units[1]["status"]["mriqc"]["message"] is None  # testo non del server
    assert units[2]["status"] == {}
    assert out["mixedSubjects"] == [{"subject": "sub-3", "folders": ["dwi"]}]
    assert out["totals"] == {
        "mriqc": {"completed": 0, "failed": 0, "running": 0, "queued": 2, "none": 2},
        "freesurfer": {"completed": 0, "failed": 1, "running": 1, "queued": 0, "none": 2},
        "lstai": {"completed": 1, "failed": 0, "running": 0, "queued": 0, "none": 3},
    }


def test_matrix_lists_approved_session_manifests(server, owner):
    Setting().collection.insert_one({"key": PluginSettings.TOOL_MANIFESTS, "value": {
        "mytool": {"title": "My tool", "inputs": {"mode": "all_matching"}},
        "bids-validator": {"title": "Validation", "inputs": {"mode": "dataset"}},
    }})
    root = _root(owner)
    unit = _unit(_folder(root, "sub-01", owner), "sub-01", None, owner, [("anat", "T1w")])
    _state(unit, "mytool", status="completed")
    out = _get(server, root, owner)
    assert out["tools"][-1] == {"id": "mytool", "title": "My tool"} and len(out["tools"]) == 4
    assert out["units"][0]["status"]["mytool"]["status"] == "completed"
    assert out["totals"]["mytool"]["completed"] == 1


def test_matrix_permissions(server, owner, outsider):
    root = _root(owner)
    sub = _folder(root, "sub-01", owner)
    _unit(sub, "sub-01", "ses-1", owner, [("anat", "T1w")])
    hidden = _unit(sub, "sub-01", "ses-2", owner, [("dwi", "dwi")])
    _get(server, root, None, status=401)
    _get(server, root, outsider, status=403)
    for folder in (root, sub, *Folder().find({"parentId": {"$in": [sub["_id"]]}})):
        if folder["_id"] != hidden["_id"]:
            Folder().setUserAccess(folder, outsider, AccessType.READ, save=True)
    for folder in Folder().find({"parentId": {"$ne": sub["_id"]}, "name": "anat"}):
        Folder().setUserAccess(folder, outsider, AccessType.READ, save=True)
    out = _get(server, root, outsider)
    assert [u["session"] for u in out["units"]] == ["ses-1"]
    assert out["dataset"]["sessions"] == 1 and out["dataset"]["datatypes"] == {"anat": 1}
    assert out["dataset"]["sizeBytes"] == 16


def test_matrix_rejects_non_datasets(server, owner):
    plain = _folder(owner, "plain", owner, ptype="user")
    _get(server, plain, owner, status=400)
    derivative = _folder(_folder(_root(owner), "derivatives", owner), "pipe", owner)
    _item(derivative, "dataset_description.json", owner)
    _get(server, derivative, owner, status=400)


def test_matrix_500_units(server, owner):
    root = _root(owner)
    for i in range(500):
        sub = f"sub-{i:03d}"
        unit = _unit(_folder(root, sub, owner), sub, "ses-1", owner, [("anat", "T1w"), ("func", "task-a_bold")])
        _state(unit, "mriqc", status="completed")
    start = time.perf_counter()
    out = _get(server, root, owner)  # utente non admin: con le clausole ACL
    elapsed = time.perf_counter() - start
    print(f"\nmatrix, 500 units: {elapsed:.3f} s")
    assert len(out["units"]) == 500 and out["totals"]["mriqc"]["completed"] == 500
    assert elapsed < 3  # obiettivo 1 s; margine per macchine cariche


def test_matrix_counts_contrast_images_by_suffix(server, owner):
    root = _root(owner)
    ses = _unit(_folder(root, "sub-01", owner), "sub-01", "ses-01", owner, [("anat", "T1w")])
    _item(_folder(ses, "anat", owner), "sub-01_ses-01_ce-gad_T1w.nii.gz", owner)
    _unit(_folder(root, "sub-02", owner), "sub-02", "ses-01", owner, [("anat", "FLAIR")])
    units = _get(server, root, owner)["units"]
    assert units[0]["datatypes"] == {"anat": {"T1w": 2}} and units[0]["ce"] == {"T1w": 1}
    assert units[1]["ce"] == {}
