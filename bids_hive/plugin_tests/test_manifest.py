"""
Test F1.h: manifest dei tool, approvati dall'admin e usati per lanci e interfaccia.

  - il manifest MRIQC del worker (hive-worker/.../mriqc.yaml) e' valido; schema chiuso;
  - l'admin lo approva: Girder lo rilegge dal worker (mai dal browser) e ne salva la copia;
  - GET /tools espone il manifest senza comando a ogni utente autenticato;
  - l'approvazione vale per il contenuto (impronta): un manifest cambiato a pari versione va riapprovato;
  - con un manifest approvato il lancio rispetta modalita' e timeout del manifest; senza, le regole fisse;
  - il dispatcher consegna un tool approvato solo ai worker con la stessa impronta e la mette nei
    kwargs alla consegna (vale anche per i job accodati prima dell'approvazione).
Solo dati sintetici.
"""

import copy
import json
from pathlib import Path

import pytest
import requests
import yaml
from girder.exceptions import ValidationException
from girder.models.setting import Setting
from girder.models.user import User

pytestmark = [
    pytest.mark.plugin("jobs"),
    pytest.mark.plugin("worker"),
    pytest.mark.plugin("bids_hive"),
]

from girder_bids_hive import pull_jobs  # noqa: E402
from girder_bids_hive.manifest import digest, public_view, validate_manifest  # noqa: E402
from girder_bids_hive.settings import PluginSettings  # noqa: E402

from .test_pull_switch import (  # noqa: E402,F401
    _assetstore,
    _only_job,
    _run,
    mri_session,
    owner,
)

MANIFEST = yaml.safe_load(
    (Path(__file__).resolve().parents[2] / "hive-worker/hive_worker/manifests/mriqc.yaml").read_text()
)
SECRET = "k" * 40


class _Worker:
    """`requests.get` finto: /health idle, /manifest con i manifest dati."""

    def __init__(self, manifests):
        self.manifests, self.paths, self.manifest_code = manifests, [], 200

    def __call__(self, url, headers, timeout, allow_redirects=True):
        assert allow_redirects is False and headers == {pull_jobs.SECRET_HEADER: SECRET}
        path = url.split(":8000", 1)[1]
        self.paths.append(path)
        code = 200
        if path == "/health":
            body = {"status": "idle", "tools": ["mriqc"],
                    "manifests": {t: digest(m) for t, m in self.manifests.items()}}
        else:
            body, code = self.manifests, self.manifest_code
        return type("R", (), {"status_code": code, "json": lambda self: body})()


@pytest.fixture
def worker_offers(server, monkeypatch):
    Setting().set(PluginSettings.WORKERS, [
        {"name": "w1", "url": "http://w1:8000", "tools": ["mriqc"], "secret": SECRET}
    ])
    fake = _Worker({"mriqc": copy.deepcopy(MANIFEST)})
    monkeypatch.setattr(pull_jobs.requests, "get", fake)
    return fake


@pytest.fixture
def plain(server, owner):
    return User().createUser("plain", "password", "P", "U", "plain@example.com")


def _approve(server, user, tool="mriqc", name="w1", seen=None):
    """`seen`: impronta mostrata dal Test (default: quella del manifest offerto ora)."""
    if seen is None:
        offered = pull_jobs.requests.get("http://w1:8000/manifest", headers={pull_jobs.SECRET_HEADER: SECRET},
                                         timeout=1, allow_redirects=False).json()
        seen = digest(offered["mriqc"]) if isinstance(offered.get("mriqc"), dict) else "x"
    return server.request(path="/bids_hive/workers/manifest/approve", method="POST", user=user,
                          params={"name": name, "tool": tool, "digest": seen}, exception=True)


# ── schema ───────────────────────────────────────────────────────────────────


def test_mriqc_manifest_is_valid_and_public_view_hides_the_command():
    m = validate_manifest(MANIFEST, "mriqc")
    assert m["version"] == 7 and m["inputs"]["modalities"] == ["T1w", "T2w", "bold", "dwi"]
    assert [w["widget"] for w in m["display"]] == ["metrics", "files"]
    pub = public_view(m)
    assert "command" not in pub and "results" not in pub and "runner" not in pub
    assert pub["params"]["timeout"] == {"type": "integer", "default": 1800, "min": 300, "max": 82800,
                                        "label": "Timeout (seconds)", "hint": MANIFEST["params"]["timeout"]["hint"],
                                        "advanced": True}


def _broken(path, value):
    m = copy.deepcopy(MANIFEST)
    *head, last = path
    target = m
    for k in head:
        target = target[k]
    target[last] = value
    return m


def test_container_limits_are_kept_in_the_normalized_manifest():
    params = validate_manifest(copy.deepcopy(MANIFEST), "mriqc")["params"]
    assert params["nprocs"]["limit"] == "cpus" and params["mem_gb"]["limit"] == "memory_gb"
    assert "limit" not in params["omp_nthreads"]


