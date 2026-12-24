"""Contro lo stack di sviluppo, con soli dati sintetici creati e cancellati qui.

Serve un token admin in GIRDER_TEST_TOKEN (URL in GIRDER_API_URL, default :8080): senza, si salta.
"""
import json
import os
import secrets
import uuid

import girder_client
import pytest
import requests

import girder_bids
from girder_bids import jobs

URL = os.environ.get("GIRDER_API_URL", "http://localhost:8080/api/v1")
pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def h():
    token = os.environ.get("GIRDER_TEST_TOKEN")
    if not token:
        pytest.skip("GIRDER_TEST_TOKEN not set")
    try:
        requests.get(f"{URL}/system/version", timeout=3).raise_for_status()
    except requests.RequestException:
        pytest.skip("development stack not reachable")
    return girder_bids.connect(URL, token=token)


@pytest.fixture(scope="module")
def data(h, tmp_path_factory):
    """Collection di prova: ds/sub-01/ses-01/anat/<T1w sintetico>."""
    import nibabel as nib
    import numpy as np

    tmp = tmp_path_factory.mktemp("synthetic")
    rng = np.random.default_rng(0)
    grid = np.indices((64, 64, 64)) - 32
    r = np.sqrt((grid ** 2).sum(0))
    image = np.select([r < 12, r < 20, r < 25], [900, 600, 300], 0) + rng.rayleigh(8, r.shape)
    nifti = tmp / "sub-01_ses-01_T1w.nii.gz"
    nib.save(nib.Nifti1Image(image.astype("int16"), np.diag([3.0, 3.0, 3.0, 1.0])), nifti)
    description = tmp / "dataset_description.json"
    description.write_text(json.dumps({"Name": "synthetic client test", "BIDSVersion": "1.9.0"}))

    gc = h.gc
    coll = gc.createCollection(f"girder-bids-client-test-{uuid.uuid4().hex[:8]}")
    jobs = []
    try:
        ds = gc.createFolder(coll["_id"], "ds", parentType="collection")
        gc.uploadFileToFolder(ds["_id"], str(description))
        folder = ds
        for name in ("sub-01", "ses-01", "anat"):
            folder = gc.createFolder(folder["_id"], name)
        gc.uploadFileToFolder(folder["_id"], str(nifti))
        yield {"collection": coll, "dataset": ds, "jobs": jobs}
    finally:
        try:
            for run in jobs:  # niente job attivi ne' job di prova lasciati in giro
                _quietly(run.wait, timeout=0, poll=1)
                _quietly(run.cancel)  # 409/400 se e' gia' finito
                _quietly(run.wait, timeout=60, poll=1)
                _quietly(gc.delete, f"job/{run.job_id}")
        finally:
            gc.delete(f"collection/{coll['_id']}")


def _quietly(fn, *args, **kwargs):
    """Un passo di pulizia che fallisce non ferma gli altri."""
    try:
        fn(*args, **kwargs)
    except (girder_bids.GirderBidsError, requests.RequestException):
        pass


@pytest.fixture(scope="module")
def user(h):
    """Utente NON admin, con un proprio token; cancellato alla fine."""
    name = f"clienttest{uuid.uuid4().hex[:8]}"
    password = secrets.token_urlsafe(24)
    doc = h.gc.post("user", parameters={"login": name, "email": f"{name}@example.com", "firstName": "Client",
                                        "lastName": "Test", "password": password})
    try:
        gc = girder_client.GirderClient(apiUrl=URL)
        gc.authenticate(username=name, password=password)
        yield {"id": doc["_id"], "hive": girder_bids.Hive(gc)}
    finally:
        h.gc.delete(f"user/{doc['_id']}")


def _grant(h, kind, resource_id, user_id, level):
    """ACL della risorsa (e del sottoalbero): solo l'utente di prova, al livello dato (None: nessuno)."""
    users = [] if level is None else [{"id": user_id, "level": level}]
    h.gc.put(f"{kind}/{resource_id}/access",
             parameters={"access": json.dumps({"users": users, "groups": []}), "recurse": True, "public": False})


READ, WRITE = 0, 1
LAUNCH_USERS = "diadema.launch_users"


