"""
Permessi del lancio (registro #40: READ sulla sessione + WRITE sui derivati) e dello stato del batch
(#44: nessuna etichetta delle cartelle non piu' leggibili). Solo dati sintetici.
"""

import pytest
import yaml
from bson import ObjectId

pytestmark = [
    pytest.mark.plugin("jobs"),
    pytest.mark.plugin("worker"),
    pytest.mark.plugin("bids_hive"),
]

from girder.constants import AccessType
from girder.exceptions import ValidationException
from girder.models.folder import Folder
from girder.models.item import Item
from girder_jobs.constants import JobStatus
from girder_jobs.models.job import Job

from girder_bids_hive.manifest import validate_manifest
from girder_bids_hive.models.batch import DiademaBatch
from girder_bids_hive.rest import _readable_folder_ids

from .test_batch import MANIFESTS, _make_dataset, _pull_jobs, _run_batch
from .test_pull_jobs import _claim, _worker_api_url, outsider, owner  # noqa: F401
from .test_pull_results import _results
from .test_pull_switch import _assetstore, _run, mri_session  # noqa: F401


def _grant(folder, user, level):
    """Accesso su tutta la sottocartella (None: revoca)."""
    folder = Folder().load(folder["_id"], force=True)
    Folder().setUserAccess(folder, user, level, save=True)
    for child in Folder().find({"parentId": folder["_id"], "parentCollection": "folder"}):
        _grant(child, user, level)


def _root(ses):
    subject = Folder().load(ses["parentId"], force=True)
    return Folder().load(subject["parentId"], force=True)


@pytest.fixture
def reader(server, owner, outsider, mri_session):
    ses = mri_session[0]
    _grant(_root(ses), outsider, AccessType.READ)
    return outsider


def _derivatives(ses, owner, user):
    folder = Folder().createFolder(_root(ses), "derivatives", creator=owner)
    _grant(folder, user, AccessType.WRITE)
    return folder


def test_read_only_everywhere_cannot_launch(server, owner, reader, mri_session):
    ses = mri_session[0]
    for params in ({}, {"dryRun": True}, {"force": True}):
        assert _run(server, reader, ses, **params).status.startswith("403")
    out = _run_batch(server, reader, "mriqc", _root(ses), [{"folderId": str(ses["_id"])}])
    assert (out.json["queued"], out.json["skipped"]) == (0, 1)
    assert not _pull_jobs()
    assert "diadema" not in Folder().load(ses["_id"], force=True)


def test_read_session_and_write_derivatives_can_launch_and_upload(server, owner, reader, mri_session):
    ses = mri_session[0]
    _derivatives(ses, owner, reader)
    listing = server.request(path="/bids_hive/batch/targets", user=reader,
                             params={"folderId": str(_root(ses)["_id"]), "toolId": "mriqc"})
    assert [t["folder_id"] for t in listing.json["targets"]] == [str(ses["_id"])]
    resp = _run(server, reader, ses)
    assert resp.status == "200 OK", resp.json
    claim = _claim(server, "w1").json
    kw = claim["job"]["kwargs"]
    up = server.request(
        path=f"/bids_hive/job/{claim['job']['_id']}/derivative", method="POST", token=claim["jobToken"],
        params={"name": f"sub-{kw['participant_label']}_ses-{kw['session_label']}_T1w.json", "datatype": "anat",
                "toolVersion": "1.0.0"},
        body=b"{}", type="application/octet-stream", exception=True)
    assert up.status == "200 OK", up.json


def test_batch_with_read_session_and_write_derivatives(server, owner, reader, mri_session):
    ses = mri_session[0]
    _derivatives(ses, owner, reader)
    out = _run_batch(server, reader, "mriqc", _root(ses), [{"folderId": str(ses["_id"])}])
    assert out.json["queued"] == 1, out.json


