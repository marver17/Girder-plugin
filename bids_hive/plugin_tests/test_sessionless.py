"""
Dataset BIDS senza sessioni: unita' di acquisizione (ses-* oppure sub-* con i dati diretti), kwargs del job,
derivati senza `_ses-`. Il lancio su un sub- resta rifiutato. Solo dati sintetici.
"""

import pytest

pytestmark = [
    pytest.mark.plugin("jobs"),
    pytest.mark.plugin("worker"),
    pytest.mark.plugin("bids_hive"),
]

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


def test_sessionless_launch_still_refused(server, owner):
    _make_dataset(owner, subjects=("sub-001",), sessions=(), with_files=True)
    subject = Folder().findOne({"name": "sub-001"})
    resp = server.request(path=f"/bids_hive/session/{subject['_id']}/run/{TOOL}", method="POST", user=owner)
    assert resp.status.startswith("400")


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
