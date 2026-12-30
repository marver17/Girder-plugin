"""Piu' immagini per lo stesso ruolo: mai scelte in silenzio (`selection` o file), sessione e batch.
Poi i manifest della suite FreeSurfer (`freesurfer-worker/manifests/`). Solo dati sintetici."""

import json
from pathlib import Path

import pytest
import yaml

pytestmark = [
    pytest.mark.plugin("jobs"),
    pytest.mark.plugin("worker"),
    pytest.mark.plugin("bids_hive"),
]

from girder.constants import AccessType
from girder.models.folder import Folder
from girder.models.setting import Setting
from girder.models.user import User
from girder_jobs.models.job import Job

from girder_bids_hive.manifest import public_outputs, validate_manifest
from girder_bids_hive.settings import PluginSettings

from .test_pull_switch import (  # noqa: F401
    _add_item,
    _assetstore,
    _make_session,
    _only_job,
    _run,
    owner,
)

ROOT = Path(__file__).resolve().parents[2]
FREESURFER = ROOT / "hive-worker/hive_worker/manifests/freesurfer.yaml"
SUITE = sorted((ROOT / "freesurfer-worker/manifests").glob("*.yaml"))


@pytest.fixture
def approved(server):
    Setting().set(PluginSettings.TOOL_MANIFESTS, {"freesurfer": yaml.safe_load(FREESURFER.read_text())})


def _session(owner, *names, mods=()):
    ses, _ = _make_session(owner, mods=mods)
    anat = Folder().createFolder(ses, "anat", parentType="folder", creator=owner, reuseExisting=True)
    return ses, {n: str(_add_item(anat, owner, f"sub-001_ses-01_{n}.nii.gz")[1]["_id"]) for n in names}


def _picked(role="t1w"):
    return [i["file_id"] for i in _only_job()["kwargs"]["inputs"] if i["role"] == role]


def _fs(server, owner, ses, **params):
    return _run(server, owner, ses, tool="freesurfer", **params)


TWO = ("acq-mprage_run-1_T1w", "acq-mprage_run-2_T1w")


def test_ambiguous_session_is_400_and_dry_run_lists_names(approved, server, owner):
    ses, files = _session(owner, *TWO)
    dry = _fs(server, owner, ses, dryRun=True)
    assert dry.status == "200 OK" and dry.json["code"] == "ambiguous", dry.json
    assert dry.json["ambiguous"] == [{"role": "t1w", "max": 10,
                                      "files": [f"sub-001_ses-01_{n}.nii.gz" for n in TWO]}]
    resp = _fs(server, owner, ses)
    assert resp.status == "400 Bad Request" and resp.json["extra"]["code"] == "ambiguous"
    assert not any(i in json.dumps([dry.json, resp.json]) for i in files.values())
    assert Job().findOne({}) is None
    assert not (Folder().load(ses["_id"], force=True).get("diadema") or {}).get("freesurfer")


@pytest.mark.parametrize("rule,names,expected", [
    ("highest-run", TWO, [TWO[1]]),
    ("all", TWO, list(TWO)),
    ("acq:mprage", ("acq-mprage_T1w", "acq-space_T1w"), ["acq-mprage_T1w"]),
])
def test_selection_rules(approved, server, owner, rule, names, expected):
    ses, files = _session(owner, *names)
    resp = _fs(server, owner, ses, selection=rule)
    assert resp.status == "200 OK", resp.json
    assert _picked() == [files[n] for n in expected]


@pytest.mark.parametrize("rule,names", [
    ("highest-run", ("acq-a_T1w", "acq-b_T1w")),  # nessun run-
    ("acq:flash", TWO),
    ("acq:mprage", TWO),  # ne restano due
    ("all", ("run-1_T2w", "run-2_T2w")),  # la T2 ne prende una
])
def test_rule_that_does_not_decide_stays_ambiguous(approved, server, owner, rule, names):
    mods = ("T1w",) if "T2w" in names[0] else ()
    ses, _ = _session(owner, *names, mods=mods)
    resp = _fs(server, owner, ses, selection=rule)
    assert resp.status == "400 Bad Request" and resp.json["extra"]["code"] == "ambiguous", resp.json