def test_min_version_is_kept_and_only_when_present():
    assert "min_version" not in validate_manifest(copy.deepcopy(MANIFEST), "mriqc")
    m = validate_manifest(_broken(["min_version"], "26.0"), "mriqc")
    assert m["min_version"] == "26.0" and validate_manifest(m, "mriqc") == m  # il setting si rivalida


@pytest.mark.parametrize("m", [
    _broken(["extra"], 1),
    _broken(["tool"], "other"),
    _broken(["version"], 0),
    _broken(["command"], ["mriqc", "{token}"]),
    _broken(["command"], ["mriqc", "{input_dir"]),
    _broken(["results", "per_input", "derivatives"], ["../../etc/*"]),
    _broken(["params", "threads"], {"type": "integer"}),
    _broken(["params", "timeout", "min"], 99999),
    _broken(["params", "timeout", "max"], 10 ** 12),  # oltre 7 giorni: scadenza non calcolabile
    _broken(["display"], [{"widget": "html", "body": "<script>"}]),
    _broken(["display", 0, "title"], "<img src=x onerror=alert(1)>"),
    _broken(["display", 0, "fields", 0, "format"], "%.2f"),
    _broken(["inputs", "mode"], "regex"),
    _broken(["params", "nprocs", "limit"], "memory_gb"),  # tipo sbagliato per un intero
    _broken(["params", "mem_gb", "limit"], "disk"),
    _broken(["params", "random_seed", "limit"], ["cpus"]),
    _broken(["min_version"], 26.0),
    _broken(["min_version"], "26.x"),
])
def test_invalid_manifests_are_rejected(m):
    with pytest.raises(ValidationException):
        validate_manifest(m, "mriqc")


# ── approvazione ─────────────────────────────────────────────────────────────


def test_test_button_reports_offered_and_approved_versions(server, owner, worker_offers):
    keys = ("version", "digest", "command", "approved", "current")  # il resto sono i dettagli del manifest

    def test():
        offered = server.request(path="/bids_hive/workers/test", method="POST", user=owner,
                                 params={"name": "w1"}, exception=True).json["manifests"]
        return {t: {k: m[k] for k in keys} for t, m in offered.items()}

    seen = digest(MANIFEST)
    common = {"version": 7, "digest": seen, "command": MANIFEST["command"]}
    assert test() == {"mriqc": {**common, "approved": None, "current": False}}
    assert _approve(server, owner, seen=seen).json == {"tool": "mriqc", "version": 7}
    assert test() == {"mriqc": {**common, "approved": 7, "current": True}}
    # stesso numero di versione, comando cambiato: non e' piu' quello approvato
    worker_offers.manifests["mriqc"]["command"].append("--no-datalad-get")
    assert test()["mriqc"]["current"] is False


def test_advanced_only_change_is_offered_as_an_update(server, owner, worker_offers):
    """`advanced` non cambia l'impronta: il Test lo segnala (`refresh`) e la stessa rotta aggiorna il setting."""
    def offer():
        return server.request(path="/bids_hive/workers/test", method="POST", user=owner,
                              params={"name": "w1"}, exception=True).json["manifests"]["mriqc"]

    params = worker_offers.manifests["mriqc"]["params"]
    params["timeout"].pop("advanced", None)
    seen = digest(worker_offers.manifests["mriqc"])
    assert _approve(server, owner, seen=seen).status == "200 OK"
    assert "refresh" not in offer()
    params["timeout"]["advanced"] = True
    out = offer()
    assert (out["current"], out["refresh"], out["digest"]) == (True, True, seen)
    assert _approve(server, owner, seen=seen).status == "200 OK"
    assert Setting().get(PluginSettings.TOOL_MANIFESTS)["mriqc"]["params"]["timeout"]["advanced"] is True
    assert "refresh" not in offer()


def test_approve_refuses_a_manifest_changed_after_the_test(server, owner, worker_offers):
    """Si approva solo il contenuto che l'admin ha visto nel Test (impronta)."""
    seen = digest(MANIFEST)
    worker_offers.manifests["mriqc"]["command"].append("--changed")
    resp = _approve(server, owner, seen=seen)
    assert resp.status == "409 Conflict"
    assert Setting().get(PluginSettings.TOOL_MANIFESTS) == {}


def test_test_button_reports_manifest_error(server, owner, worker_offers):
    worker_offers.manifest_code = 404
    resp = server.request(path="/bids_hive/workers/test", method="POST", user=owner,
                          params={"name": "w1"}, exception=True)
    assert resp.json["ok"] is True and resp.json["manifestError"] == "HTTP 404"


