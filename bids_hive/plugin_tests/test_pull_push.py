"""
Test F1.g: worker registrati dall'admin per URL (`diadema.workers`) e consegna push.

Il dispatcher (`pull_jobs.dispatch`) consegna con `POST {url}/jobs` (header del secret) il
QUEUED piu' vecchio compatibile a ogni worker abilitato e libero; 202 = preso, altro o errore
di rete = il job torna QUEUED senza consumare un tentativo e passa al worker successivo.
Un job alla volta per worker: un worker con un RUNNING assegnato non riceve altro.

Solo dati sintetici: nessun dato clinico.
"""

import json

import pytest
import requests

pytestmark = [
    pytest.mark.plugin("jobs"),
    pytest.mark.plugin("worker"),
    pytest.mark.plugin("bids_hive"),
]

from girder.exceptions import ValidationException
from girder.models.setting import Setting

from girder_bids_hive import pull_jobs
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

SECRET = "s" * 40


def _workers(*specs):
    Setting().set(PluginSettings.WORKERS, [
        {"name": n, "url": f"http://{n}:8000", "tools": list(t), "secret": SECRET, **extra}
        for n, t, extra in specs
    ])


class _FakePost:
    """Sostituisce `requests.post`/`requests.get`: risposta per host, registra le chiamate."""

    def __init__(self, codes):
        self.codes, self.calls = codes, []
        self.health = {}  # host -> "idle" (default) | "busy" | "down"
        self.health_calls = []

    def __call__(self, url, data, headers, timeout, allow_redirects=True):
        assert allow_redirects is False
        host = url.split("//")[1].split(":")[0]
        self.calls.append((host, url, json.loads(data), headers))
        code = self.codes.get(host, 202)
        if code == "down":
            raise requests.ConnectionError("down")
        return type("R", (), {"status_code": code})()

    def get(self, url, headers, timeout, allow_redirects=True):
        assert allow_redirects is False and headers == {pull_jobs.SECRET_HEADER: SECRET}
        host = url.split("//")[1].split(":")[0]
        self.health_calls.append(host)
        state = self.health.get(host, "idle")
        if state == "down":
            raise requests.ConnectionError("down")
        body = {"status": state, "tools": ["mriqc"]}
        return type("R", (), {"status_code": 200, "json": lambda self: body})()


@pytest.fixture
def post(monkeypatch):
    fake = _FakePost({})
    monkeypatch.setattr(pull_jobs.requests, "post", fake)
    monkeypatch.setattr(pull_jobs.requests, "get", fake.get)
    return fake


# ── setting ──────────────────────────────────────────────────────────────────


def test_setting_generates_secret_and_normalizes(db):
    Setting().set(PluginSettings.WORKERS, [
        {"name": "mriqc-1", "url": "http://diadema-mriqc-worker:8000/", "tools": ["mriqc", "mriqc"]}
    ])
    (w,) = Setting().get(PluginSettings.WORKERS)
    assert w["url"] == "http://diadema-mriqc-worker:8000"
    assert w["tools"] == ["mriqc"]
    assert w["enabled"] is True
    assert len(w["secret"]) >= 32
    # risalvando il valore letto il secret resta lo stesso
    Setting().set(PluginSettings.WORKERS, [w])
    assert Setting().get(PluginSettings.WORKERS)[0]["secret"] == w["secret"]


@pytest.mark.parametrize("bad", [
    "not-a-list",
    [{"name": "a b", "url": "http://x", "tools": ["mriqc"]}],
    [{"name": "a", "url": "ftp://x", "tools": ["mriqc"]}],
    [{"name": "a", "url": "http://", "tools": ["mriqc"]}],
    [{"name": "a", "url": "http://x", "tools": []}],
    [{"name": "a", "url": "http://x", "tools": ["../x"]}],
    [{"name": "a", "url": "http://x", "tools": ["mriqc"], "secret": "short"}],
    [{"name": "a", "url": "http://x", "tools": ["mriqc"]}, {"name": "a", "url": "http://y", "tools": ["mriqc"]}],
    [{"name": "a", "url": "http://worker.example.org:8000", "tools": ["mriqc"]}],  # http pubblico
    [{"name": "a", "url": "http://8.8.8.8:8000", "tools": ["mriqc"]}],
])
def test_setting_rejects_invalid(db, bad):
    with pytest.raises(ValidationException):
        Setting().set(PluginSettings.WORKERS, bad)