def test_non_admin_permissions(h, data, user):
    ds_id, coll_id = data["dataset"]["_id"], data["collection"]["_id"]
    mine = user["hive"]
    try:
        _grant(h, "collection", coll_id, user["id"], READ)
        ds = mine.dataset(ds_id)
        ses = ds.subject("01").session("01")
        with pytest.raises(girder_bids.PermissionDenied):
            mine.mriqc.run(ses)
        with pytest.raises(girder_bids.PermissionDenied, match="read-only"):  # batch/targets e' vuoto senza WRITE
            mine.mriqc.run(ds)

        _grant(h, "collection", coll_id, user["id"], WRITE)
        original = h.gc.get("system/setting", parameters={"key": LAUNCH_USERS})
        admin_id = h.gc.get("user/me")["_id"]
        try:
            h.gc.put("system/setting", parameters={"key": LAUNCH_USERS, "value": json.dumps([admin_id])})
            with pytest.raises(girder_bids.PermissionDenied):
                mine.mriqc.run(ses)
        finally:
            h.gc.put("system/setting", parameters={"key": LAUNCH_USERS, "value": json.dumps(original)})
    finally:
        _grant(h, "collection", coll_id, user["id"], None)


def test_navigation(h, data):
    ds = h.dataset(f"/collection/{data['collection']['name']}/ds")
    assert ds.id == data["dataset"]["_id"] == h.dataset(ds.id).id
    assert ds.subject("sub-01").session("01").label == "01"
    assert any(d.id == ds.id for d in h.datasets(name="synthetic client test"))
    with pytest.raises(girder_bids.NotFound):
        h.dataset("/collection/does-not-exist-client-test")
    assert "modality" in h.mriqc.params()


def test_run_conflict_cancel_and_batch(h, data):
    ds = h.dataset(data["dataset"]["_id"])
    ses = ds.subject("01").session("01")
    run = h.mriqc.run(ses, modality="T1w")
    data["jobs"].append(run)
    assert run.status() in ("queued", "running")
    with pytest.raises(girder_bids.JobAlreadyActive):
        h.mriqc.run(ses)
    run.cancel()
    with pytest.raises(girder_bids.JobFailed, match="cancelled"):
        run.wait(timeout=60, poll=1)

    batch = h.mriqc.run(ds.subject("01"), modality="T1w")
    data["jobs"].extend(batch.runs)
    assert len(batch.runs) == 1 and batch.status()["summary"]["total"] == 1
    batch.cancel()
    with pytest.raises(girder_bids.BatchFailed):
        batch.wait(timeout=60, poll=1)


def test_mriqc_to_the_end(h, data, user, tmp_path):
    """MRIQC reale sul fantoccio: se fallisce su dati sintetici va bene, purche' lo stato arrivi."""
    ses = h.dataset(data["dataset"]["_id"]).subject("01").session("01")
    run = h.mriqc.run(ses, modality="T1w", timeout=900)
    data["jobs"].append(run)
    try:
        run.wait(timeout=float(os.environ.get("GIRDER_TEST_MRIQC_WAIT", "480")), poll=5)
    except girder_bids.JobFailed as e:
        assert e.job_status == "error"
        pytest.skip("MRIQC failed on synthetic data: download not exercised")
    except girder_bids.WaitTimeout:
        run.cancel()
        pytest.skip("MRIQC still running: cancelled, download not exercised")
    assert "T1w" in run.results()["modalities"]
    paths = {str(p.relative_to(tmp_path)) for p in run.download(tmp_path)}
    assert "dataset_description.json" in paths
    assert any(p.startswith("sub-01/ses-01/anat/") for p in paths)
    assert any(p.endswith(".html") and "/" not in p for p in paths)

    # utente che legge la sessione ma non la radice del dataset: errore di permesso, spiegato
    _grant(h, "folder", ses.id, user["id"], READ)
    try:
        theirs = jobs.Run(user["hive"], "mriqc", ses.id, run.job_id)
        assert "T1w" in theirs.results()["modalities"]
        with pytest.raises(girder_bids.PermissionDenied, match="dataset root is needed"):
            theirs.download(tmp_path / "other")
        assert not (tmp_path / "other").exists()
    finally:
        _grant(h, "folder", ses.id, user["id"], None)


def test_validate_and_download_report(h, data, tmp_path):
    ds = h.dataset(data["dataset"]["_id"])
    v = h.validate(ds)
    data["jobs"].append(v)
    v.wait(timeout=240, poll=2)
    assert "valid" in v.results()
    assert [(r["tool"], r["status"]) for r in ds.history() if r["job_id"] == v.job_id] == [
        ("bids-validator", "completed")]
    paths = {str(p.relative_to(tmp_path)) for p in v.download(tmp_path)}
    assert any(p.startswith("reports/") for p in paths), paths
    whole = ds.download_derivatives("bids_validator", tmp_path / "all")
    assert {str(p.relative_to(tmp_path / "all")) for p in whole} >= paths
