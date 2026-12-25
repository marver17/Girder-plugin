"""
LST-AI sul manifest (F1.d): schema `results.files`, parametri a flag, ruoli T1w + FLAIR, 400 senza FLAIR.

Il manifest e' quello vero del worker (`hive-worker/hive_worker/manifests/lstai.yaml`). Solo dati sintetici.
"""

import copy
import io
import json
from pathlib import Path

import pytest
import yaml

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
from girder_jobs.constants import JobStatus
from girder_jobs.models.job import Job

from girder_bids_hive.manifest import public_view, validate_manifest
from girder_bids_hive.settings import PluginSettings

from .test_pull_jobs import _claim, _key_token, _make_worker, _worker_api_url  # noqa: F401
from .test_pull_results import _content, _dataset_root, _results, _walk
from .test_pull_switch import (  # noqa: F401
    _add_item,
    _assetstore,
    _make_session,
    _only_job,
    _run,
    mri_session,
    owner,
)

YAML = Path(__file__).resolve().parents[2] / "hive-worker/hive_worker/manifests/lstai.yaml"


def _manifest():
    return yaml.safe_load(YAML.read_text())


@pytest.fixture
def approved(server):
    Setting().set(PluginSettings.TOOL_MANIFESTS, {"lstai": _manifest()})


def _add(session, owner, name):
    anat = Folder().findOne({"parentId": session["_id"], "name": "anat"})
    return _add_item(anat, owner, name)


def _lst(server, owner, folder, **params):
    return _run(server, owner, folder, tool="lstai", **params)


def test_real_manifest_is_valid_and_revalidates():
    once = validate_manifest(_manifest(), "lstai")
    assert validate_manifest(copy.deepcopy(once), "lstai") == once
    assert public_view(once)["cli"] == "lst" and "results" not in public_view(once)
    assert once["inputs"]["roles"]["flair"]["min"] == 1
    assert "not a diagnosis" in once["description"] and "not a diagnosis" in once["display"][0]["title"]


@pytest.mark.parametrize("key,value", [
    ("path", "../x.nii.gz"), ("path", "/etc/passwd"), ("path", "*.nii.gz"), ("name", "a/b.nii.gz"),
    ("name", "x.html"), ("labels", ["a b"]), ("extra", 1),
])
def test_files_outputs_are_a_closed_schema(key, value):
    m = _manifest()
    m["results"]["files"]["outputs"][0][key] = value
    with pytest.raises(ValidationException):
        validate_manifest(m, "lstai")


def test_tree_and_files_are_exclusive():
    m = _manifest()
    m["results"]["tree"] = {"max_mb": 1}
    with pytest.raises(ValidationException):
        validate_manifest(m, "lstai")


def test_threshold_name_is_reserved_for_other_tools():
    m = _manifest()
    m["tool"] = "other"
    with pytest.raises(ValidationException):
        validate_manifest(m, "other")


def test_launch_without_flair_is_400(server, owner, approved):
    ses, _ = _make_session(owner, mods=("T1w", "T2w"))
    resp = _lst(server, owner, ses)
    assert resp.status == "400 Bad Request" and "FLAIR" in resp.json["message"]


def test_launch_resolves_roles_and_params(server, owner, mri_session, approved):
    _add(mri_session[0], owner, "sub-001_ses-01_ce-gad_T1w.nii.gz")
    resp = _lst(server, owner, mri_session[0], threshold="0.4", device="0", fast_mode=True)
    assert resp.status == "200 OK", resp.json
    kwargs = _only_job()["kwargs"]
    assert [i["role"] for i in kwargs["inputs"]] == ["t1w", "flair"]
    assert [i["source"] for i in kwargs["inputs"]] == [
        f"sub-001/ses-01/anat/sub-001_ses-01_{m}.nii.gz" for m in ("T1w", "FLAIR")]
    assert kwargs["params"]["threshold"] == 0.4 and kwargs["params"]["device"] == "0"
    assert kwargs["params"]["fast_mode"] is True


@pytest.mark.parametrize("params", [{"threshold": "0.95"}, {"device": "cuda; rm"}])
def test_invalid_params_are_400(server, owner, mri_session, approved, params):
    assert _lst(server, owner, mri_session[0], **params).status == "400 Bad Request"


def test_files_results_are_not_a_tree(server, owner, mri_session, approved):
    assert _lst(server, owner, mri_session[0]).status == "200 OK"
    assert _only_job()["kwargs"]["tree"] is False


def test_upload_and_results_in_bids_layout(server, owner, mri_session, approved):
    assert _lst(server, owner, mri_session[0]).status == "200 OK"
    body = _claim(server, _key_token(_make_worker("lstworker")), caps=("lstai",)).json
    job_id, token, kwargs = body["job"]["_id"], body["jobToken"], body["job"]["kwargs"]
    name = "sub-001_ses-01_space-FLAIR_label-lesion_mask.nii.gz"
    resp = server.request(path=f"/bids_hive/job/{job_id}/derivative", method="POST", token=token,
                          params={"name": name, "datatype": "anat"}, body=b"x",
                          type="application/octet-stream", exception=True)
    assert resp.status == "200 OK", resp.json
    items = {i["item_id"]: {"lesion_count": 0} for i in kwargs["inputs"]}
    assert _results(server, job_id, token, {"results": {"lesion_count": 0}, "items": items}).status == "200 OK"
    root = ["derivatives", f"lstai-{kwargs['variant']}"]
    anat = _walk(_dataset_root(), root + ["sub-001", "ses-01", "anat"])
    assert _content(Item().findOne({"folderId": anat["_id"], "name": name})) == b"x"
    ignore = Item().findOne({"folderId": _walk(_dataset_root(), root)["_id"], "name": ".bidsignore"})
    assert b"sub-*/" not in _content(ignore)


