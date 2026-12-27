"""
F1.f: i tool di calcolo non usano piu' Celery. Senza manifest approvato FreeSurfer e LST-AI non si lanciano,
i job Celery rimasti dall'upgrade si chiudono dal pannello e il worker generico tiene solo cio' che serve alle
code `local`/`celery` di Girder.
"""

import os

import pytest

pytestmark = [
    pytest.mark.plugin("jobs"),
    pytest.mark.plugin("worker"),
    pytest.mark.plugin("bids_hive"),
]

from girder.models.folder import Folder  # noqa: E402
from girder.models.item import Item  # noqa: E402
from girder_jobs.constants import JobStatus  # noqa: E402
from girder_jobs.models.job import Job  # noqa: E402


def _session(owner):
    ses = Folder().createFolder(owner, "ses-01", parentType="user", creator=owner)
    item = Item().createItem("sub-001_ses-01_T1w.nii.gz", owner, ses)
    return ses, item


@pytest.mark.parametrize("tool", ["freesurfer", "lstai"])
def test_run_without_approved_manifest_is_400(server, fsAssetstore, admin, tool):
    ses, _ = _session(admin)
    resp = server.request(path=f"/bids_hive/session/{ses['_id']}/run/{tool}", method="POST", user=admin)
    assert resp.status == "400 Bad Request", resp.json
    assert resp.json["message"] == f"no approved manifest for {tool}: approve it in Workers"
    assert "diadema" not in Folder().load(ses["_id"], force=True)
    assert Job().find({}).count() == 0


@pytest.mark.parametrize("job_status, state", [
    (JobStatus.QUEUED, "queued"), (JobStatus.RUNNING, "running"), (JobStatus.SUCCESS, "uploading"),
    (824, "cancelling"),
])
def test_leftover_celery_job_is_closed_by_cancel(server, fsAssetstore, admin, job_status, state):
    """Nessun worker chiudera' piu' un job Celery: Cancel chiude subito job, sessione e item."""
    ses, item = _session(admin)
    job = Job().createJob(title="t", type="diadema_freesurfer", user=admin, handler=None)  # forma reale dei vecchi job
    Job().update({"_id": job["_id"]}, {"$set": {"status": job_status}})
    Folder().update({"_id": ses["_id"]}, {"$set": {
        "diadema.freesurfer": {"status": state, "job_id": str(job["_id"])}}})
    Item().update({"_id": item["_id"]}, {"$set": {"diadema.freesurfer.status": state}})

    resp = server.request(path=f"/bids_hive/session/{ses['_id']}/cancel/freesurfer", method="POST", user=admin)

    assert resp.status == "200 OK", resp.json
    assert Folder().load(ses["_id"], force=True)["diadema"]["freesurfer"]["status"] == "cancelled"
    assert Item().load(item["_id"], force=True)["diadema"]["freesurfer"]["status"] == "cancelled"
    expected = JobStatus.SUCCESS if job_status == JobStatus.SUCCESS else JobStatus.CANCELED
    assert Job().load(job["_id"], force=True)["status"] == expected


def test_generic_worker_plugin_keeps_only_girder_queue_settings(server, monkeypatch):
    from celery import Celery

    from girder_bids_hive import worker_entry

    monkeypatch.setenv("GIRDER_API_URL", "http://girder:8080/api/v1")
    monkeypatch.delenv("GIRDER_WORKER_API_URL", raising=False)
    app = Celery("t")
    worker_entry._on_worker_init(app)

    assert app.conf.broker_heartbeat == 0
    assert app.conf.worker_prefetch_multiplier == 1 and app.conf.task_acks_late
    assert os.environ["GIRDER_WORKER_API_URL"] == "http://girder:8080/api/v1"
    assert worker_entry.load_worker_plugin(app).task_imports() == []


@pytest.mark.parametrize("method,path", [
    ("PUT", "/bids_hive/session/{ses}/processing/mriqc"), ("PUT", "/bids_hive/{ses}/processing/mriqc"),
    ("POST", "/bids_hive/job/{ses}/force_cancelled"), ("POST", "/bids_hive/cleanup_stuck_jobs"),
])
def test_removed_routes_are_gone(server, fsAssetstore, admin, method, path):
    """Le route dei job Celery non esistono piu', nemmeno per un admin."""
    ses, _ = _session(admin)
    resp = server.request(path=path.format(ses=ses["_id"]), method=method, user=admin, exception=True)
    assert resp.status == "400 Bad Request", resp.json
    assert "diadema" not in Folder().load(ses["_id"], force=True)


def test_old_name_alias_is_gone(server, admin):
    resp = server.request(path="/diadema_pipeline/tools", user=admin, isJson=False, exception=True)
    assert not resp.output_status.startswith(b"200"), resp.output_status
    assert server.request(path="/bids_hive/tools", user=admin).status == "200 OK"