def test_chosen_files_and_single_candidates(approved, server, owner):
    ses, files = _session(owner, *TWO, "ce-gad_T1w")
    assert _fs(server, owner, ses, t1wFileId=files[TWO[0]]).status == "200 OK"
    assert _picked() == [files[TWO[0]]]


def test_dry_run_lists_the_inputs_of_every_role(approved, server, owner):
    ses, _ = _session(owner, "T1w", "T2w")
    assert _fs(server, owner, ses, dryRun=True).json["selected"] == [
        {"role": "t1w", "files": ["sub-001_ses-01_T1w.nii.gz"]},
        {"role": "t2w", "files": ["sub-001_ses-01_T2w.nii.gz"]}, {"role": "flair", "files": []}]


def test_invalid_selection_is_400(approved, server, owner):
    ses, _ = _session(owner, *TWO)
    assert _fs(server, owner, ses, selection="first").status == "400 Bad Request"
    assert _run(server, owner, ses, selection="highest-run").status == "400 Bad Request"  # mriqc: le usa tutte


def test_batch_skips_the_ambiguous_session(approved, server, owner):
    ses, _ = _session(owner, *TWO)
    root = Folder().load(Folder().load(ses["parentId"], force=True)["parentId"], force=True)

    def _batch(**body):
        return server.request(
            path="/bids_hive/batch/run/freesurfer", method="POST", user=owner, type="application/json",
            body=json.dumps({"rootFolderId": str(root["_id"]), "targets": [{"folderId": str(ses["_id"])}],
                             "params": {}, **body}))

    dry = _batch(dryRun=True).json
    assert dry["wouldQueue"] == 0 and dry["targets"][0]["code"] == "ambiguous", dry
    out = _batch().json
    assert out["skipped"] == 1
    status = server.request(path=f"/bids_hive/batch/{out['batch_id']}/status", user=owner).json
    target = status["targets"][0]
    assert target["code"] == "ambiguous" and len(target["ambiguous"][0]["files"]) == 2
    assert "selection" in target["message"]
    ok = _batch(params={"selection": "highest-run"}).json
    assert ok["queued"] == 1, ok


@pytest.mark.parametrize("path", SUITE, ids=lambda p: p.stem)
def test_suite_manifest_is_valid(path):
    once = validate_manifest(yaml.safe_load(path.read_text()), path.stem)
    assert validate_manifest(json.loads(json.dumps(once)), path.stem) == once
    assert once["suite"]["id"] == "freesurfer" and once["inputs"]["mode"] == "roles"


def test_suite_has_the_first_batch():
    assert len(SUITE) == 10
    dockerfile = (ROOT / "freesurfer-worker/Dockerfile.push").read_text()
    assert all(f"COPY freesurfer-worker/manifests/{p.name} " in dockerfile for p in SUITE)


def test_optional_role_can_be_left_empty(approved, server, owner):
    ses, files = _session(owner, *TWO, "T2w")
    t1 = files[TWO[0]]
    assert _fs(server, owner, ses, t1wFileId=t1, t2wFileId="none").status == "200 OK"
    assert _picked("t2w") == [] and _picked() == [t1]


def test_required_role_cannot_be_left_empty(approved, server, owner):
    ses, _ = _session(owner, "T1w")
    resp = _fs(server, owner, ses, t1wFileId="none")
    assert resp.status == "400 Bad Request" and "required" in resp.json["message"]


def test_override_of_any_role_is_checked_against_the_session(server, owner):
    Setting().set(PluginSettings.TOOL_MANIFESTS, {"fs-easyreg": yaml.safe_load(
        (ROOT / "freesurfer-worker/manifests/fs-easyreg.yaml").read_text())})
    ses, _ = _session(owner, "T1w", "T2w")
    resp = _run(server, owner, ses, tool="fs-easyreg", movingFileId="a" * 24)
    assert resp.status == "400 Bad Request" and "does not belong" in resp.json["message"]


def test_catalog_lists_outputs_and_minimum_version(approved, server, owner):
    tool = server.request(path="/bids_hive/tools", user=owner).json["freesurfer"]
    assert tool["outputs"][0]["name"] == "*" and tool["min_version"] == "8.1.0" and "results" not in tool
    out = public_outputs(validate_manifest(yaml.safe_load(SUITE[0].read_text())))
    assert out and all(set(o) <= {"name", "description", "optional"} for o in out)


