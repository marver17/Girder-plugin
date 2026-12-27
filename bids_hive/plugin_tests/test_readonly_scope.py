"""Un token di sola lettura (chiave API limitata) legge il plugin ma non lancia nulla."""

import json

import pytest
from girder.models.token import Token

from .test_batch import _make_dataset

pytestmark = pytest.mark.plugin("bids_hive")

READ_ONLY = ["core.data.read", "core.user_info.read"]


def _token(user):
    return Token().createToken(user=user, scope=READ_ONLY)


def test_read_only_token_reads(server, user, fsAssetstore):
    token = _token(user)
    root = _make_dataset(user, subjects=("sub-001",))
    rid = str(root["_id"])
    reads = [
        ("tools", None),
        ("widget_settings", None),
        (f"folder/{rid}/jobs", None),
        (f"session/{rid}/results", None),
        ("batch/targets", {"folderId": rid, "toolId": "mriqc"}),
        ("batch", None),
        ("cohort", None),
        ("cohort/datasets", None),
        ("cohort/saved", None),
        ("qc", None),
    ]
    for path, params in reads:
        resp = server.request(path=f"/bids_hive/{path}", token=token, params=params)
        assert resp.status.startswith("200"), (path, resp.status, resp.json)


def test_read_only_token_cannot_launch_or_administer(server, user, admin, fsAssetstore):
    token = _token(user)
    root = _make_dataset(user, subjects=("sub-001",))
    rid = str(root["_id"])
    posts = [
        (f"session/{rid}/run/mriqc", None),
        ("batch/run/mriqc", {"rootFolderId": rid, "targets": [{"folderId": rid}], "dryRun": True}),
    ]
    for path, body in posts:
        resp = server.request(path=f"/bids_hive/{path}", method="POST", token=token,
                              type="application/json" if body else None,
                              body=json.dumps(body) if body else None)
        assert resp.status[:3] in ("401", "403"), (path, resp.status, resp.json)
    resp = server.request(path="/bids_hive/settings", token=_token(admin))
    assert resp.status[:3] in ("401", "403"), (resp.status, resp.json)


def test_job_read_needs_list_job_scope(server, user, fsAssetstore):
    # GET job/:id e' del core (girder_jobs): con i due scope di lettura e' rifiutato, serve anche jobs.rest.list_job
    from girder_jobs.models.job import Job
    job = Job().createJob(title="t", type="diadema_mriqc", user=user)
    path = f"/job/{job['_id']}"
    resp = server.request(path=path, token=_token(user))
    assert resp.status.startswith(("401", "403")), resp.status
    token = Token().createToken(user=user, scope=READ_ONLY + ["jobs.rest.list_job"])
    resp = server.request(path=path, token=token)
    assert resp.status.startswith("200"), (resp.status, resp.json)