@pytest.mark.parametrize("url", [
    "http://diadema-pull-worker:8000", "http://mriqc.diadema.svc:8000",
    "http://mriqc.diadema.svc.cluster.local", "http://10.8.0.5:8000", "https://worker.example.org",
])
def test_setting_accepts_internal_http_and_any_https(db, url):
    Setting().set(PluginSettings.WORKERS, [{"name": "a", "url": url, "tools": ["mriqc"]}])


def test_settings_endpoint_is_admin_only(server, owner):
    from girder.models.user import User

    plain = User().createUser("plain", "password", "P", "U", "plain@example.com")  # owner e' admin (primo utente)
    resp = server.request(path="/bids_hive/settings", user=plain, exception=True)
    assert resp.status == "403 Forbidden"  # i secret dei worker li vede solo l'admin


def test_settings_endpoint_never_returns_worker_secrets(server, owner, monkeypatch):
    def put(*workers):
        resp = server.request(path="/bids_hive/settings", method="PUT", user=owner, type="application/json",
                              body=json.dumps({"diadema.workers": list(workers)}))
        assert resp.status == "200 OK"
        return {w["name"]: w for w in resp.json["updated"]["diadema.workers"]}

    def stored():
        return {w["name"]: w["secret"] for w in Setting().get(PluginSettings.WORKERS)}

    a = {"name": "a", "url": "http://a:8000", "tools": ["mriqc"]}
    b = {"name": "b", "mode": "pull", "tools": ["mriqc"]}
    c = {"name": "c", "mode": "pull", "tools": ["mriqc"], "secret": "c" * 32}
    out = put(a, b, c)  # nuovi: il secret generato torna solo qui, quello scelto dal client non torna
    assert (out["a"]["secret"], out["b"]["secret"]) == (stored()["a"], stored()["b"])
    assert "secret" not in out["c"] and all(w["hasSecret"] for w in out.values())

    got = server.request(path="/bids_hive/settings", user=owner).json["diadema.workers"]
    assert all(w["hasSecret"] is True and "secret" not in w for w in got)

    before = stored()
    out = put(got[0], {**b, "secret": ""}, c)  # campo assente o vuoto: resta quello salvato
    assert stored() == before and not any("secret" in w for w in out.values())

    # anche GET system/setting del core (admin), con `key` o con `list`; riscrivendolo i secret restano
    cached = Setting().get(PluginSettings.WORKERS)  # come con core.cache.enabled: sempre lo stesso oggetto
    real_get = Setting.get
    monkeypatch.setattr(Setting, "get", lambda self, key, *a, **k: cached if key == PluginSettings.WORKERS
                        else real_get(self, key, *a, **k))
    one = server.request(path="/system/setting", user=owner, params={"key": PluginSettings.WORKERS}).json
    many = server.request(path="/system/setting", user=owner,
                          params={"list": json.dumps([PluginSettings.WORKERS])}).json[PluginSettings.WORKERS]
    assert one == many and all(w["hasSecret"] is True and "secret" not in w for w in one)
    assert all(w["secret"] for w in cached)
    monkeypatch.undo()
    resp = server.request(path="/system/setting", method="PUT", user=owner,
                          params={"key": PluginSettings.WORKERS, "value": json.dumps(one)})
    assert resp.status == "200 OK" and stored() == before

    out = put({**a, "regenerate": True, "secret": before["a"]}, b, c)
    assert out["a"]["secret"] == stored()["a"] != before["a"]
    assert "secret" not in out["b"] and stored()["b"] == before["b"]
    assert "regenerate" not in Setting().get(PluginSettings.WORKERS)[0]

    # stesso nome ma URL o modo diversi: un altro worker, il vecchio secret non lo segue
    before = stored()
    out = put({**a, "url": "http://other:8000"}, {"name": "b", "url": "http://b:8000", "tools": ["mriqc"]}, c)
    assert out["a"]["secret"] == stored()["a"] != before["a"]
    assert out["b"]["secret"] == stored()["b"] != before["b"]