def _synthstrip():
    Setting().set(PluginSettings.TOOL_MANIFESTS, {"fs-synthstrip": yaml.safe_load(
        (ROOT / "freesurfer-worker/manifests/fs-synthstrip.yaml").read_text())})


def _strip(server, owner, ses, **params):
    return _run(server, owner, ses, tool="fs-synthstrip", **params)


def test_modality_rule_and_the_dry_run_names_the_rule(server, owner):
    _synthstrip()
    ses, files = _session(owner, "run-1_T1w", "run-2_T1w", "FLAIR")
    assert _strip(server, owner, ses).json["extra"]["code"] == "ambiguous"
    dry = _strip(server, owner, ses, selection="modality:T1w,highest-run", dryRun=True).json
    assert dry["selected"] == [{"role": "image", "rule": "modality:T1w,highest-run",
                                "files": ["sub-001_ses-01_run-2_T1w.nii.gz"]}], dry
    assert _strip(server, owner, ses, selection="modality:T1w,highest-run").status == "200 OK"
    assert _picked("image") == [files["run-2_T1w"]]
    assert "_selected" not in _only_job()["kwargs"]


@pytest.mark.parametrize("names", [
    ("run-1_T1w", "run-2_T2w"),
    ("T1w", "run-1_FLAIR"),
    ("acq-a_run-1_T1w", "acq-b_run-2_T1w"),
    ("T1w", "run-2_T1w"),
])
def test_highest_run_only_when_nothing_but_run_differs(server, owner, names):
    _synthstrip()
    ses, _ = _session(owner, *names)
    resp = _strip(server, owner, ses, selection="highest-run")
    assert resp.status == "400 Bad Request" and resp.json["extra"]["code"] == "ambiguous", resp.json


@pytest.mark.parametrize("rule", ["modality:dwi", "modality:", "highest-run,first"])
def test_invalid_rules_are_400(server, owner, rule):
    _synthstrip()
    ses, _ = _session(owner, "T1w")
    resp = _strip(server, owner, ses, selection=rule)
    assert resp.status == "400 Bad Request" and "selection" in resp.json["message"]


def test_completed_session_is_skipped_as_completed_even_if_ambiguous(approved, server, owner):
    ses, _ = _session(owner, *TWO)
    assert _fs(server, owner, ses, selection="highest-run").status == "200 OK"
    Folder().update({"_id": ses["_id"]}, {"$set": {"diadema.freesurfer.status": "completed"}})
    root = Folder().load(Folder().load(ses["parentId"], force=True)["parentId"], force=True)
    done = Folder().createFolder(root, "derivatives", parentType="folder", creator=owner, reuseExisting=True)
    for name in ("freesurfer", "sub-001_ses-01"):
        done = Folder().createFolder(done, name, parentType="folder", creator=owner, reuseExisting=True)
    _add_item(done, owner, "aseg.stats")
    out = server.request(
        path="/bids_hive/batch/run/freesurfer", method="POST", user=owner, type="application/json",
        body=json.dumps({"rootFolderId": str(root["_id"]), "targets": [{"folderId": str(ses["_id"])}],
                         "params": {}, "dryRun": True})).json
    target = out["targets"][0]
    assert "already completed" in target["message"] and "code" not in target, target


