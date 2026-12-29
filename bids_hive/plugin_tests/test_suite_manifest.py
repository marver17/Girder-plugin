"""
Un tool nuovo e' solo un manifest: i due comandi della suite finta di hive-worker/tests/fixtures/suite dal
worker che li offre al Test dell'admin, assegnazione, approvazione, lancio e upload, senza codice per tool.
Il lato worker sta in hive-worker/tests/test_suite_manifest.py. Solo dati sintetici.
"""

from pathlib import Path

import pytest
import yaml
from girder.exceptions import ValidationException
from girder.models.folder import Folder
from girder.models.setting import Setting
from girder_jobs.models.job import Job

pytestmark = [
    pytest.mark.plugin("jobs"),
    pytest.mark.plugin("worker"),
    pytest.mark.plugin("bids_hive"),
]

from girder_bids_hive import pull_jobs  # noqa: E402
from girder_bids_hive.manifest import digest, validate_manifest  # noqa: E402
from girder_bids_hive.settings import PluginSettings  # noqa: E402

from .test_manifest import MANIFEST as MRIQC, SECRET, _approve, _Worker  # noqa: E402
from .test_pull_jobs import _claim, _key_token, _make_worker, _worker_api_url  # noqa: E402,F401
from .test_pull_switch import _add_item, _assetstore, _only_job, _run, mri_session, owner  # noqa: E402,F401

SUITE = Path(__file__).resolve().parents[2] / "hive-worker/tests/fixtures/suite"


def _manifests():
    return {m["tool"]: m for m in (yaml.safe_load(p.read_text()) for p in sorted(SUITE.glob("*.yaml")))}


def _workers(tools):
    Setting().set(PluginSettings.WORKERS, [{"name": "w1", "url": "http://w1:8000", "tools": tools, "secret": SECRET}])


def _test(server, owner):
    return server.request(path="/bids_hive/workers/test", method="POST", user=owner, params={"name": "w1"}).json


def _derivatives():
    root = Folder().findOne({"name": "BIDSDataset"})
    return Folder().findOne({"parentId": root["_id"], "name": "derivatives"})


def test_new_fields_are_kept_only_when_present():
    norm = validate_manifest(_manifests()["toybox-copy"])
    assert norm["suite"] == {"id": "toybox", "title": "Toybox", "group": "bias-correction"}
    assert norm["cli"] == "ToyCopy" and norm["params"]["level"]["advanced"] is True
    assert validate_manifest(norm) == norm  # il setting si rivalida per intero
    old = validate_manifest({**MRIQC, "params": {n: {k: v for k, v in p.items() if k != "advanced"}
                                                for n, p in MRIQC["params"].items()}})
    assert "suite" not in old and not any("advanced" in p for p in old["params"].values())


@pytest.mark.parametrize("cli", ["3dSkullStrip", "@SSwarper", "antsBrainExtraction.sh", "N4BiasFieldCorrection"])
def test_real_command_names_are_accepted(cli):
    assert validate_manifest({**_manifests()["toybox-copy"], "cli": cli})["cli"] == cli


@pytest.mark.parametrize("change", [
    lambda m: m.update(cli="Toy Copy"),
    lambda m: m.update(cli="bin/toy"),
    lambda m: m.update(suite={"id": "Toy Box", "title": "x"}),
    lambda m: m.update(suite={"id": "toy"}),
    lambda m: m.update(suite={"id": "toy", "title": "x", "group": "Preprocessing"}),
    lambda m: m["params"]["level"].update(advanced="yes"),
    lambda m: m["results"]["files"]["outputs"][0].update(name="x_{entities}.nii.gz"),
    lambda m: m["results"]["files"]["outputs"][0].update(name="desc-{session}_T1w.nii.gz"),
    lambda m: m["results"]["files"]["outputs"][0].update(name="desc-x_T1w.py"),
    lambda m: m["results"]["files"]["outputs"].append(dict(m["results"]["files"]["outputs"][0])),
    lambda m: m.update(command=["x", "{entities}"]),
])
def test_invalid_new_fields_are_rejected(change):
    m = _manifests()["toybox-copy"]
    change(m)
    with pytest.raises(ValidationException):
        validate_manifest(m)