# ── consegna ─────────────────────────────────────────────────────────────────


def test_dispatch_delivers_to_free_worker_with_secret(server, owner, post):
    _workers(("w1", ["mriqc"], {}))
    job = _job(owner)
    pull_jobs.dispatch()

    job = _reload(job)
    assert job["status"] == RUNNING
    assert job["diademaWorker"] == "w1"
    assert job["meta"]["worker"] == "w1"
    host, url, body, headers = post.calls[-1]
    assert url == "http://w1:8000/jobs"
    assert headers[pull_jobs.SECRET_HEADER] == SECRET
    assert body["job"]["_id"] == str(job["_id"])
    assert body["job"]["kwargs"]["tool_id"] == "mriqc"
    assert _token_alive(body["jobToken"])


def test_busy_worker_gets_one_job_at_a_time(server, owner, post):
    _workers(("w1", ["mriqc"], {}))
    first, second = _job(owner, age=10), _job(owner)
    pull_jobs.dispatch()
    pull_jobs.dispatch()
    assert _reload(first)["status"] == RUNNING
    assert _reload(second)["status"] == QUEUED
    assert len(post.calls) == 1


def test_down_or_busy_worker_never_touches_the_job(server, owner, post):
    post.health.update({"w1": "down", "w2": "busy"})
    _workers(("w1", ["mriqc"], {}), ("w2", ["mriqc"], {}))
    job = _job(owner)
    for _ in range(3):  # piu' giri: il job non oscilla RUNNING <-> QUEUED
        pull_jobs.dispatch()
    after = _reload(job)
    assert after["status"] == QUEUED
    assert after["timestamps"] == job["timestamps"]
    assert post.calls == []


def test_no_health_call_without_compatible_queued_job(server, owner, post):
    _workers(("w1", ["mriqc"], {}))
    _job(owner, caps=("freesurfer",))
    pull_jobs.dispatch()
    assert post.health_calls == []


def test_refused_or_unreachable_goes_to_next_worker(server, owner, post):
    post.codes.update({"w1": 409, "w2": "down"})  # idle su /health ma rifiuta o cade alla consegna
    _workers(("w1", ["mriqc"], {}), ("w2", ["mriqc"], {}), ("w3", ["mriqc"], {}))
    job = _job(owner)
    pull_jobs.dispatch()

    job = _reload(job)
    assert job["status"] == RUNNING
    assert job["diademaWorker"] == "w3"
    assert job["diademaAttempts"] == 1  # i rifiuti non consumano tentativi
    assert job["meta"]["worker"] == "w3"
    tokens = {c[0]: c[2] for c in post.calls}
    # i token consegnati a chi ha rifiutato sono revocati
    assert not _token_alive(tokens["w1"]["jobToken"])
    assert not _token_alive(tokens["w2"]["jobToken"])
    assert _token_alive(tokens["w3"]["jobToken"])


def test_no_free_worker_keeps_job_queued(server, owner, post):
    post.codes["w1"] = 409
    _workers(("w1", ["mriqc"], {}))
    job = _job(owner)
    pull_jobs.dispatch()
    job = _reload(job)
    assert job["status"] == QUEUED
    assert job.get("diademaWorker") is None
    assert "worker" not in job["meta"]
    assert job.get("diademaAttempts", 0) == 0