def test_without_session_write_no_force_and_no_other_root(server, owner, reader, mri_session):
    """Chi ha solo READ sulla sessione non ne riscrive lo stato puntando i derivati in una cartella propria,
    ne' annulla il job di un altro con force."""
    ses = mri_session[0]
    mine = Folder().createFolder(reader, "scratch", parentType="user", creator=reader)
    assert _run(server, reader, ses, derivativesRootId=mine["_id"]).status.startswith("400")
    _derivatives(ses, owner, reader)
    job_id = _run(server, owner, ses).json["job_id"]
    assert _run(server, reader, ses, force=True, replace=True).status.startswith("403")
    assert Folder().load(ses["_id"], force=True)["diadema"]["mriqc"]["job_id"] == job_id


def test_batch_status_hides_folders_no_longer_readable(server, owner, reader, mri_session):
    ses = mri_session[0]
    root = _root(ses)
    _grant(root, reader, AccessType.WRITE)  # il difetto #44 non dipende da #40
    batch_id = _run_batch(server, reader, "mriqc", root, [
        {"folderId": str(ses["_id"])}]).json["batch_id"]
    _grant(root, reader, None)

    resp = server.request(path=f"/bids_hive/batch/{batch_id}/status", user=reader)
    assert resp.status == "200 OK"
    body = resp.json
    assert body["targets"] == [] and body["notAccessible"] == 1
    assert body["summary"] == {"total": 0} and body["root_folder_name"] == ""
    for secret in ("sub-001", "ses-01", "BIDSDataset", str(ses["_id"])):
        assert secret not in str(body)
    assert server.request(path="/bids_hive/batch", user=reader).json[0]["root_folder_name"] == ""


def test_manifest_disclaimer_is_kept_and_plain_text():
    raw = yaml.safe_load((MANIFESTS / "lstai.yaml").read_text())
    assert validate_manifest(raw)["display"][0]["disclaimer"] == "Research results, not a diagnosis."
    raw["display"][0]["disclaimer"] = "<b>x</b>"
    with pytest.raises(ValidationException):
        validate_manifest(raw)


def _variant_dir(ses, owner, name):
    """derivatives/mriqc-<name> gia' esistente, ereditata dal grezzo."""
    parent = Folder().createFolder(_root(ses), "derivatives", creator=owner, reuseExisting=True)
    return Folder().createFolder(parent, f"mriqc-{name}", creator=owner, reuseExisting=True)


def test_batch_without_write_on_the_variant_is_skipped_not_failed(server, owner, reader, mri_session):
    ses = mri_session[0]
    _derivatives(ses, owner, reader)
    _grant(_variant_dir(ses, owner, "locked"), reader, AccessType.READ)
    out = _run_batch(server, reader, "mriqc", _root(ses), [{"folderId": str(ses["_id"])}],
                     params={"variant": "locked"}).json
    assert (out["skipped"], out["failed"]) == (1, 0), out
    assert "mriqc-locked" in out["targets"][0]["message"]


def test_upload_refused_after_write_is_revoked(server, owner, reader, mri_session):
    ses = mri_session[0]
    derivatives = _derivatives(ses, owner, reader)
    assert _run(server, reader, ses).status == "200 OK"
    claim = _claim(server, "w1").json
    kw = claim["job"]["kwargs"]
    _grant(derivatives, reader, AccessType.READ)
    up = server.request(
        path=f"/bids_hive/job/{claim['job']['_id']}/derivative", method="POST", token=claim["jobToken"],
        params={"name": f"sub-{kw['participant_label']}_ses-{kw['session_label']}_T1w.json", "datatype": "anat",
                "toolVersion": "1.0.0"},
        body=b"{}", type="application/octet-stream", exception=True)
    assert up.status.startswith("403"), up.json


def test_batch_cancel_of_own_jobs_without_session_write(server, owner, reader, mri_session):
    ses = mri_session[0]
    _derivatives(ses, owner, reader)
    batch_id = _run_batch(server, reader, "mriqc", _root(ses), [{"folderId": str(ses["_id"])}]).json["batch_id"]
    out = server.request(path=f"/bids_hive/batch/{batch_id}/cancel", method="POST", user=reader).json
    assert (out["cancelled"], out["skipped"]) == (1, 0), out
    # rilancio del proprietario: il job corrente non e' piu' di chi ha solo READ
    job_id = _run(server, owner, ses, replace=True).json["job_id"]
    out = server.request(path=f"/bids_hive/batch/{batch_id}/cancel", method="POST", user=reader).json
    assert (out["cancelled"], out["skipped"]) == (0, 1), out
    assert Folder().load(ses["_id"], force=True)["diadema"]["mriqc"] == {"status": "queued", "job_id": job_id}


