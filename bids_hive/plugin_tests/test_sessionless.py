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
from girder_jobs.constants import JobStatus
from girder_jobs.models.job import Job

from girder_bids_hive.models.batch import DiademaBatch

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
from .test_qc_batch import _approve, _create, _image, _output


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
    assert get(_named("ds"))["unit"] is False and get(_named("ds"))["files"] == []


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


# ── coorte, export, QC da batch ──


def _cohort(server, user, **params):
    resp = server.request(path="/bids_hive/cohort", user=user, params=params)
    assert resp.status == "200 OK", resp.json
    return resp.json


def test_cohort_rows_and_export_without_sessions(server, owner):
    root = _fcd(owner)
    sub = _named("sub-00001")
    Folder().update({"_id": sub["_id"]}, {"$set": {f"diadema.{TOOL}.status": "completed"}})

    out = _cohort(server, owner)
    assert (out["total"], out["sessions"]) == (4, 2)
    row = next(r for r in out["rows"] if r["sub"] == "sub-00001" and r["suffix"] == "T1w")
    assert (row["ses"], row["sessionFolderId"], row[f"status_{TOOL}"]) == (None, str(sub["_id"]), "completed")
    assert row["path"] == "sub-00001/anat/sub-00001_acq-sag111_T1w.nii.gz"

    # stesse righe partendo dal soggetto o dalla cartella anat, e col filtro sullo stato
    for folder in (sub, _mk(sub, "anat", creator=owner)):
        rows = _cohort(server, owner, rootId=str(folder["_id"]))["rows"]
        assert [(r["sessionFolderId"], r[f"status_{TOOL}"]) for r in rows] == [(str(sub["_id"]), "completed")] * 2
    assert _cohort(server, owner, status=f"{TOOL}:completed", rootId=str(root["_id"]))["total"] == 2

    resp = server.request(path="/bids_hive/cohort/export", user=owner, isJson=False)
    text = "".join(c.decode() for c in resp.body)
    assert str(sub["_id"]) in text and "None" not in text and "ses-" not in text


def test_cohort_mixed_dataset_and_mixed_subject(server, owner):
    root = _fcd(owner, subjects=("sub-00001",))
    mixed = _mk(root, "sub-00002", creator=owner)
    Item().createItem("sub-00002_T1w.nii.gz", owner, _mk(mixed, "anat", creator=owner))
    ses = _mk(mixed, "ses-01", creator=owner)
    Item().createItem("sub-00002_ses-01_T1w.nii.gz", owner, _mk(ses, "anat", creator=owner))
    Folder().update({"_id": mixed["_id"]}, {"$set": {f"diadema.{TOOL}.status": "completed"}})

    rows = {r["path"]: r for r in _cohort(server, owner)["rows"]}
    direct = rows["sub-00002/anat/sub-00002_T1w.nii.gz"]
    assert (direct["ses"], direct["sessionFolderId"], direct[f"status_{TOOL}"]) == (None, None, "none")
    assert rows["sub-00002/ses-01/anat/sub-00002_ses-01_T1w.nii.gz"]["sessionFolderId"] == str(ses["_id"])
    assert rows["sub-00001/anat/sub-00001_acq-sag111_T1w.nii.gz"]["sessionFolderId"] == str(_named("sub-00001")["_id"])