def _job_run(server, owner, ses, names):
    """Un run completo: lancio, consegna, upload dei derivati in anat/ e risultati."""
    assert _lst(server, owner, ses, variant="v", replace=True).status == "200 OK"
    body = _claim(server, _key_token(_make_worker(f"worker{len(list(Job().find({})))}")), caps=("lstai",)).json
    job_id, token, kwargs = body["job"]["_id"], body["jobToken"], body["job"]["kwargs"]
    for name in names:
        resp = server.request(path=f"/bids_hive/job/{job_id}/derivative", method="POST", token=token,
                              params={"name": name, "datatype": "anat"}, body=b"x",
                              type="application/octet-stream", exception=True)
        assert resp.status == "200 OK", resp.json
    items = {i["item_id"]: {} for i in kwargs["inputs"]}
    assert _results(server, job_id, token, {"results": {}, "items": items}).status == "200 OK"
    Job().updateJob(Job().load(job_id, force=True), status=JobStatus.SUCCESS)


def test_rerun_removes_only_what_a_previous_run_wrote(server, owner, mri_session, approved):
    prefix = "sub-001_ses-01_space-FLAIR_"
    mask, annot = f"{prefix}label-lesion_mask.nii.gz", f"{prefix}desc-annotated_dseg.nii.gz"
    _job_run(server, owner, mri_session[0], [mask, annot])
    anat = _walk(_dataset_root(), ["derivatives", "lstai-v", "sub-001", "ses-01", "anat"])
    Item().createItem(f"{prefix}desc-manual_mask.nii.gz", owner, anat)  # fatto a mano
    _job_run(server, owner, mri_session[0], [mask])
    assert {i["name"] for i in Folder().childItems(anat)} == {mask, f"{prefix}desc-manual_mask.nii.gz"}


def test_existing_bidsignore_gets_the_stats_line(server, owner, mri_session, approved):
    pipeline = _dataset_root()
    for name in ("derivatives", "lstai-v"):
        pipeline = Folder().createFolder(pipeline, name, creator=owner, reuseExisting=True)
    text = b"mine/\n"
    Upload().uploadFromFile(io.BytesIO(text), len(text), ".bidsignore", "item",
                            Item().createItem(".bidsignore", owner, pipeline), owner)
    _job_run(server, owner, mri_session[0], [])
    lines = _content(Item().findOne({"folderId": pipeline["_id"], "name": ".bidsignore"})).splitlines()
    assert lines[0] == b"mine/" and b"*_stats.tsv" in lines


def _description():
    pipeline = _walk(_dataset_root(), ["derivatives", "lstai-v"])
    return json.loads(_content(Item().findOne({"folderId": pipeline["_id"], "name": "dataset_description.json"})))


def test_description_links_the_source_dataset(server, owner, mri_session, approved):
    _job_run(server, owner, mri_session[0], [])
    assert _description()["DatasetLinks"] == {"raw": "../.."}
    assert _description()["SourceDatasets"] == [{"URL": "../.."}]


@pytest.mark.parametrize("links,expected", [
    (None, {"raw": "../.."}),
    ({"atlas": "file:///x"}, {"atlas": "file:///x", "raw": "../.."}),
    ({"raw": "file:///mine"}, {"raw": "file:///mine"}),
])
def test_existing_description_gets_the_link_without_losing_fields(
        server, owner, mri_session, approved, links, expected):
    _job_run(server, owner, mri_session[0], [])
    pipeline = _walk(_dataset_root(), ["derivatives", "lstai-v"])
    Item().remove(Item().findOne({"folderId": pipeline["_id"], "name": "dataset_description.json"}))
    old = {"Name": "mine", "License": "CC0", **({"DatasetLinks": links} if links else {})}
    text = json.dumps(old).encode()
    Upload().uploadFromFile(io.BytesIO(text), len(text), "dataset_description.json", "item",
                            Item().createItem("dataset_description.json", owner, pipeline), owner)
    _job_run(server, owner, mri_session[0], [])
    new = _description()
    assert (new["Name"], new["License"], new["DatasetLinks"]) == ("mine", "CC0", expected)


def test_only_the_source_dataset_is_an_explicit_root(server, owner, mri_session, approved):
    above = Folder().createFolder(owner, "above", parentType="user", creator=owner)
    Folder().move(_dataset_root(), above, "folder")
    Item().createItem("dataset_description.json", owner, above)  # dataset BIDS che ne annida un altro
    assert _lst(server, owner, mri_session[0], derivativesRootId=str(above["_id"])).status.startswith("400")
    assert Job().find({}).count() == 0


def test_threshold_default_comes_from_the_manifest(server, owner, mri_session):
    m = _manifest()
    m["params"]["threshold"]["default"] = 0.3
    Setting().set(PluginSettings.TOOL_MANIFESTS, {"lstai": m})
    assert _lst(server, owner, mri_session[0]).status == "200 OK"
    assert _only_job()["kwargs"]["params"]["threshold"] == 0.3


def test_threshold_is_ignored_by_tools_that_do_not_declare_it(server, owner, mri_session):
    assert _run(server, owner, mri_session[0], threshold="7").status == "200 OK"
    assert "params" not in _only_job()["kwargs"]


def test_cancel_by_job_id(server, owner, mri_session, approved):
    ses = mri_session[0]
    job_id = _lst(server, owner, ses).json["job_id"]
    path = f"/bids_hive/session/{ses['_id']}/cancel/lstai"
    stale = server.request(path=path, method="POST", user=owner, params={"jobId": "0" * 24})
    assert stale.status == "409 Conflict"
    resp = server.request(path=path, method="POST", user=owner, params={"jobId": job_id})
    assert resp.status == "200 OK" and resp.json["job_id"] == job_id
