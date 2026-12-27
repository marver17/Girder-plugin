"""
Test F1.i: worker remoti che chiedono il lavoro (`mode: pull` in `diadema.workers`).

POST /bids_hive/workers/claim  (header X-Diadema-Worker-Secret, corpo JSON {version, tools, manifests})
    -> {"job": null} oppure lo stesso payload della consegna push.
GET  /bids_hive/workers/queue  -> {"queued": n}

Solo dati sintetici.
"""

import json

import pytest

pytestmark = [
    pytest.mark.plugin("jobs"),
    pytest.mark.plugin("worker"),
    pytest.mark.plugin("bids_hive"),
]

from girder.exceptions import ValidationException
from girder import events
from girder.models.setting import Setting

from girder_bids_hive import pull_jobs
from girder_bids_hive.manifest import digest
from girder_bids_hive.settings import PluginSettings

from .test_pull_jobs import (  # noqa: F401  (fixture)
    QUEUED,
    RUNNING,
    _job,
    _reload,
    _token_alive,
    _worker_api_url,
    owner,
)

SECRET = "p" * 40
OTHER = "q" * 40


def _pull(name="remote", tools=("mriqc",), secret=SECRET, **extra):
    return {"name": name, "mode": "pull", "tools": list(tools), "secret": secret, **extra}


def _set(*workers):
    Setting().set(PluginSettings.WORKERS, list(workers))


def _claim(server, secret=SECRET, body=None, **kw):
    headers = [(pull_jobs.SECRET_HEADER, secret)] if secret is not None else []
    body = {"version": "0.1.0", "tools": ["mriqc"], "manifests": {}} if body is None else body
    return server.request(
        path="/bids_hive/workers/claim", method="POST", body=json.dumps(body),
        type="application/json", additionalHeaders=headers, **kw)


def _queue(server, secret=SECRET, **kw):
    headers = [(pull_jobs.SECRET_HEADER, secret)] if secret is not None else []
    return server.request(path="/bids_hive/workers/queue", additionalHeaders=headers, **kw)


def _manifest(version="1"):
    """Manifest sintetico nella forma offerta dal worker; la validazione completa e' in test_manifest."""
    return {"id": "mriqc", "version": version}


def _approve_raw(manifest):
    """Scrive l'approvazione senza passare dal validatore (qui conta solo l'impronta)."""
    Setting().collection.update_one(
        {"key": PluginSettings.TOOL_MANIFESTS},
        {"$set": {"value": {"mriqc": {**manifest, "digest": digest(manifest)}}}}, upsert=True)


# ── setting ──────────────────────────────────────────────────────────────────


def test_setting_pull_needs_no_url_and_generates_secret(db):
    _set({"name": "r", "mode": "pull", "url": "http://ignored.example.org", "tools": ["mriqc"]})
    (w,) = Setting().get(PluginSettings.WORKERS)
    assert w["mode"] == "pull" and w["url"] == "" and len(w["secret"]) >= 32


def test_setting_default_mode_is_push(db):
    _set({"name": "r", "url": "http://r:8000", "tools": ["mriqc"]})
    assert Setting().get(PluginSettings.WORKERS)[0]["mode"] == "push"


@pytest.mark.parametrize("workers", [
    [{"name": "r", "mode": "both", "url": "http://r:8000", "tools": ["mriqc"]}],
    [_pull("a"), _pull("b")],  # il secret identifica il worker: deve essere unico
    [_pull("a"), {"name": "b", "url": "http://b:8000", "tools": ["mriqc"], "secret": SECRET}],
    [{"name": "r", "url": "http://[2600::1]:8000", "tools": ["mriqc"]}],  # IPv6 pubblico in chiaro
])
def test_setting_rejects(db, workers):
    with pytest.raises(ValidationException):
        _set(*workers)


# ── autenticazione ───────────────────────────────────────────────────────────


@pytest.mark.parametrize("secret", [None, "", OTHER])
def test_wrong_or_missing_secret_is_401_and_touches_nothing(server, owner, secret):
    _set(_pull())
    job = _job(owner)
    assert _claim(server, secret).output_status.startswith(b"401")
    assert _queue(server, secret).output_status.startswith(b"401")
    assert _reload(job)["status"] == QUEUED


def test_admin_login_is_not_a_worker_secret(server, admin, owner):
    _set(_pull())
    assert _claim(server, None, user=admin).output_status.startswith(b"401")


@pytest.mark.parametrize("revoked", [
    [],  # rimosso
    [_pull(enabled=False)],
    [_pull(secret=OTHER)],  # secret rigenerato
    [{"name": "remote", "url": "http://r:8000", "tools": ["mriqc"], "secret": SECRET}],  # tornato push
])
def test_revoked_worker_is_401(server, owner, revoked):
    _set(_pull())
    job = _job(owner)
    _set(*revoked)
    assert _claim(server).output_status.startswith(b"401")
    assert _reload(job)["status"] == QUEUED


# ── claim e coda ─────────────────────────────────────────────────────────────


def test_claim_returns_job_and_tokens(server, owner):
    _set(_pull())
    job = _job(owner)
    resp = _claim(server)
    assert resp.output_status.startswith(b"200"), resp.json
    assert resp.json["job"]["_id"] == str(job["_id"])
    assert _token_alive(resp.json["jobToken"])
    doc = _reload(job)
    assert doc["status"] == RUNNING and doc["diademaWorker"] == "remote" and doc["diademaLeaseUntil"]
    assert _claim(server).json == {"job": None}