def test_unreadable_images_are_not_candidates_nor_named(approved, server, owner):
    ses, files = _session(owner, *TWO)
    hidden = Folder().createFolder(ses, "hidden", parentType="folder", creator=owner)
    _add_item(hidden, owner, "sub-001_ses-01_acq-secret_T1w.nii.gz")
    other = User().createUser("other", "password", "O", "T", "other@example.com")
    root = Folder().load(Folder().load(ses["parentId"], force=True)["parentId"], force=True)
    for folder in (root, Folder().load(ses["parentId"], force=True), ses):
        Folder().setUserAccess(folder, other, AccessType.WRITE, save=True)
    anat = Folder().findOne({"parentId": ses["_id"], "name": "anat"})
    Folder().setUserAccess(anat, other, AccessType.READ, save=True)
    Folder().setAccessList(hidden, {"users": [{"id": owner["_id"], "level": AccessType.ADMIN}], "groups": []},
                           save=True)
    session = _fs(server, other, ses, dryRun=True).json
    batch = server.request(
        path="/bids_hive/batch/run/freesurfer", method="POST", user=other, type="application/json",
        body=json.dumps({"rootFolderId": str(root["_id"]), "targets": [{"folderId": str(ses["_id"])}],
                         "params": {}, "dryRun": True})).json
    assert session["code"] == "ambiguous" and "secret" not in json.dumps([session, batch]), (session, batch)
    assert batch["targets"][0]["ambiguous"][0]["files"] == session["ambiguous"][0]["files"]
    assert len(session["ambiguous"][0]["files"]) == 2


def test_resume_reuses_the_inputs_of_the_previous_job(approved, server, owner):
    ses, files = _session(owner, *TWO, "T2w", "run-2_T2w")
    chosen = {"t1wFileId": files[TWO[1]], "t2wFileId": files["run-2_T2w"]}
    assert _fs(server, owner, ses, keepSubjectsDir=True, **chosen).status == "200 OK"
    first = Job().findOne({})
    resp = _fs(server, owner, ses, directive="-autorecon3", keepSubjectsDir=True, force=True)
    assert resp.status == "200 OK", resp.json
    later = Job().findOne({"_id": {"$ne": first["_id"]}})
    kwargs = json.loads(later["kwargs"]) if isinstance(later["kwargs"], str) else later["kwargs"]
    assert [i["file_id"] for i in kwargs["inputs"]] == [chosen["t1wFileId"], chosen["t2wFileId"]]


def test_mriqc_leaves_out_files_of_unreadable_folders(server, owner):
    ses, files = _session(owner, "T1w")
    hidden = Folder().createFolder(ses, "hidden", parentType="folder", creator=owner)
    secret = str(_add_item(hidden, owner, "sub-001_ses-01_acq-secret_T1w.nii.gz")[1]["_id"])
    other = User().createUser("other", "password", "O", "T", "other@example.com")
    root = Folder().load(Folder().load(ses["parentId"], force=True)["parentId"], force=True)
    anat = Folder().findOne({"parentId": ses["_id"], "name": "anat"})
    for folder in (root, Folder().load(ses["parentId"], force=True), ses, anat):
        Folder().setUserAccess(folder, other, AccessType.WRITE, save=True)
    Folder().setAccessList(hidden, {"users": [{"id": owner["_id"], "level": AccessType.ADMIN}], "groups": []},
                           save=True)
    dry = _run(server, other, ses, dryRun=True)
    assert dry.status == "200 OK", dry.json
    batch = server.request(
        path="/bids_hive/batch/run/mriqc", method="POST", user=other, type="application/json",
        body=json.dumps({"rootFolderId": str(root["_id"]), "targets": [{"folderId": str(ses["_id"])}],
                         "params": {}, "dryRun": True})).json
    assert batch["wouldQueue"] == 1 and "secret" not in json.dumps([dry.json, batch]), (dry.json, batch)
    resp = _run(server, other, ses)
    assert resp.status == "200 OK", resp.json
    kwargs = json.dumps(_only_job()["kwargs"])
    assert files["T1w"] in kwargs and secret not in kwargs and "secret" not in kwargs


def test_detect_modality_uses_only_bids_suffix():
    # #100: la maschera `_FLAIR_roi` non è una FLAIR, altrimenti la sessione risulta ambigua per ogni tool
    from girder_bids_hive.bids import bids_detect_modality

    assert bids_detect_modality("sub-01_T1w.nii.gz") == ("T1w", "anat")
    assert bids_detect_modality("sub-01_acq-mprage_FLAIR.nii.gz") == ("FLAIR", "anat")
    assert bids_detect_modality("sub-01_ses-1_FLAIR_roi.nii.gz") == (None, None)
    assert bids_detect_modality("sub-01_T1w_brain.nii.gz") == (None, None)
    assert bids_detect_modality("sub-01_task-rest_bold") == ("bold", "func")
