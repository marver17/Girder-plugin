"""
Dataset BIDS senza sessioni: unita' di acquisizione (ses-* oppure sub-* con i dati diretti), kwargs del job,
derivati senza `_ses-`. Il lancio su un sub- resta rifiutato. Solo dati sintetici.
"""

import json

import pytest

pytestmark = [
    pytest.mark.plugin("jobs"),
    pytest.mark.plugin("worker"),
    pytest.mark.plugin("bids_hive"),
]

from girder.models.file import File
from girder.models.folder import Folder
from girder.models.item import Item
from girder_jobs.models.job import Job

from .test_batch import _make_dataset
from .test_pull_dispatch import TOOL, _bind
from .test_pull_jobs import (  # noqa: F401
    _claim,
    _key_token,
    _worker_api_url,
    admin_user,
    owner,
    worker,
)
from .test_pull_results import (  # noqa: F401
    _assetstore,
    _dataset_root,
    _derivative,
    _results,
    _text_of,
    _walk,
)


def _mk(parent, *names, ptype="folder", creator):
    for name in names:
        parent = Folder().createFolder(parent, name, parentType=ptype, creator=creator, reuseExisting=True)
        ptype = "folder"
    return parent


@pytest.mark.parametrize("name,children,expected", [
    ("ses-01", [], True),
    ("sub-001", ["anat"], True),
    ("sub-001", ["dwi", "figures"], True),
    ("sub-001", ["ses-01"], False),
    ("sub-001", ["ses-01", "anat"], False),  # soggetto misto
    ("sub-001", ["figures"], False),
    ("sub-001", [], False),
    ("sub_001", ["anat"], False),
    ("ses_01", [], False),
    ("anat", [], False),
])
def test_is_unit(server, owner, name, children, expected):
    from girder_bids_hive.bids import is_unit

    folder = _mk(owner, name, ptype="user", creator=owner)
    for child in children:
        _mk(folder, child, creator=owner)
    assert is_unit(folder) is expected


def test_session_label_and_prefix(server):
    from girder_bids_hive.bids import bids_prefix, session_label

    assert session_label({"name": "ses-01"}) == "01"
    assert session_label({"name": "sub-001"}) is None
    assert bids_prefix("001", "01") == "sub-001_ses-01_"
    assert bids_prefix("001", None) == "sub-001_"


def test_ancestor_unit(server, owner):
    from girder_bids_hive.bids import ancestor_unit

    anat = _mk(owner, "sub-001", "anat", ptype="user", creator=owner)
    assert ancestor_unit(anat["_id"])["name"] == "sub-001"
    ses_anat = _mk(owner, "sub-002", "ses-01", "anat", ptype="user", creator=owner)
    assert ancestor_unit(ses_anat["_id"])["name"] == "ses-01"
    direct = _mk(owner, "sub-002", "anat", ptype="user", creator=owner)  # soggetto misto
    assert ancestor_unit(direct["_id"]) is None
    assert ancestor_unit(_mk(owner, "other", ptype="user", creator=owner)["_id"]) is None


def test_subject_query_skips_session_folders(server, owner):
    from girder_bids_hive.rest import _list_session_nifti_items

    _make_dataset(owner, subjects=("sub-001",), sessions=())
    _make_dataset(owner, subjects=("sub-001",))  # diventa longitudinale
    subject = Folder().findOne({"name": "sub-001"})
    assert [i["name"] for i in _list_session_nifti_items(subject)] == ["sub-001_T1w.nii.gz"]


def test_task_kwargs_without_session(server, owner):
    from girder_bids_hive.rest import _build_session_task_kwargs

    _make_dataset(owner, subjects=("sub-001",), sessions=(), with_files=True)
    subject = Folder().findOne({"name": "sub-001"})
    kwargs = _build_session_task_kwargs(subject, TOOL, {}, user=owner)
    assert "session_label" not in kwargs  # mai null: il worker scriverebbe ses-None
    assert kwargs["participant_label"] == "001"
    assert kwargs["inputs"][0]["stem"] == "sub-001_T1w"
    assert [s["ext"] for s in kwargs["inputs"][0]["sidecars"]] == [".json"]