def test_qc_batch_on_subjects(server, admin, fsAssetstore):
    _approve("lstai")
    root = _mk(admin, "DS", ptype="user", creator=admin)
    Item().createItem("dataset_description.json", admin, root)
    targets = []
    for sub in ("01", "02"):
        subject = _mk(root, f"sub-{sub}", creator=admin)
        item = _image(_mk(subject, "anat", creator=admin), admin, f"sub-{sub}_FLAIR.nii.gz")
        job = Job().createJob(title="t", type="t", user=admin, handler="diadema_pull", kwargs={
            "participant_label": sub, "variant": "v1",
            "inputs": [{"item_id": str(item["_id"]), "role": "flair"}]})
        Job().update({"_id": job["_id"]}, {"$set": {"status": JobStatus.SUCCESS}}, multi=False)
        targets.append((subject, str(job["_id"])))
    targets.append((_mk(root, "sub-03", creator=admin), None))
    mask = _output(root, admin, "lstai-v1", ("sub-01", "anat"), "sub-01_space-FLAIR_label-lesion_mask.nii.gz")
    batch = str(DiademaBatch().createBatch(admin, "lstai", root, {}, [
        {"folderId": str(f["_id"]), "subjectLabel": f["name"], "sessionLabel": None, "jobId": j,
         "dispatch": "queued" if j else "skipped"} for f, j in targets])["_id"])

    out = _create(server, admin, batch, dryRun=True)
    (case,) = out["cases"]
    assert (case["sub"], case["ses"], case["sessionFolderId"]) == ("sub-01", None, str(targets[0][0]["_id"]))
    assert case["layers"][1]["itemId"] == str(mask["_id"])
    assert [(m["sub"], m["ses"], m["reason"]) for m in out["missing"]] == [
        ("sub-02", None, "missing"), ("sub-03", None, "not_run")]
    created = _create(server, admin, batch)
    cases = server.request(path=f"/bids_hive/qc/{created['id']}/cases", user=admin).json
    assert [(c["sub"], c["ses"]) for c in cases] == [("sub-01", None)]


# ── avvisi sui soggetti misti ──


def _targets(server, user, folder):
    resp = server.request(path="/bids_hive/batch/targets", user=user,
                          params={"folderId": str(folder["_id"]), "toolId": TOOL})
    assert resp.status == "200 OK", resp.json
    return resp.json


def test_batch_targets_warns_on_mixed_subject(server, owner):
    root = _make_dataset(owner, subjects=("sub-001",))
    sub = Folder().findOne({"name": "sub-001"})
    assert _targets(server, owner, sub)["warnings"] == []  # solo sessioni
    _mk(sub, "func", creator=owner)
    _mk(sub, "anat", creator=owner)
    _mk(sub, "figures", creator=owner)
    expected = ["sub-001: anat/, func/ are outside the ses-* folders and are not processed. "
                "Move them into a ses-* folder"]
    for folder in (sub, root):
        out = _targets(server, owner, folder)
        assert out["warnings"] == expected
        assert [t["session_label"] for t in out["targets"]] == ["ses-01"]  # le sessioni partono


def test_batch_targets_no_warning_without_sessions(server, owner):
    assert _targets(server, owner, _fcd(owner))["warnings"] == []


def test_batch_targets_warning_hides_unreadable_folders(server, owner):
    from girder.constants import AccessType
    from girder.models.user import User

    root = _make_dataset(owner, subjects=("sub-001",))
    sub = Folder().findOne({"name": "sub-001"})
    anat = _mk(sub, "anat", creator=owner)
    reader = User().createUser("reader", "password", "R", "R", "reader@example.com")
    for folder in (root, sub, anat):
        Folder().setUserAccess(Folder().load(folder["_id"], force=True), reader, AccessType.READ, save=True)
    assert _targets(server, reader, root)["warnings"] == [
        "sub-001: anat/ is outside the ses-* folders and is not processed. Move it into a ses-* folder"]
    for hidden in (anat, sub):
        Folder().setUserAccess(Folder().load(hidden["_id"], force=True), reader, None, save=True)
        assert _targets(server, reader, root)["warnings"] == []
        Folder().setUserAccess(Folder().load(hidden["_id"], force=True), reader, AccessType.READ, save=True)


def test_batch_targets_no_warning_inside_derivatives(server, owner):
    """In derivatives/<pipeline>/sub-X anat/ accanto alle ses-* e' normale (es. fmriprep): nessun avviso."""
    root = _make_dataset(owner, subjects=("sub-001",))
    pipe = _mk(_mk(root, "derivatives", creator=owner), "fmriprep", creator=owner)
    sub = _mk(pipe, "sub-001", creator=owner)
    _mk(sub, "ses-01", creator=owner)
    _mk(sub, "anat", creator=owner)
    assert _targets(server, owner, sub)["warnings"] == []
