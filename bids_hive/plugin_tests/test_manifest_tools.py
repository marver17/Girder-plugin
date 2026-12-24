"""
Tool di sessione descritti solo dal manifest: un manifest approvato con inputs.mode all_matching rende
il tool lanciabile (sessione e batch) senza voci in `_TOOL_CONFIG`; parametri a tipi chiusi.

Solo dati sintetici.
"""

import copy

import pytest

pytestmark = [
    pytest.mark.plugin("jobs"),
    pytest.mark.plugin("worker"),
    pytest.mark.plugin("bids_hive"),
]

from girder.constants import AccessType
from girder.exceptions import ValidationException
from girder.models.folder import Folder
from girder.models.item import Item
from girder.models.setting import Setting
from girder_jobs.constants import JobStatus
from girder_jobs.models.job import Job

from girder_bids_hive import rest
from girder_bids_hive.manifest import validate_manifest
from girder_bids_hive.settings import PluginSettings

from .test_pull_jobs import _claim, _worker_api_url, outsider  # noqa: F401
from .test_pull_results import _results, _state  # noqa: F401
from .test_pull_switch import (  # noqa: F401
    _assetstore,
    _make_session,
    _only_job,
    _run,
    mri_session,
    no_dispatch,
    owner,
)

TOOL = "toy-tool"
TOY = {
    "tool": TOOL, "version": 1, "name": "Toy", "title": "Toy Tool",
    "inputs": {"mode": "all_matching", "modalities": ["T1w", "FLAIR"], "layout": "bids"},
    "params": {
        "timeout": {"type": "integer", "default": 600, "min": 60, "max": 900, "label": "Timeout"},
        "level": {"type": "enum", "values": ["low", "high"], "default": "low", "label": "Level"},
        "n_iter": {"type": "integer", "default": 3, "min": 1, "max": 10, "label": "Iterations"},
        "ratio": {"type": "float", "default": 0.5, "min": 0, "max": 1, "label": "Ratio"},
        "verbose": {"type": "boolean", "default": False, "label": "Verbose"},
    },
    "command": ["toy", "{input_dir}", "{output_dir}", "--level={level}", "{n_iter}", "{ratio}", "{verbose}"],
    "results": {"per_input": {"derivatives": ["**/{stem}.json"]}},
}
DEFAULTS = {"level": "low", "n_iter": 3, "ratio": 0.5, "verbose": False}


@pytest.fixture
def toy(server):
    Setting().set(PluginSettings.TOOL_MANIFESTS, {TOOL: copy.deepcopy(TOY)})


def _sess(folder):
    return (Folder().load(folder["_id"], force=True).get("diadema") or {}).get(TOOL) or {}


def _item_status(item):
    return ((Item().load(item["_id"], force=True).get("diadema") or {}).get(TOOL) or {}).get("status")


def _param(**change):
    m = copy.deepcopy(TOY)
    m["params"].update(change)
    return m


# ── schema ───────────────────────────────────────────────────────────────────


def test_generic_params_are_normalized_and_revalidate():
    once = validate_manifest(copy.deepcopy(TOY), TOOL)
    assert set(once["params"]) == set(TOY["params"])
    assert validate_manifest(copy.deepcopy(once), TOOL) == once


def _spec(**over):
    return {"type": "integer", "default": 1, "min": 0, "max": 2, "label": "x", **over}


@pytest.mark.parametrize("m", [
    _param(x={"type": "string", "default": "a", "label": "x"}),
    _param(x=_spec(regex=".*")),
    _param(x=_spec(default=5)),
    _param(x=_spec(max=None)),
    _param(x=_spec(max=float("inf"))),
    _param(x=_spec(default=1.5)),
    _param(x={"type": "enum", "values": ["--rm"], "default": "--rm", "label": "x"}),
    _param(x={"type": "enum", "values": ["a b"], "default": "a b", "label": "x"}),
    _param(x={"type": "enum", "values": ["a"], "label": "x"}),
    _param(x={"type": "boolean", "default": "yes", "label": "x"}),
    _param(force=_spec()),
    _param(participant=_spec()),
    _param(**{"Bad-Name": _spec()}),
    {**TOY, "command": ["sh", "-c", "toy {level}"]},
    {**TOY, "command": ["toy", "{level}{n_iter}"]},
    {**TOY, "command": ["toy", "{level!r}"]},
    {**TOY, "command": ["toy", "{level:>99999999}"]},
    {**TOY, "version_command": ["toy", "{level}"]},
    {**TOY, "results": {"per_input": {"derivatives": ["{level}.json"]}}},
])
def test_invalid_generic_params_are_rejected(m):
    with pytest.raises(ValidationException):
        validate_manifest(copy.deepcopy(m), TOOL)