def _running_subject(server, owner, worker, **extra):
    if not Folder().findOne({"name": "sub-001"}):  # secondo job sullo stesso dataset
        _make_dataset(owner, subjects=("sub-001",), sessions=())
    subject = Folder().findOne({"name": "sub-001"})
    item = Item().findOne({"name": "sub-001_T1w.nii.gz"})
    job = Job().createJob(
        title="DIADEMA MRI QC - sub-001", type="diadema_mriqc", user=owner, handler="diadema_pull",
        public=False,
        kwargs={"tool_id": TOOL, "participant_label": "001",
                "inputs": [{"item_id": str(item["_id"]), "file_id": None, "modality": "T1w",
                            "datatype": "anat"}], **extra},
        otherFields={"diademaCaps": [TOOL], "sessionFolderId": str(subject["_id"]), "tool": TOOL},
    )
    _bind(subject, job)
    Job().scheduleJob(Job().load(job["_id"], force=True))
    body = _claim(server, _key_token(worker)).json
    assert body["job"]["_id"] == str(job["_id"])
    return job, body


def test_derivative_without_session(server, owner, worker):
    job, body = _running_subject(server, owner, worker)
    token = body["jobToken"]
    assert _derivative(server, job["_id"], token, name="sub-001_T1w.json").status == "200 OK"
    for name in ("sub-001_ses-01_T1w.json", "sub-002_T1w.json"):
        assert _derivative(server, job["_id"], token, name=name).status.startswith("400")
    anat = _walk(_dataset_root(), ["derivatives", "mriqc", "sub-001", "anat"])
    assert Item().findOne({"folderId": anat["_id"], "name": "sub-001_T1w.json"})

    assert _results(server, job["_id"], token, {"results": {"mriqc_version": "24.0.2"}, "items": {}}
                    ).status == "200 OK"
    logs = _walk(_dataset_root(), ["derivatives", "mriqc", "logs"])
    assert Item().findOne({"folderId": logs["_id"], "name": f"sub-001_mriqc-{job['_id']}_provenance.json"})


def test_tree_without_session(server, owner, worker):
    job, body = _running_subject(server, owner, worker, tree=True)
    resp = server.request(
        path=f"/bids_hive/job/{job['_id']}/derivative", method="POST", token=body["jobToken"],
        params={"name": "aseg.stats", "datatype": "tree", "path": "stats"}, body=b"x",
        type="application/octet-stream", exception=True)
    assert resp.status == "200 OK", resp.json
    assert _walk(_dataset_root(), ["derivatives", "mriqc", "sub-001", "stats"]) is not None


def test_upload_and_prune_with_result_files_without_session(server, owner, worker):
    """results.files (tree False): il secondo run toglie dal soggetto i file che non ha ricaricato."""
    def run(*names):
        job, body = _running_subject(server, owner, worker, tree=False)
        for name in names:
            assert _derivative(server, job["_id"], body["jobToken"], name=name).status == "200 OK"
        assert _results(server, job["_id"], body["jobToken"], {"results": {}, "items": {}}).status == "200 OK"

    run("sub-001_a.json", "sub-001_b.json")
    anat = _walk(_dataset_root(), ["derivatives", "mriqc", "sub-001", "anat"])
    assert sorted(i["name"] for i in Folder().childItems(anat)) == ["sub-001_a.json", "sub-001_b.json"]
    run("sub-001_a.json")
    assert [i["name"] for i in Folder().childItems(anat)] == ["sub-001_a.json"]


def test_stem_with_foreign_session_is_discarded(server):
    from girder_bids_hive.rest import _bids_stem

    assert _bids_stem("sub-001_ses-01_T1w.nii.gz", "001", None, "T1w") is None
    assert _bids_stem("sub-001_run-1_T1w.nii.gz", "001", None, "T1w") == "sub-001_run-1_T1w"


@pytest.mark.parametrize("path", [
    ("derivatives", "lstai", "sub-001"),
    ("sourcedata", "sub-001"),
    ("code", "x", "sub-001"),
    ("derivatives", "a", "sub-001", "ses-01"),
])
def test_no_unit_inside_skipped_folders(server, owner, path):
    from girder_bids_hive.bids import is_unit

    folder = _mk(owner, *path, ptype="user", creator=owner)
    _mk(folder, "anat", creator=owner)
    assert is_unit(folder) is False


