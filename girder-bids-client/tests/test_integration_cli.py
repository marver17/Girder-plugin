"""`girder-bids` (processo vero) contro lo stack di sviluppo, con soli dati sintetici."""
import json
import os
import subprocess
import sys
import uuid

import pytest
from test_integration import URL, _quietly, h  # noqa: F401 (fixture)

import girder_bids

pytestmark = pytest.mark.integration


def cli(*argv):
    env = {**os.environ, "GIRDER_API_URL": URL, "GIRDER_TOKEN": os.environ["GIRDER_TEST_TOKEN"]}
    env.pop("GIRDER_API_KEY", None)
    done = subprocess.run([sys.executable, "-m", "girder_bids.cli", *argv], env=env, capture_output=True,
                          text=True, timeout=400)
    assert env["GIRDER_TOKEN"] not in done.stdout + done.stderr and "Traceback" not in done.stderr, done.stderr
    return done


def test_cli_upload_validate_run_history(h, tmp_path):
    import nibabel as nib
    import numpy as np

    root = tmp_path / "ds-cli"
    anat = root / "sub-01" / "ses-01" / "anat"
    anat.mkdir(parents=True)
    (root / "dataset_description.json").write_text(json.dumps({"Name": "synthetic cli", "BIDSVersion": "1.9.0"}))
    (root / "README").write_text("synthetic\n")
    image = np.random.default_rng(0).integers(0, 500, (32, 32, 32)).astype("int16")
    for suffix in ("T1w", "T2w"):
        nib.save(nib.Nifti1Image(image, np.eye(4)), anat / f"sub-01_ses-01_{suffix}.nii.gz")
    gc = h.gc
    coll = gc.createCollection(f"girder-bids-client-test-{uuid.uuid4().hex[:8]}")
    jobs = []
    try:
        dest = f"/collection/{coll['name']}"
        done = cli("upload", str(root), dest, "--json", "--wait-timeout", "300")
        assert done.returncode in (0, 3), done.stderr
        out = json.loads(done.stdout)
        ds_id = out["dataset_id"]
        jobs.append(out["validation"]["job_id"])
        assert out["validation"]["valid"] is (done.returncode == 0)

        done = cli("validate", f"{dest}/ds-cli", "--wait", "--wait-timeout", "300")
        assert done.returncode in (0, 3) and "report: derivatives/bids-validator/reports/" in done.stdout
        jobs.append(done.stdout.split()[1])
        done = cli("download-derivatives", ds_id, "bids-validator", str(tmp_path / "out"))
        assert done.returncode == 0 and list((tmp_path / "out" / "reports").iterdir())
        assert ds_id in cli("datasets", "--name", "synthetic cli").stdout

        ses = h.dataset(ds_id).subject("01").session("01")
        done = cli("run", "mriqc", ses.id, "--modality", "T1w", "--modality", "T2w", "--timeout", "600", "--json")
        assert done.returncode == 0, done.stderr
        job_id = json.loads(done.stdout)["job_id"]
        jobs.append(job_id)
        with pytest.raises(girder_bids.JobAlreadyActive) as active:
            h.mriqc.run(ses)
        assert active.value.job_id == job_id and active.value.extra["job_id"] == job_id
        batch = h.mriqc.run(h.dataset(ds_id))
        assert batch.skipped[0]["activeJobId"] == job_id
        assert job_id in cli("job", job_id).stdout
        h.job(job_id).cancel()
        done = cli("job", job_id, "--wait", "--wait-timeout", "90")
        assert done.returncode == 1 and "cancelled" in done.stderr

        rows = ses.history("mriqc")
        assert [(r["job_id"], r["status"], r["session"]) for r in rows] == [
            (job_id, "cancelled", "ds-cli/sub-01/ses-01")]
        assert rows[0]["user"] and rows[0]["params"]["modalities"] == ["T1w", "T2w"]
        assert rows[0]["params"]["timeout"] == 600
        assert cli("run", "mriqc", ses.id, "--nope", "1").returncode == 2
    finally:
        for job_id in jobs:
            _quietly(gc.put, f"job/{job_id}/cancel")
            _quietly(gc.delete, f"job/{job_id}")
        gc.delete(f"collection/{coll['_id']}")