def test_from_manifest_to_derivative(server, owner, mri_session, monkeypatch):
    offered = {**_manifests(), "broken": {"tool": "broken", "command": 3}, "Bad Name": {}}
    _workers(["mriqc"])
    monkeypatch.setattr(pull_jobs.requests, "get", _Worker(offered))
    out = _test(server, owner)
    assert out["manifests"] == {} and set(out["available"]) == {"toybox-copy", "toybox-mask", "broken"}
    assert "Manifest broken" in out["available"]["broken"]["error"]
    seen = out["available"]["toybox-copy"]
    assert seen["digest"] == digest(offered["toybox-copy"]) and seen["command"] == offered["toybox-copy"]["command"]
    assert seen["params"]["level"]["flag"] == "-s" and seen["inputs"]["roles"]["t1w"]["flag"] == "-i"
    assert seen["results"]["files"]["outputs"] and seen["resources"] == {"cpu": 1}
    # non assegnato: non si approva; assegnato (il bottone Assign + Save), si approva con la rotta di sempre
    assert _approve(server, owner, tool="toybox-copy").status == "400 Bad Request"
    _workers(["toybox-copy", "toybox-mask"])
    for tool in ("toybox-copy", "toybox-mask"):
        assert _approve(server, owner, tool=tool, seen=out["available"][tool]["digest"]).status == "200 OK"

    public = server.request(path="/bids_hive/tools", user=owner).json["toybox-copy"]
    assert public["suite"]["id"] == "toybox" and public["cli"] == "ToyCopy" and "command" not in public

    resp = _run(server, owner, mri_session[0], tool="toybox-copy")
    assert resp.status == "200 OK", resp.json
    assert _only_job()["type"] == "bids_hive.toybox-copy"
    kwargs = _only_job()["kwargs"]
    assert kwargs["inputs"][0]["stem"] == "sub-001_ses-01_T1w" and kwargs["inputs"][0]["datatype"] == "anat"

    body = _claim(server, _key_token(_make_worker("toyworker")), caps=("toybox-copy",)).json
    for name, datatype in (("sub-001_ses-01_desc-threads_T1w.txt", "anat"), ("sub-001_ses-01_desc-x_epi.h5", "fmap")):
        resp = server.request(path=f"/bids_hive/job/{body['job']['_id']}/derivative", method="POST",
                              token=body["jobToken"], params={"name": name, "datatype": datatype}, body=b"x",
                              type="application/octet-stream", exception=True)
        assert resp.status == "200 OK", resp.json


@pytest.fixture
def toy(server):
    Setting().set(PluginSettings.TOOL_MANIFESTS, {"toybox-copy": _manifests()["toybox-copy"]})


def test_a_hand_picked_file_must_have_a_modality_of_the_role(toy, server, owner, mri_session):
    ses = mri_session[0]
    anat = Folder().findOne({"parentId": ses["_id"], "name": "anat"})
    _, t2 = _add_item(anat, owner, "sub-001_ses-01_run-9_T2w.nii.gz")
    t2_file = str(t2["_id"])
    resp = _run(server, owner, ses, tool="toybox-copy", t1wFileId=t2_file)
    assert resp.status == "400 Bad Request"
    assert "sub-001_ses-01_run-9_T2w.nii.gz" in resp.json["message"] and "T1w" in resp.json["message"]
    # scelta generica: i file non usati si elencano per nome, non per id
    resp = _run(server, owner, ses, tool="toybox-copy", selectedFileIds=f"{mri_session[1]['T1w'][1]['_id']},{t2_file}")
    assert resp.status == "400 Bad Request" and t2_file not in resp.json["message"]
    assert "sub-001_ses-01_run-9_T2w.nii.gz" in resp.json["message"]


@pytest.mark.parametrize("name", ["sub-001_ses-01_UNIT1.nii.gz", "mprage.nii.gz"])
def test_a_file_of_unrecognized_modality_can_still_be_picked(toy, server, owner, mri_session, name):
    anat = Folder().findOne({"parentId": mri_session[0]["_id"], "name": "anat"})
    _, file = _add_item(anat, owner, name)
    resp = _run(server, owner, mri_session[0], tool="toybox-copy", t1wFileId=str(file["_id"]))
    assert resp.status == "200 OK", resp.json
    assert [i["file_id"] for i in _only_job()["kwargs"]["inputs"]] == [str(file["_id"])]


@pytest.mark.parametrize("preexisting", [False, True])
def test_cancel_removes_derivatives_only_if_created_by_bids_hive(toy, server, owner, mri_session, preexisting):
    if preexisting:
        Folder().createFolder(Folder().findOne({"name": "BIDSDataset"}), "derivatives", creator=owner)
    assert _run(server, owner, mri_session[0], tool="toybox-copy").status == "200 OK"
    assert _derivatives()
    Job().cancelJob(Job().load(_only_job()["_id"], force=True))
    assert bool(_derivatives()) is preexisting