@pytest.mark.parametrize("unit", ["sub-001", "ses-01"])
def test_query_skips_skipped_folders(server, owner, unit):
    from girder_bids_hive.rest import _list_session_nifti_items

    folder = _mk(owner, unit, ptype="user", creator=owner)
    for where in ("anat", "sourcedata", "derivatives", "code"):
        Item().createItem(f"{where}.nii.gz", owner, _mk(folder, where, creator=owner))
    assert [i["name"] for i in _list_session_nifti_items(folder)] == ["anat.nii.gz"]


def test_subject_unit_refuses_another_participant_label(server, owner):
    from girder.exceptions import RestException
    from girder_bids_hive.rest import _build_session_task_kwargs

    _make_dataset(owner, subjects=("sub-001",), sessions=(), with_files=True)
    subject = Folder().findOne({"name": "sub-001"})
    with pytest.raises(RestException, match="participantLabel"):
        _build_session_task_kwargs(subject, TOOL, {"participantLabel": "002"}, user=owner)
    kwargs = _build_session_task_kwargs(subject, TOOL, {"participantLabel": "001"}, user=owner)
    assert kwargs["participant_label"] == "001"


# ── lancio, batch, propagazione (dataset come ds004199: sub-XXXXX/anat, T1w e FLAIR con acq diverse) ──

_IMAGES = ("acq-sag111_T1w", "acq-tse3dvfl_FLAIR")


def _fcd(owner, subjects=("sub-00001", "sub-00002"), root_parent=None, root_name="ds"):
    root = _mk(root_parent or owner, root_name, ptype="folder" if root_parent else "user", creator=owner)
    Item().createItem("dataset_description.json", owner, root, reuseExisting=True)
    for sub in subjects:
        anat = _mk(root, sub, "anat", creator=owner)
        for image in _IMAGES:
            item = Item().createItem(f"{sub}_{image}.nii.gz", owner, anat)
            for name in (item["name"], f"{sub}_{image}.json"):
                File().createLinkFile(name, item, "item", "http://example.invalid/x", owner)
    return root


def _named(name):
    return Folder().findOne({"name": name})


def _action(server, user, folder, action, **params):
    return server.request(path=f"/bids_hive/session/{folder['_id']}/{action}/{TOOL}", method="POST",
                          user=user, params=params)


def _state(doc, model=Folder):
    return (model().load(doc["_id"], force=True).get("diadema") or {}).get(TOOL) or {}


def _items(sub):
    return list(Item().find({"name": {"$regex": rf"^{sub}_.*\.nii\.gz$"}}))


def test_dataset_under_user_folder_named_code(server, owner):
    from girder_bids_hive.bids import ancestor_unit, is_unit

    _fcd(owner, subjects=("sub-00001",), root_parent=_mk(owner, "code", "derivatives", ptype="user", creator=owner))
    sub = _named("sub-00001")
    assert is_unit(sub)
    assert ancestor_unit(_mk(sub, "anat", creator=owner)["_id"])["_id"] == sub["_id"]


def test_derivative_dataset_inside_dataset_is_not_a_unit(server, owner):
    from girder_bids_hive.bids import is_unit

    root = _fcd(owner, subjects=("sub-00001",))
    pipeline = _mk(root, "derivatives", "lstai", creator=owner)
    Item().createItem("dataset_description.json", owner, pipeline)
    sub = _mk(pipeline, "sub-00001", creator=owner)
    _mk(sub, "anat", creator=owner)
    assert is_unit(sub) is False


def test_launch_cancel_reset_on_subject(server, owner):
    _fcd(owner)
    sub = _named("sub-00001")
    assert _action(server, owner, sub, "run", participantLabel="00002").status.startswith("400")
    resp = _action(server, owner, sub, "run", participantLabel="00001")
    assert resp.status == "200 OK", resp.json
    (job,) = Job().find({"handler": "diadema_pull"})
    job["kwargs"] = json.loads(job["kwargs"]) if isinstance(job["kwargs"], str) else job["kwargs"]
    assert job["sessionFolderId"] == str(sub["_id"])
    assert "session_label" not in job["kwargs"] and "ses-" not in job["title"]
    assert [i["stem"] for i in job["kwargs"]["inputs"]] == ["sub-00001_acq-sag111_T1w"]  # MRIQC non fa FLAIR
    assert _state(sub)["status"] == "queued"
    def statuses():  # in ordine di nome: T1w (input), FLAIR (no)
        by_name = {i["name"]: _state(i, Item).get("status") for i in _items("sub-00001")}
        return [by_name[f"sub-00001_{image}.nii.gz"] for image in _IMAGES]

    assert statuses() == ["queued", None]  # solo gli input passano a queued
    assert not any(_state(i, Item) for i in _items("sub-00002"))

    assert _action(server, owner, sub, "cancel").status == "200 OK"
    assert _state(sub)["status"] == "cancelled"
    assert statuses() == ["cancelled", None]
    assert _action(server, owner, sub, "reset").status == "200 OK"
    assert not any("status" in _state(i, Item) for i in _items("sub-00001"))