def test_disabled_or_incompatible_worker_is_skipped(server, owner, post):
    _workers(("off", ["mriqc"], {"enabled": False}), ("fs", ["freesurfer"], {}))
    job = _job(owner)
    pull_jobs.dispatch()
    assert _reload(job)["status"] == QUEUED
    assert post.calls == []


def test_finished_job_frees_the_worker(server, owner, post):
    from girder_jobs.models.job import Job

    _workers(("w1", ["mriqc"], {}))
    first, second = _job(owner, age=10), _job(owner)
    pull_jobs.dispatch()
    Job().updateJob(_reload(first), status=3)  # SUCCESS
    pull_jobs.dispatch()
    assert _reload(second)["status"] == RUNNING
    assert _reload(second)["diademaWorker"] == "w1"


# ── pulsante "Test" (admin) ──────────────────────────────────────────────────


class _FakeGet:
    def __init__(self, code=200, body=None, exc=None):
        self.code, self.body, self.exc, self.calls = code, body, exc, []

    def __call__(self, url, headers, timeout, allow_redirects=True):
        assert allow_redirects is False
        self.calls.append((url, headers))
        if self.exc:
            raise self.exc
        body = self.body
        return type("R", (), {"status_code": self.code, "json": lambda self: body})()


@pytest.mark.parametrize("fake,ok,message", [
    (_FakeGet(body={"status": "idle", "tools": ["mriqc"]}), True, "OK"),
    (_FakeGet(body={"status": "idle", "tools": ["lstai"]}), False, "Missing tools on the worker: mriqc"),
    (_FakeGet(code=403), False, "The worker rejected the secret"),
    (_FakeGet(exc=requests.ConnectionError("x")), False, "Unreachable (ConnectionError)"),
])
def test_worker_test_button(server, owner, monkeypatch, fake, ok, message):
    _workers(("w1", ["mriqc"], {}))
    monkeypatch.setattr(pull_jobs.requests, "get", fake)
    resp = server.request(path="/bids_hive/workers/test", method="POST", user=owner,
                          params={"name": "w1"}, exception=True)  # owner e' admin (primo utente)
    assert resp.status == "200 OK"
    assert (resp.json["ok"], resp.json["message"]) == (ok, message)
    assert fake.calls[0] == ("http://w1:8000/health", {pull_jobs.SECRET_HEADER: SECRET})


@pytest.mark.parametrize("disabled,message", [
    ({"freesurfer": "invalid license"}, "Missing tools on the worker: freesurfer (invalid license), lstai"),
    ({"freesurfer": "x" * 500}, f"Missing tools on the worker: freesurfer ({'x' * 200}), lstai"),
    ({"freesurfer": {"a": 1}}, "Missing tools on the worker: freesurfer, lstai"),
    ("freesurfer", "Missing tools on the worker: freesurfer, lstai"),
])
def test_worker_test_button_says_why_a_tool_is_disabled(server, owner, monkeypatch, disabled, message):
    _workers(("w1", ["freesurfer", "lstai"], {}))
    monkeypatch.setattr(pull_jobs.requests, "get",
                        _FakeGet(body={"status": "idle", "tools": [], "disabled": disabled}))
    resp = server.request(path="/bids_hive/workers/test", method="POST", user=owner,
                          params={"name": "w1"}, exception=True)
    assert resp.json["message"] == message


def test_worker_test_button_unknown_and_admin_only(server, owner):
    from girder.models.user import User

    resp = server.request(path="/bids_hive/workers/test", method="POST", user=owner,
                          params={"name": "nope"}, exception=True)
    assert resp.status == "400 Bad Request"
    plain = User().createUser("plain", "password", "P", "U", "plain@example.com")
    resp = server.request(path="/bids_hive/workers/test", method="POST", user=plain,
                          params={"name": "nope"}, exception=True)
    assert resp.status == "403 Forbidden"