def test_claim_only_tools_of_that_worker_and_offered(server, owner):
    _set(_pull(tools=["mriqc", "lstai"]), _pull("fs", ["freesurfer"], OTHER))
    other = _job(owner, caps=["freesurfer"])
    lst = _job(owner, caps=["lstai"])
    body = {"tools": ["mriqc", "freesurfer"], "manifests": {}}  # dichiara piu' di quanto gli spetta
    assert _claim(server, body=body).json == {"job": None}
    assert _reload(other)["status"] == QUEUED and _reload(lst)["status"] == QUEUED
    assert _claim(server, OTHER, body={"tools": ["freesurfer"]}).json["job"]["_id"] == str(other["_id"])


def test_one_secret_serves_several_pods(server, owner):
    _set(_pull())
    _job(owner, age=100), _job(owner, age=10)
    first, second = _claim(server).json, _claim(server).json
    assert first["job"]["_id"] != second["job"]["_id"]


@pytest.mark.parametrize("offered", [{}, {"mriqc": _manifest("2")}])
def test_approved_manifest_must_match(server, owner, offered):
    _set(_pull())
    _approve_raw(_manifest("1"))
    job = _job(owner)
    assert _claim(server, body={"tools": ["mriqc"], "manifests": offered}).json == {"job": None}
    assert _reload(job)["status"] == QUEUED
    assert "differs from the approved one" in _reload(job)["progress"]["message"]  # il motivo dell'attesa (#70)
    # salvare i manifest toglie il messaggio: il dispatcher lo riscrive se resta
    events.trigger("model.setting.save.after", {"key": PluginSettings.TOOL_MANIFESTS, "value": {}})
    assert _reload(job)["progress"]["message"] == ""


def test_matching_manifest_gets_digest_in_kwargs(server, owner):
    _set(_pull())
    _approve_raw(_manifest())
    _job(owner)
    resp = _claim(server, body={"tools": ["mriqc"], "manifests": {"mriqc": _manifest()}})
    assert resp.json["job"]["kwargs"]["manifest_digest"] == digest(_manifest())


@pytest.mark.parametrize("body", [[], {"tools": "mriqc"}, {"tools": ["mriqc"], "manifests": []}])
def test_claim_invalid_body_is_400(server, owner, body):
    _set(_pull())
    job = _job(owner)
    assert _claim(server, body=body).output_status.startswith(b"400")
    assert _reload(job)["status"] == QUEUED


def test_queue_counts_compatible_queued_jobs(server, owner):
    _set(_pull())
    _job(owner), _job(owner), _job(owner, caps=["freesurfer"])
    assert _queue(server).json == {"queued": 2}
    _claim(server)
    assert _queue(server).json == {"queued": 1}


# ── dispatcher ───────────────────────────────────────────────────────────────


def test_dispatcher_ignores_pull_workers(server, owner, monkeypatch):
    def boom(*a, **k):
        raise AssertionError("il dispatcher non deve chiamare un worker pull")

    monkeypatch.setattr(pull_jobs.requests, "get", boom)
    monkeypatch.setattr(pull_jobs.requests, "post", boom)
    _set(_pull())
    job = _job(owner)
    pull_jobs.dispatch()
    assert _reload(job)["status"] == QUEUED


# ── pagina admin: ultimo contatto e approvazione ─────────────────────────────


def _status(server, admin):
    return server.request(path="/bids_hive/workers/test", method="POST", user=admin,
                          params={"name": "remote"}).json


def test_status_shows_last_contact(server, admin, owner):
    _set(_pull())
    assert _status(server, admin) == {"ok": False, "message": "The worker has never contacted Girder"}
    _queue(server)  # KEDA che interroga la coda non e' il worker
    assert not _status(server, admin)["ok"]
    _claim(server, body={"version": "0.1.0", "tools": ["mriqc"], "manifests": {"mriqc": _manifest()}})
    out = _status(server, admin)
    assert out["ok"] and out["version"] == "0.1.0" and out["lastContact"] and out["tools"] == ["mriqc"]
    assert out["manifests"]["mriqc"]["digest"] == digest(_manifest())
    _set(_pull(secret=OTHER))  # secret rigenerato: il contatto vecchio non vale piu'
    assert not _status(server, admin)["ok"]


def test_status_drops_a_command_that_is_not_a_list(server, admin, owner):
    _set(_pull())
    _claim(server, body={"version": "0.1.0", "tools": ["mriqc"], "manifests": {"mriqc": {**_manifest(), "command": "x"}}})
    assert _status(server, admin)["manifests"]["mriqc"]["command"] is None


def test_approve_uses_last_contact(server, admin, owner):
    from .test_manifest import MANIFEST as manifest
    _set(_pull())
    params = {"name": "remote", "tool": "mriqc", "digest": digest(manifest)}
    approve = lambda: server.request(  # noqa: E731
        path="/bids_hive/workers/manifest/approve", method="POST", user=admin, params=params)
    assert approve().output_status.startswith(b"400")  # mai contattato
    _claim(server, body={"tools": ["mriqc"], "manifests": {"mriqc": manifest}})
    resp = approve()
    assert resp.output_status.startswith(b"200"), resp.json
    assert Setting().get(PluginSettings.TOOL_MANIFESTS)["mriqc"]["digest"] == digest(manifest)