def test_batch_status_with_a_hidden_target(server, owner, reader, mri_session):
    ses = mri_session[0]
    root = _root(ses)
    _make_dataset(owner, subjects=("sub-002",), with_files=True)
    subject = Folder().findOne({"parentId": root["_id"], "name": "sub-002"})
    other = Folder().findOne({"parentId": subject["_id"], "name": "ses-01"})
    _grant(root, reader, AccessType.WRITE)
    t1w = Item().findOne({"name": "sub-001_ses-01_T1w.nii.gz", "folderId": {"$in": [
        f["_id"] for f in Folder().find({"parentId": ses["_id"]})]}})
    file_id = str(next(Item().childFiles(t1w))["_id"])
    launched = _run_batch(server, reader, "mriqc", root,
                          [{"folderId": str(ses["_id"])}, {"folderId": str(other["_id"])}]).json
    assert launched["queued"] == 2, launched
    DiademaBatch().update({"_id": ObjectId(launched["batch_id"])},
                          {"$set": {"params.selectedFileIds": file_id}}, multi=False)

    def _status():
        return server.request(path=f"/bids_hive/batch/{launched['batch_id']}/status", user=reader).json

    assert _status()["params"]["selectedFileIds"] == file_id
    _grant(other, reader, None)
    body = _status()
    assert [t["folderId"] for t in body["targets"]] == [str(ses["_id"])]
    assert body["notAccessible"] == 1 and body["summary"] == {"total": 1, "queued": 1}
    assert body["root_folder_name"] == "BIDSDataset"
    assert "selectedFileIds" not in body["params"]
    # il solo target attivo e' quello nascosto: il batch non e' finito
    Folder().update({"_id": ses["_id"]}, {"$set": {"diadema.mriqc.status": "completed"}}, multi=False)
    assert _status()["done"] is False
    # job del batch chiuso, cartella nascosta di nuovo attiva (rilancio altrui): non deve trasparire
    hidden_job = next(t["jobId"] for t in DiademaBatch().load(launched["batch_id"], force=True)["targets"]
                      if t["folderId"] == str(other["_id"]))
    seen_job = _status()["targets"][0]["jobId"]  # anche il job visibile si chiude, non solo la cartella (#98)
    Job().update({"_id": ObjectId(seen_job)}, {"$set": {"status": JobStatus.SUCCESS}}, multi=False)
    Job().update({"_id": ObjectId(hidden_job)}, {"$set": {"status": JobStatus.SUCCESS}}, multi=False)
    Folder().update({"_id": other["_id"]}, {"$set": {"diadema.mriqc.status": "running"}}, multi=False)
    assert _status()["done"] is True


def test_launcher_cancels_own_session_job_without_session_write(server, owner, reader, mri_session):
    ses = mri_session[0]
    _derivatives(ses, owner, reader)

    def _cancel():
        return server.request(path=f"/bids_hive/session/{ses['_id']}/cancel/mriqc", method="POST", user=reader,
                              exception=True)

    assert _run(server, owner, ses).status == "200 OK"
    assert _cancel().status.startswith("403")  # job di un altro
    Job().cancelJob(Job().findOne({}))
    assert _run(server, reader, ses).status == "200 OK"
    assert _cancel().status == "200 OK"
    assert Folder().load(ses["_id"], force=True)["diadema"]["mriqc"]["status"] == "cancelled"