# ── lancio di sessione ───────────────────────────────────────────────────────


def test_session_run_with_defaults(toy, server, owner, mri_session, no_dispatch):
    ses, files = mri_session
    resp = _run(server, owner, ses, tool=TOOL)
    assert resp.status == "200 OK", resp.json
    job = _only_job()
    assert job["tool"] == TOOL and job["diademaCaps"] == [TOOL] and job["type"] == f"bids_hive.{TOOL}"
    assert job["handler"] == "diadema_pull" and job["title"].startswith("Toy Tool")
    kwargs = job["kwargs"]
    assert kwargs["tool_id"] == TOOL and kwargs["timeout"] == 600 and kwargs["params"] == DEFAULTS
    assert sorted(i["modality"] for i in kwargs["inputs"]) == ["FLAIR", "T1w"]
    assert _sess(ses)["status"] == "queued"
    assert _item_status(files["T1w"][0]) == "queued"
    assert _item_status(files["T2w"][0]) is None
    assert no_dispatch == []


def test_session_run_with_values(toy, server, owner, mri_session, no_dispatch):
    ses, _ = mri_session
    resp = _run(server, owner, ses, tool=TOOL, level="high", n_iter=10, ratio=0.25, verbose=True,
                modality="FLAIR", timeout=900)
    # la route non dichiara `modality` del manifest: il toy non ha il parametro modality
    assert resp.status == "400 Bad Request" and "modality" in resp.json["message"]
    resp = _run(server, owner, ses, tool=TOOL, level="high", n_iter=10, ratio=0.25, verbose=True, timeout=900)
    assert resp.status == "200 OK", resp.json
    kwargs = _only_job()["kwargs"]
    assert kwargs["params"] == {"level": "high", "n_iter": 10, "ratio": 0.25, "verbose": True}
    assert kwargs["timeout"] == 900


@pytest.mark.parametrize("name,value", [
    ("level", "medium"), ("level", "low; rm -rf /"), ("n_iter", "0"), ("n_iter", "11"),
    ("n_iter", "2.5"), ("n_iter", "x"), ("ratio", "nan"), ("ratio", "1.5"), ("verbose", "maybe"),
    ("timeout", "901"),
])
def test_session_run_rejects_bad_values(toy, server, owner, mri_session, name, value):
    ses, _ = mri_session
    before = _state()
    resp = _run(server, owner, ses, tool=TOOL, **{name: value})
    assert resp.status == "400 Bad Request" and name in resp.json["message"]
    assert _state() == before and not list(Job().find({}))


def test_unapproved_or_dataset_tool_is_rejected(server, owner, mri_session):
    ses, _ = mri_session
    assert _run(server, owner, ses, tool=TOOL).status == "400 Bad Request"
    dataset = {**TOY, "inputs": {"mode": "dataset", "layout": "bids"}, "params": {},
               "command": ["toy", "{input_dir}"], "results": {"dataset": {"report": "r.json"}}}
    Setting().set(PluginSettings.TOOL_MANIFESTS, {TOOL: dataset})
    resp = _run(server, owner, ses, tool=TOOL)
    assert resp.status == "400 Bad Request" and "Unsupported tool" in resp.json["message"]
    assert not list(Job().find({}))


def test_permissions(toy, server, owner, outsider, mri_session):
    ses, _ = mri_session
    assert _run(server, outsider, ses, tool=TOOL).status == "403 Forbidden"
    Folder().setUserAccess(Folder().load(ses["_id"], force=True), outsider, AccessType.WRITE, save=True)
    Setting().set(PluginSettings.LAUNCH_USERS, [str(owner["_id"])])
    assert _run(server, outsider, ses, tool=TOOL).status == "403 Forbidden"
    assert not list(Job().find({}))