def test_approve_reads_the_manifest_from_the_worker_and_tools_route_serves_it(server, owner, plain,
                                                                               worker_offers):
    assert _approve(server, owner, seen=digest(MANIFEST)).status == "200 OK"
    assert worker_offers.paths == ["/manifest"]
    stored = Setting().get(PluginSettings.TOOL_MANIFESTS)["mriqc"]
    assert stored["command"] == MANIFEST["command"] and stored["digest"] == digest(MANIFEST)
    assert server.request(path="/bids_hive/tools").status == "401 Unauthorized"
    resp = server.request(path="/bids_hive/tools", user=plain)
    assert resp.status == "200 OK"
    assert set(resp.json) == {"mriqc"} and not {"command", "digest", "results"} & set(resp.json["mriqc"])
    assert resp.json["mriqc"]["display"][0]["fields"][0]["key"] == "snr_total"


def test_approve_admin_only_known_tool_and_valid_manifest(server, owner, plain, worker_offers):
    assert _approve(server, plain).status == "403 Forbidden"
    assert _approve(server, owner, tool="lstai").status == "400 Bad Request"
    assert _approve(server, owner, name="nope").status == "400 Bad Request"
    worker_offers.manifests = {"mriqc": _broken(["command"], ["sh", "-c", "{token}"])}
    resp = _approve(server, owner)
    assert resp.status == "400 Bad Request" and "unknown placeholders" in resp.json["message"]
    assert Setting().get(PluginSettings.TOOL_MANIFESTS) == {}


def test_approve_unreachable_worker(server, owner, worker_offers, monkeypatch):
    def down(*a, **k):
        raise requests.ConnectionError("x")

    monkeypatch.setattr(pull_jobs.requests, "get", down)
    resp = _approve(server, owner, seen="x")
    assert resp.status == "400 Bad Request" and resp.json["message"] == "Unreachable (ConnectionError)"


# ── lancio ───────────────────────────────────────────────────────────────────


def test_without_manifest_launch_is_unchanged(server, owner, mri_session):
    folder, _ = mri_session
    assert _run(server, owner, folder, timeout=100).status == "200 OK"
    assert "manifest_digest" not in _only_job()["kwargs"]


def test_approved_manifest_drives_launch(server, owner, mri_session):
    folder, _ = mri_session
    m = _broken(["inputs", "modalities"], ["T1w", "bold"])
    m["params"]["modality"]["values"] = ["T1w", "bold"]
    Setting().set(PluginSettings.TOOL_MANIFESTS, {"mriqc": m})

    assert _run(server, owner, folder, timeout=100).status == "400 Bad Request"  # sotto min 300
    assert _run(server, owner, folder, modality="T2w").status == "400 Bad Request"
    resp = _run(server, owner, folder)
    assert resp.status == "200 OK", resp.json
    kwargs = _only_job()["kwargs"]
    assert kwargs["timeout"] == 1800 and "manifest_digest" not in kwargs  # l'impronta si mette alla consegna
    assert {i["modality"] for i in kwargs["inputs"]} == {"T1w", "bold"}


# ── consegna ─────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("worker_has_approved", [True, False])
def test_dispatch_only_to_workers_with_the_approved_manifest(server, owner, mri_session, worker_offers,
                                                             monkeypatch, worker_has_approved):
    from girder_jobs.constants import JobStatus

    folder, _ = mri_session
    assert _run(server, owner, folder).status == "200 OK"  # accodato prima dell'approvazione
    assert _approve(server, owner).status == "200 OK"
    if not worker_has_approved:
        worker_offers.manifests["mriqc"]["command"].append("--changed")
    sent = []
    monkeypatch.setattr(pull_jobs.requests, "post", lambda url, data, **kw: sent.append(json.loads(data))
                        or type("R", (), {"status_code": 202})())
    pull_jobs.dispatch()
    job = _only_job()
    if worker_has_approved:
        (payload,) = sent
        assert payload["job"]["kwargs"]["manifest_digest"] == digest(MANIFEST)
        assert job["status"] == JobStatus.RUNNING
    else:
        assert sent == [] and job["status"] == JobStatus.QUEUED


def test_advanced_does_not_change_the_digest(server):
    marked = {**MANIFEST, "params": {n: {**p, "advanced": True} for n, p in MANIFEST["params"].items()}}
    assert digest(marked) == digest(MANIFEST)


def test_only_site_admins_see_who_launched_a_job(server, owner):
    from girder_jobs.models.job import Job as Jobs

    owner = dict(owner, admin=False)
    User().update({"_id": owner["_id"]}, {"$set": {"admin": False}})
    boss = User().createUser("boss", "password", "B", "S", "boss@example.com", admin=True)
    job = Jobs().createJob(title="t", type="x", user=owner, public=True)
    plain = server.request(path=f"/job/{job['_id']}", user=owner)
    assert plain.status == "200 OK" and "userId" not in plain.json
    assert server.request(path=f"/job/{job['_id']}", user=boss).json["userId"] == str(owner["_id"])