@pytest.mark.parametrize("locked", [("sub-001",), ("sub-001", "ses-01", "anat"), ("logs",)])
def test_upload_respects_acl_of_destination_subfolder(server, owner, reader, mri_session, locked):
    ses = mri_session[0]
    parent = _variant_dir(ses, owner, "x")
    _grant(parent, reader, AccessType.WRITE)
    for name in locked:
        parent = Folder().createFolder(parent, name, creator=owner)
    _grant(parent, reader, AccessType.READ)
    assert _run(server, reader, ses, variant="x").status == "200 OK"
    claim = _claim(server, "w1").json
    kw = claim["job"]["kwargs"]
    datatype = "logs" if locked == ("logs",) else "anat"
    up = server.request(
        path=f"/bids_hive/job/{claim['job']['_id']}/derivative", method="POST", token=claim["jobToken"],
        params={"name": f"sub-{kw['participant_label']}_ses-{kw['session_label']}_T1w.json", "datatype": datatype,
                "toolVersion": "1.0.0"},
        body=b"{}", type="application/octet-stream", exception=True)
    assert up.status.startswith("403"), up.json
    # nessuna cartella creata sotto quella in sola lettura
    assert len(locked) == 3 or not Folder().findOne({"parentId": parent["_id"]})


def test_history_folders_skip_derivatives(server, owner, mri_session):
    ses = mri_session[0]
    pipeline = _variant_dir(ses, owner, "x")  # bersaglio possibile di un job sul dataset
    deeper = Folder().createFolder(pipeline, "sub-001", creator=owner)
    ids = _readable_folder_ids(_root(ses), owner)
    assert str(ses["_id"]) in ids and str(pipeline["_id"]) in ids and str(deeper["_id"]) not in ids


@pytest.mark.parametrize("locked", ["pipeline", "logs"])
def test_session_results_do_not_write_where_the_owner_cannot(server, owner, reader, mri_session, locked):
    ses = mri_session[0]
    pipeline = _variant_dir(ses, owner, "x")
    _grant(pipeline, reader, AccessType.WRITE)
    logs = Folder().createFolder(pipeline, "logs", creator=owner)
    assert _run(server, reader, ses, variant="x").status == "200 OK"
    claim = _claim(server, "w1").json
    _grant(logs if locked == "logs" else pipeline, reader, AccessType.READ)
    item = claim["job"]["kwargs"]["inputs"][0]["item_id"]
    resp = _results(server, claim["job"]["_id"], claim["jobToken"],
                    {"results": {"mriqc_version": "1.0.0"}, "items": {item: {}}})
    assert resp.status == "200 OK", resp.json  # i risultati restano
    assert not Item().findOne({"folderId": logs["_id"]})
    description = Item().findOne({"folderId": pipeline["_id"], "name": "dataset_description.json"})
    assert bool(description) == (locked == "logs")


def test_job_title_loses_labels_when_the_folder_is_no_longer_readable(server, owner, reader, admin, mri_session):
    """#56a: il creatore di un job continua a vederlo in GET job; il titolo non deve ripetergli soggetto e sessione."""
    ses = mri_session[0]
    _derivatives(ses, owner, reader)
    job_id = _run(server, reader, ses).json["job_id"]

    def titles(user):
        one = server.request(path=f"/job/{job_id}", user=user)
        listed = server.request(path="/job", user=reader)
        every = server.request(path="/job/all", user=admin)
        return one.json["title"], next(j["title"] for j in listed.json if j["_id"] == job_id), \
            next(j["title"] for j in every.json if j["_id"] == job_id)

    Job().updateJob(Job().load(job_id, force=True), log="reading sub-001_T1w\n", progressMessage="sub-001")
    before = titles(reader)
    assert all("sub-" in t for t in before), before
    _grant(_root(ses), reader, None)
    one, listed, every = titles(reader)
    assert "sub-" not in one + listed and "ses-" not in one + listed, (one, listed)
    assert "sub-" in every  # l'admin legge la cartella: titolo intero
    # #56: anche log e messaggio di avanzamento
    hidden = server.request(path=f"/job/{job_id}", user=reader).json
    assert "sub-" not in "".join(hidden["log"]) + (hidden["progress"] or {}).get("message", "")
    assert "sub-001_T1w" in "".join(server.request(path=f"/job/{job_id}", user=admin).json["log"])
