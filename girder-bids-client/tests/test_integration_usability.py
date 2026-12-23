"""Upload, riaggancio, log e storico contro lo stack di sviluppo, con soli dati sintetici."""
import json
import os
import uuid

import pytest
from test_integration import READ, WRITE, _grant, _quietly, h, user  # noqa: F401 (fixture)

import girder_bids

pytestmark = pytest.mark.integration


def test_resume_after_promotion_grouped_the_sidecar(h, tmp_path, capsys):
    """Promozione interrotta dopo il raggruppamento (simulato: JSON spostato nell'item del NIfTI)."""
    anat = tmp_path / "ds-group" / "sub-01" / "anat"
    anat.mkdir(parents=True)
    (tmp_path / "ds-group" / "dataset_description.json").write_text('{"Name": "s", "BIDSVersion": "1.9.0"}')
    (anat / "sub-01_T1w.nii.gz").write_bytes(b"synthetic-nifti")
    (anat / "sub-01_T1w.json").write_text("{}")
    for path in (tmp_path / "ds-group").rglob("*"):
        os.utime(path, (1e9, 1e9))
    gc = h.gc
    coll = gc.createCollection(f"girder-bids-client-test-{uuid.uuid4().hex[:8]}")
    staging = None
    try:
        post = gc.post

        def failing(path, *args, **kwargs):
            nonlocal staging
            if path.endswith("/promote"):
                staging = path.split("/")[2]
                raise girder_bids.GirderBidsError("simulated interruption")
            return post(path, *args, **kwargs)

        gc.post = failing
        try:
            with pytest.raises(girder_bids.GirderBidsError, match="simulated"):
                h.upload(tmp_path / "ds-group", f"/collection/{coll['name']}", validate=False, verbose=False)
        finally:
            del gc.post
        folder = gc.loadOrCreateFolder("anat", gc.loadOrCreateFolder("sub-01", staging, "folder")["_id"], "folder")
        items = {i["name"]: i for i in gc.listItem(folder["_id"])}
        sidecar = next(iter(gc.listFile(items["sub-01_T1w.json"]["_id"])))
        assert sidecar["name"] == "sub-01_T1w.json"
        gc.uploadFileToItem(items["sub-01_T1w.nii.gz"]["_id"], str(anat / "sub-01_T1w.json"))
        gc.delete(f"item/{items['sub-01_T1w.json']['_id']}")
        (anat / "sub-01_T1w.nii.gz").write_bytes(b"synthetic-NIFTI")  # stessa dimensione, mtime recente
        ds = h.upload(tmp_path / "ds-group", f"/collection/{coll['name']}", validate=False)
        assert "2 file(s) were already there" in capsys.readouterr().out
        ses = gc.loadOrCreateFolder("anat", ds.subject("01").id, "folder")
        items = list(gc.listItem(ses["_id"]))
        files = {f["name"]: f for f in gc.listFile(items[0]["_id"])}
        assert len(items) == 1 and set(files) == {"sub-01_T1w.nii.gz", "sub-01_T1w.json"}
        assert b"".join(gc.downloadFileAsIterator(files["sub-01_T1w.nii.gz"]["_id"])) == b"synthetic-NIFTI"
    finally:
        gc.delete(f"collection/{coll['_id']}")
        if staging:
            _quietly(gc.delete, f"folder/{staging}")


