"""
Sicurezza del lancio: un body che la route non legge non deve far partire un job (dryRun ignorato);
risultati di prima delle varianti (derivatives/<tool>/) nel lancio di sessione.

Solo dati sintetici.
"""

import json

import pytest

pytestmark = [
    pytest.mark.plugin("jobs"),
    pytest.mark.plugin("worker"),
    pytest.mark.plugin("bids_hive"),
]

from girder.models.folder import Folder
from girder_jobs.models.job import Job

from .test_manifest_tools import TOOL
from .test_pull_jobs import _worker_api_url  # noqa: F401
from .test_pull_switch import _assetstore, _run, mri_session, outsider, owner  # noqa: F401
from .test_variants import _ok, toy  # noqa: F401

JSON_ERROR = "Request body must be JSON (Content-Type: application/json)"


def _send(server, user, path, body, content_type, method="POST"):
    return server.request(path=path, method=method, user=user, body=body, type=content_type, exception=True)


@pytest.mark.parametrize("content_type", ["application/octet-stream", "application/json", "text/plain",
                                          "application/x-www-form-urlencoded"])
@pytest.mark.parametrize("path", ["session/{}/run/" + TOOL, "dataset/{}/run/mriqc-group",
                                  "session/{}/cancel/" + TOOL])
def test_json_body_on_a_form_route_is_400_and_creates_no_job(toy, server, owner, mri_session, path,
                                                             content_type):
    ses, _ = mri_session
    resp = _send(server, owner, "/bids_hive/" + path.format(ses["_id"]),
                 json.dumps({"dryRun": True, "variant": "mine"}), content_type)
    assert resp.status == "400 Bad Request", resp.json
    assert "request body" in resp.json["message"].lower()
    assert not list(Job().find({}))


def test_form_body_is_still_read(toy, server, owner, mri_session):
    ses, _ = mri_session
    out = _ok(_send(server, owner, f"/bids_hive/session/{ses['_id']}/run/{TOOL}", "dryRun=true&variant=mine",
                    "application/x-www-form-urlencoded; charset=UTF-8"))
    assert out["dryRun"] and out["variant"] == "mine" and not list(Job().find({}))


@pytest.mark.parametrize("content_type,raw", [("application/octet-stream", None), ("text/plain", None),
                                              ("application/x-www-form-urlencoded", None),
                                              ("application/json", "{not json")])
def test_non_json_body_on_a_json_route_is_400(toy, server, owner, mri_session, content_type, raw):
    ses, _ = mri_session
    root = Folder().findOne({"name": "BIDSDataset"})
    body = raw or json.dumps({"rootFolderId": str(root["_id"]), "targets": [{"folderId": str(ses["_id"])}],
                              "dryRun": True})
    resp = _send(server, owner, f"/bids_hive/batch/run/{TOOL}", body, content_type)
    # JSON non valido: lo respinge autoDescribeRoute (dopo l'accesso), con il suo messaggio
    assert resp.status == "400 Bad Request" and (raw or resp.json["message"] == JSON_ERROR), resp.json
    assert not list(Job().find({}))


# ── risultati di prima delle varianti ────────────────────────────────────────


def test_session_completed_before_variants_needs_name_or_replace(toy, server, owner, mri_session):
    ses, _ = mri_session
    cur = Folder().findOne({"name": "BIDSDataset"})
    for name in ("derivatives", TOOL):  # scritta prima delle varianti: senza diademaVariant
        cur = Folder().createFolder(cur, name, creator=owner, reuseExisting=True)
    Folder().update({"_id": ses["_id"]}, {"$set": {f"diadema.{TOOL}.status": "completed"}}, multi=False)

    dry = _ok(_run(server, owner, ses, tool=TOOL, dryRun=True))
    assert dry["existing"] is None and dry["legacy"]["folder"] == f"derivatives/{TOOL}"
    assert set(dry["legacy"]) == {"jobId", "finished", "folder"} and dry["effective"]["level"] == "low"
    assert dry["effective"]["timeout"]
    # nome vuoto, anche con parametri non di default
    assert _ok(_run(server, owner, ses, tool=TOOL, dryRun=True, level="high"))["legacy"]

    resp = _run(server, owner, ses, tool=TOOL, force=True)
    assert resp.status == "409 Conflict" and resp.json["extra"]["code"] == "results_exist", resp.json
    assert f"derivatives/{TOOL}" in resp.json["message"] and "variant name" in resp.json["message"]
    assert not list(Job().find({}))

    assert _ok(_run(server, owner, ses, tool=TOOL, dryRun=True, variant="seed42"))["legacy"] is None
    _ok(_run(server, owner, ses, tool=TOOL, replace=True))


def test_invalid_variant_name_says_what_is_allowed(toy, server, owner, mri_session):
    resp = _run(server, owner, mri_session[0], tool=TOOL, variant="a-b")
    assert resp.json["message"] == (
        "Variant name: 1-32 letters and digits (no - or _: the folder is <tool>-<name>)")