def test_processing_is_written_only_by_the_server(toy, server, owner, mri_session):
    ses, files = mri_session
    for path in (f"/bids_hive/session/{ses['_id']}/processing/{TOOL}",
                 f"/bids_hive/{files['T1w'][0]['_id']}/processing/{TOOL}"):
        resp = server.request(path=path, method="PUT", user=owner, body='{"status": "completed"}',
                              type="application/json", exception=True)
        assert resp.status == "403 Forbidden", resp.json


# ── stato, risultati, cancel ─────────────────────────────────────────────────


def test_state_propagation_and_results(toy, server, owner, mri_session):
    ses, files = mri_session
    assert _run(server, owner, ses, tool=TOOL).status == "200 OK"
    claimed = _claim(server, "w1", caps=(TOOL,)).json
    assert _sess(ses)["status"] == "running"
    assert _item_status(files["T1w"][0]) == "running"
    item_id = str(files["T1w"][0]["_id"])
    resp = _results(server, claimed["job"]["_id"], _load_token(claimed["jobToken"]),
                    {"results": {"ok": 1}, "items": {item_id: {"ok": 1}}})
    assert resp.status == "200 OK", resp.json
    assert _sess(ses)["status"] == "completed"
    assert _item_status(files["T1w"][0]) == "completed"
    assert _item_status(files["FLAIR"][0]) is None


def _load_token(token_id):
    from girder.models.token import Token

    return Token().load(token_id, force=True, objectId=False)


def test_cancel(toy, server, owner, mri_session):
    ses, files = mri_session
    assert _run(server, owner, ses, tool=TOOL).status == "200 OK"
    resp = server.request(path=f"/bids_hive/session/{ses['_id']}/cancel/{TOOL}", method="POST", user=owner)
    assert resp.status == "200 OK", resp.json
    assert Job().load(resp.json["job_id"], force=True)["status"] == JobStatus.CANCELED
    assert _sess(ses)["status"] == "cancelled"
    assert _item_status(files["T1w"][0]) == "cancelled"
    resp = server.request(path=f"/bids_hive/session/{ses['_id']}/reset/{TOOL}", method="POST", user=owner)
    assert resp.status == "200 OK" and _item_status(files["T1w"][0]) is None


# ── batch e /tools ───────────────────────────────────────────────────────────


def _batch(server, user, root, ses, **params):
    return server.request(
        path=f"/bids_hive/batch/run/{TOOL}", method="POST", user=user, type="application/json",
        body=__import__("json").dumps({"rootFolderId": str(root), "targets": [{"folderId": str(ses["_id"])}],
                                      "params": params}), exception=True)


def test_batch(toy, server, owner, mri_session):
    ses, _ = mri_session
    root = Folder().findOne({"name": "BIDSDataset"})["_id"]
    targets = server.request(path="/bids_hive/batch/targets", user=owner,
                             params={"folderId": str(root), "toolId": TOOL})
    assert targets.status == "200 OK" and len(targets.json["targets"]) == 1

    resp = _batch(server, owner, root, ses, n_iter=99)
    assert resp.status == "400 Bad Request" and "n_iter" in resp.json["message"]
    assert not list(Job().find({}))

    resp = _batch(server, owner, root, ses, n_iter=2, verbose=True, level="high")
    assert resp.status == "200 OK" and resp.json["queued"] == 1, resp.json
    kwargs = _only_job()["kwargs"]
    assert kwargs["params"] == {"level": "high", "n_iter": 2, "ratio": 0.5, "verbose": True}
    assert kwargs["timeout"] == 600 and kwargs["tool_id"] == TOOL

    batch_id = resp.json["batch_id"]
    status = server.request(path=f"/bids_hive/batch/{batch_id}/status", user=owner)
    assert status.json["targets"][0]["status"] == "queued"
    cancelled = server.request(path=f"/bids_hive/batch/{batch_id}/cancel", method="POST", user=owner)
    assert cancelled.json["cancelled"] == 1 and _sess(ses)["status"] == "cancelled"


def test_tools_route_reports_the_level(toy, server, owner):
    resp = server.request(path="/bids_hive/tools", user=owner)
    assert resp.json[TOOL]["level"] == "session" and "command" not in resp.json[TOOL]
    dataset = {**TOY, "inputs": {"mode": "dataset", "layout": "bids"}, "params": {},
               "command": ["toy", "{input_dir}"], "results": {"dataset": {"report": "r.json"}}}
    Setting().set(PluginSettings.TOOL_MANIFESTS, {TOOL: dataset})
    assert server.request(path="/bids_hive/tools", user=owner).json[TOOL]["level"] == "dataset"