def test_upload_reattach_log_history(h, user, tmp_path, capsys):
    import nibabel as nib
    import numpy as np

    root = tmp_path / "ds-synth"
    anat = root / "sub-01" / "ses-01" / "anat"
    anat.mkdir(parents=True)
    (root / "dataset_description.json").write_text(json.dumps({"Name": "synthetic upload", "BIDSVersion": "1.9.0"}))
    (root / "README").write_text("synthetic\n")
    image = np.random.default_rng(0).integers(0, 500, (32, 32, 32)).astype("int16")
    nib.save(nib.Nifti1Image(image, np.eye(4)), anat / "sub-01_ses-01_T1w.nii.gz")
    (anat / "sub-01_ses-01_T1w.json").write_text('{"MagneticFieldStrength": 3}')

    for path in root.rglob("*"):  # piu' vecchi del margine fra orologi: alla ripresa si saltano
        os.utime(path, (1e9, 1e9))

    gc = h.gc
    coll = gc.createCollection(f"girder-bids-client-test-{uuid.uuid4().hex[:8]}")
    staging, jobs = None, []
    try:
        dest = f"/collection/{coll['name']}"
        # interrotto dopo l'upload, prima della promozione: al secondo giro si riprende lo stesso staging
        post = gc.post

        def failing(path, *args, **kwargs):
            if path.endswith("/promote"):
                staging_ids.append(path.split("/")[2])
                raise girder_bids.GirderBidsError("simulated interruption")
            return post(path, *args, **kwargs)

        staging_ids = []
        gc.post = failing
        try:
            with pytest.raises(girder_bids.GirderBidsError, match="simulated"):
                h.upload(root, dest, validate=False, verbose=False)
        finally:
            del gc.post
        staging = staging_ids[0]
        # un file arrivato e poi tolto in locale non deve essere pubblicato
        gc.uploadFileToFolder(staging, str(anat / "sub-01_ses-01_T1w.json"), filename="removed.txt")
        ds = h.upload(root, dest, validate=False)
        out = capsys.readouterr().out
        assert "Resuming" in out and "4 file(s) were already there" in out and "Removed" in out
        assert "removed.txt" not in [i["name"] for i in gc.listItem(ds.id)]
        assert ds.id == staging and ds.doc["name"] == "ds-synth"
        ses = ds.subject("01").session("01")
        assert repr(ses).startswith("<Session ds-synth/sub-01/ses-01 id=")
        names = [i["name"] for i in gc.listItem(gc.loadOrCreateFolder("anat", ses.id, "folder")["_id"])]
        assert names == ["sub-01_ses-01_T1w.nii.gz"]  # il sidecar e' nello stesso item
        with pytest.raises(girder_bids.Conflict):
            h.upload(root, dest, validate=False, verbose=False)

        run = h.mriqc.run(ses, modality="T1w")
        jobs.append(run.job_id)
        with pytest.raises(girder_bids.JobAlreadyActive) as active:
            h.mriqc.run(ses)
        assert active.value.job_id == run.job_id
        again = h.job(run.job_id)
        assert (again.tool, again.folder_id) == ("mriqc", ses.id)
        assert ses.run_of("mriqc").job_id == run.job_id
        assert isinstance(run.log(), str)
        run.cancel()
        with pytest.raises(girder_bids.JobFailed, match="cancelled"):
            run.wait(timeout=60, poll=1, verbose=True)

        rows = ses.history()
        assert [(r["job_id"], r["tool"], r["status"], r["session"]) for r in rows] == [
            (run.job_id, "mriqc", "cancelled", "ds-synth/sub-01/ses-01")]
        assert rows[0]["user"] and rows[0]["params"]["timeout"]
        assert [r["job_id"] for r in ds.history("mriqc")] == [run.job_id]

        # non admin con sola lettura: niente log, niente job altrui nello storico, messaggio chiaro
        _grant(h, "collection", coll["_id"], user["id"], READ)
        mine = user["hive"]
        theirs = mine.dataset(ds.id)
        assert theirs.history() == []
        with pytest.raises(girder_bids.PermissionDenied):
            mine.job(run.job_id)
        with pytest.raises(girder_bids.PermissionDenied, match="read-only"):
            mine.mriqc.run(theirs)
        _grant(h, "collection", coll["_id"], user["id"], WRITE)
        own = mine.mriqc.run(theirs.subject("01").session("01"), modality="T1w")
        jobs.append(own.job_id)
        own.cancel()
        assert [(r["job_id"], r["status"]) for r in mine.dataset(ds.id).history()] == [(own.job_id, "cancelled")]
        assert mine.job(own.job_id).log() is not None
    finally:
        for job_id in jobs:
            _quietly(gc.put, f"job/{job_id}/cancel")
            _quietly(gc.delete, f"job/{job_id}")
        gc.delete(f"collection/{coll['_id']}")