def test_item_status_reaches_subject(server, owner):
    from girder_bids_hive.rest import _propagate_item_status_to_session

    _fcd(owner, subjects=("sub-00001",))
    sub = _named("sub-00001")
    Folder().update({"_id": sub["_id"]}, {"$set": {f"diadema.{TOOL}.status": "running"}})
    first, second = _items("sub-00001")
    for item in (first, second):
        Item().update({"_id": item["_id"]}, {"$set": {f"diadema.{TOOL}.status": "completed"}})
        _propagate_item_status_to_session(item, TOOL, {"status": "completed"})
    assert _state(sub)["status"] == "completed"


def test_item_processing_route_uses_subject_job(server, owner):
    """Lo stato dei job pull lo scrive il server; quello di un job Celery rimasto si propaga al soggetto."""
    _fcd(owner, subjects=("sub-00001",))
    sub = _named("sub-00001")
    first, second = _items("sub-00001")
    job = Job().createJob(title="t", type="diadema", user=owner)
    Folder().update({"_id": sub["_id"]}, {"$set": {f"diadema.{TOOL}.status": "running",
                                                   f"diadema.{TOOL}.job_id": str(job["_id"])}})
    resp = server.request(path=f"/bids_hive/{first['_id']}/processing/{TOOL}", method="PUT", user=owner,
                          type="application/json", body=json.dumps({"status": "error"}))
    assert resp.status == "200 OK", resp.json
    assert _state(sub)["status"] == "error"


@pytest.mark.parametrize("children,message", [
    (("anat", "ses-01"), "Move the data folders into a ses-"),
    ((), "has no data"),
    (("figures",), "has no data"),
    (("ses-01",), "has sessions"),
])
def test_launch_refused_on_other_subjects(server, owner, children, message):
    sub = _mk(owner, "sub-00009", ptype="user", creator=owner)
    for child in children:
        _mk(sub, child, creator=owner)
    resp = _action(server, owner, sub, "run")
    assert resp.status.startswith("400") and message in resp.json["message"], resp.json


def test_files_route_says_if_unit(server, owner):
    _fcd(owner, subjects=("sub-00001",))
    sub = _named("sub-00001")
    _mk(sub, "sourcedata", creator=owner)

    def get(folder):
        return server.request(path=f"/bids_hive/session/{folder['_id']}/files", user=owner).json

    assert get(sub)["unit"] is True
    assert get(_named("ds"))["unit"] is False


def test_batch_from_dataset_root(server, owner):
    root = _fcd(owner)
    resp = server.request(path="/bids_hive/batch/targets", user=owner,
                          params={"folderId": str(root["_id"]), "toolId": TOOL})
    assert resp.status == "200 OK", resp.json
    targets = resp.json["targets"]
    assert [(t["subject_label"], t["session_label"], t["path"], t["nifti_count"]) for t in targets] == [
        ("sub-00001", None, "sub-00001", 2), ("sub-00002", None, "sub-00002", 2)]
    resp = server.request(path=f"/bids_hive/batch/run/{TOOL}", method="POST", user=owner, type="application/json",
                          body=json.dumps({"rootFolderId": str(root["_id"]), "params": {},
                                           "targets": [{"folderId": t["folder_id"]} for t in targets]}))
    assert resp.status == "200 OK", resp.json
    assert Job().collection.count_documents({"handler": "diadema_pull"}) == 2
    assert [(t["subjectLabel"], t["sessionLabel"]) for t in resp.json["targets"]] == [
        ("sub-00001", None), ("sub-00002", None)]