# ── manifest revocato, limiti, permessi ──────────────────────────────────────


@pytest.mark.parametrize("action", ["cancel", "reset"])
def test_cancel_and_reset_survive_a_revoked_manifest(toy, server, owner, mri_session, action):
    ses, files = mri_session
    job_id = _run(server, owner, ses, tool=TOOL).json["job_id"]
    Setting().set(PluginSettings.TOOL_MANIFESTS, {})
    resp = server.request(path=f"/bids_hive/session/{ses['_id']}/{action}/{TOOL}", method="POST", user=owner,
                          exception=True)
    assert resp.status == "200 OK", resp.json
    assert Job().load(job_id, force=True)["status"] == JobStatus.CANCELED
    assert _sess(ses)["status"] == "cancelled"
    assert _item_status(files["T1w"][0]) == ("cancelled" if action == "cancel" else None)
    # il lancio resta vincolato al manifest approvato
    assert _run(server, owner, ses, tool=TOOL).status == "400 Bad Request"


@pytest.mark.parametrize("action", ["cancel", "reset"])
def test_cancel_and_reset_reject_a_tool_never_run(server, owner, mri_session, action):
    ses, _ = mri_session
    resp = server.request(path=f"/bids_hive/session/{ses['_id']}/{action}/{TOOL}", method="POST", user=owner,
                          exception=True)
    assert resp.status == "400 Bad Request" and "Unsupported tool" in resp.json["message"]


@pytest.mark.parametrize("command,ok", [
    (["toy", "{x}"], False),
    (["toy", "--x={x}"], True),
])
def test_negative_numbers_only_after_an_option(command, ok):
    m = _param(x=_spec(min=-5))
    m["command"] = command
    if ok:
        validate_manifest(m, TOOL)
    else:
        with pytest.raises(ValidationException):
            validate_manifest(m, TOOL)


def test_generic_params_are_not_checked_for_celery_tools(server, owner, mri_session, no_dispatch, monkeypatch):
    """Ripiego Celery di mriqc (`pull: False`): il manifest approvato non tocca il suo lancio."""
    ses, _ = mri_session
    monkeypatch.setitem(rest._TOOL_CONFIG, "mriqc", {**rest._TOOL_CONFIG["mriqc"], "pull": False})
    Setting().set(PluginSettings.TOOL_MANIFESTS, {"mriqc": {**copy.deepcopy(TOY), "tool": "mriqc"}})
    resp = _run(server, owner, ses, tool="mriqc", n_iter="99")
    assert resp.status == "200 OK", resp.json


def test_launch_users_applies_to_manifest_tools(toy, server, owner, outsider, mri_session):
    ses, _ = mri_session
    Folder().setUserAccess(Folder().load(ses["_id"], force=True), outsider, AccessType.WRITE, save=True)
    root = Folder().findOne({"name": "BIDSDataset"})["_id"]
    Folder().setUserAccess(Folder().load(root, force=True), outsider, AccessType.WRITE, save=True)
    Setting().set(PluginSettings.LAUNCH_USERS, [str(owner["_id"])])
    resp = _run(server, outsider, ses, tool=TOOL)
    assert resp.status == "403 Forbidden" and "enabled" in resp.json["message"]
    assert _batch(server, outsider, root, ses).status == "403 Forbidden"
    assert not list(Job().find({}))


def test_session_cancel_ignores_states_outside_sessions(server, owner, mri_session):
    """Lo stato di un tool dataset su una cartella qualsiasi non apre le route di sessione."""
    root = Folder().findOne({"name": "BIDSDataset"})
    Folder().update({"_id": root["_id"]}, {"$set": {f"diadema.{TOOL}": {"status": "queued"}}}, multi=False)
    for action in ("cancel", "reset"):
        resp = server.request(path=f"/bids_hive/session/{root['_id']}/{action}/{TOOL}", method="POST",
                              user=owner, exception=True)
        assert resp.status == "400 Bad Request" and "Unsupported tool" in resp.json["message"]
