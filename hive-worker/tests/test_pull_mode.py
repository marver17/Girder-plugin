"""Worker in modo pull (F1.i): chiede il lavoro a Girder, nessuna porta in ascolto."""

import json
import os
import signal
import time
from pathlib import Path

import pytest
import responses
from conftest import API as GIRDER_API

import hive_worker
from hive_worker import runner

API = "https://girder.test/api/v1"
CLAIM = API + "/bids_hive/workers/claim"
SECRET = "w" * 40


def _claim_payload(job_id="j1"):
    return {"job": {"_id": job_id, "kwargs": {"tool_id": "toy"}}, "jobToken": "jt",
            "leaseSeconds": 300}


class Clock:
    def __init__(self):
        self.now, self.sleeps = 0.0, []

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds


@pytest.fixture
def clock(monkeypatch):
    c = Clock()
    monkeypatch.setattr(hive_worker.time, "monotonic", lambda: c.now)
    monkeypatch.setattr(hive_worker.time, "sleep", c.sleep)
    monkeypatch.setattr(hive_worker.random, "uniform", lambda a, b: 1.0)
    monkeypatch.setitem(hive_worker.TASKS, "toy", lambda ctx, params: None)
    return c


def _replies(rsps, *replies):
    for r in replies:
        kw = {"status": r} if isinstance(r, int) else {"json": r}
        rsps.add(responses.POST, CLAIM, **kw)


@responses.activate
def test_claims_runs_and_stops_at_max_jobs(clock):
    _replies(responses, {"job": None}, _claim_payload("j1"), _claim_payload("j2"))
    handled = []
    assert hive_worker.poll(API, SECRET, max_jobs=2, handle=lambda url, c: handled.append(c["job"]["_id"])) == 0
    assert handled == ["j1", "j2"]
    req = responses.calls[0].request
    assert req.headers["X-Diadema-Worker-Secret"] == SECRET and SECRET not in req.url
    body = json.loads(req.body)
    assert "toy" in body["tools"] and body["version"]
    assert set(body["manifests"]) == set(body["tools"]) & set(runner.MANIFESTS)


def test_push_sigterm_releases_the_job_and_removes_the_images(girder, env, tmp_path, registry):
    """SIGTERM in modo push a job in corso: cartella cancellata e job restituito, come in pull; all'avvio
    spariscono i residui di un processo ucciso."""
    env.setattr(hive_worker.tempfile, "tempdir", str(tmp_path))
    (tmp_path / "diadema-old").mkdir()
    (tmp_path / "other").mkdir()
    env.delenv("WORKER_MODE", raising=False)
    girder.add_job("j1", "fake")
    claim, seen = girder.queue.pop(0), []

    def run(ctx, params):
        seen.append(Path(ctx.tmpdir))
        (seen[0] / "x.nii.gz").write_bytes(b"0")
        os.kill(os.getpid(), signal.SIGTERM)
        time.sleep(5)

    class Server:  # consegna un job dal suo thread, come `POST /jobs`
        server_address = ("", 0)

        def __init__(self, handle):
            self.serve_forever = lambda: handle(GIRDER_API, claim)

    registry["fake"] = run
    env.setattr(hive_worker, "make_server", lambda *a, handle, **k: Server(handle))
    previous = signal.getsignal(signal.SIGTERM)
    try:
        with pytest.raises(SystemExit):
            hive_worker.main()
    finally:
        signal.signal(signal.SIGTERM, previous)
    assert seen and not seen[0].exists()
    assert [r["job"] for r in girder.releases] == ["j1"] and girder.final_statuses("j1") == []
    assert not (tmp_path / "diadema-old").exists() and (tmp_path / "other").exists()


@responses.activate
def test_ready_file_appears_only_after_a_claim(clock, tmp_path):
    ready = tmp_path / "claimed"
    seen = []
    _replies(responses, {"job": None}, _claim_payload("j1"))
    hive_worker.poll(API, SECRET, max_jobs=1, ready_file=str(ready),
                     handle=lambda url, c: seen.append(ready.exists()))
    assert seen == [True] and not ready.exists()  # tolto dopo il job: tra un job e l'altro il pod e' in attesa


@responses.activate
def test_unwritable_ready_file_does_not_lose_the_job(clock, tmp_path):
    seen = []
    _replies(responses, _claim_payload("j1"))
    hive_worker.poll(API, SECRET, max_jobs=1, ready_file=str(tmp_path / "missing" / "claimed"),
                     handle=lambda url, c: seen.append(c["job"]["_id"] if isinstance(c.get("job"), dict) else 1))
    assert len(seen) == 1


@responses.activate
def test_backoff_grows_and_max_idle_exits(clock):
    _replies(responses, {"job": None})
    assert hive_worker.poll(API, SECRET, max_idle=100) == 0
    assert clock.sleeps[:6] == [2, 4, 8, 16, 30, 30]
    assert sum(clock.sleeps) >= 100


@responses.activate
def test_errors_do_not_stop_the_loop_and_exit_1_if_girder_never_answered(clock):
    _replies(responses, 401, 500)
    assert hive_worker.poll(API, SECRET, max_idle=20) == 1
    assert len(responses.calls) > 2


@responses.activate
def test_redirect_is_not_followed(clock):
    responses.add(responses.POST, CLAIM, status=307, headers={"Location": "https://evil.example.org/x"})
    assert hive_worker.poll(API, SECRET, max_idle=1) == 1
    assert all("evil" not in c.request.url for c in responses.calls)


@responses.activate
def test_cancelled_job_counts_and_sends_no_status(clock, monkeypatch):
    """Job token revocato durante l'esecuzione: nessun PUT di stato, il worker esce pulito."""

    def run(ctx, params):
        ctx.progress(1, 2, "x")

    monkeypatch.setitem(hive_worker.TASKS, "toy", run)
    _replies(responses, _claim_payload())
    responses.add(responses.PUT, API + "/job/j1", status=401, json={"message": "no"})
    assert hive_worker.poll(API, SECRET, max_jobs=1) == 0
    assert not any("status" in (c.request.body or "") for c in responses.calls[1:])


@pytest.mark.parametrize("url,ok", [
    ("https://girder.example.org/api/v1", True), ("http://girder:8080/api/v1", True),
    ("http://10.0.0.1/api/v1", True), ("http://girder.example.org/api/v1", False),
    ("http://[2600::1]/api/v1", False), ("ftp://girder/api/v1", False),
    ("http://[2002:808:808::1]/api/v1", False), ("http://[2001:0:1::1]/api/v1", False), ("http://[fd00::1]/api/v1", True),
])
def test_pull_mode_refuses_plain_http_to_public_hosts(monkeypatch, url, ok):
    calls = []
    monkeypatch.setattr(hive_worker, "poll", lambda *a, **k: calls.append(k) or 0)
    monkeypatch.setattr(hive_worker.signal, "signal", lambda *a: None)
    monkeypatch.setattr(hive_worker, "_purge_job_dirs", lambda url: False)  # non toccare la /tmp vera
    monkeypatch.setenv("WORKER_MODE", "pull")
    monkeypatch.setenv("GIRDER_API_URL", url)
    monkeypatch.setenv("WORKER_SECRET", SECRET)
    monkeypatch.setenv("WORKER_MAX_JOBS", "1")
    monkeypatch.setenv("WORKER_MAX_IDLE", "")
    assert hive_worker.main() == (0 if ok else 2)
    assert calls == ([{"max_jobs": 1, "max_idle": 0, "ready_file": None}] if ok else [])


def test_sigterm_releases_the_job_and_sends_no_status(girder, clock, monkeypatch):
    def run(ctx, params):
        raise SystemExit(143)  # come il gestore di SIGTERM

    girder.add_job("j1", "toy")
    monkeypatch.setitem(hive_worker.TASKS, "toy", run)
    with pytest.raises(SystemExit):
        hive_worker._handle("http://girder.test/api/v1", girder.queue[0])
    assert girder.releases == [{"job": "j1", "token": "tok-job-j1"}]
    assert girder.final_statuses("j1") == []


def test_claim_without_data_token_is_enough(girder, monkeypatch):
    seen = []
    girder.add_job("j1", "toy")
    girder.files["a" * 24] = b"abc"
    monkeypatch.setitem(hive_worker.TASKS, "toy",
                        lambda ctx, params: seen.append(b"".join(ctx.download("a" * 24))))
    assert "dataToken" not in girder.queue[0]
    hive_worker._handle("http://girder.test/api/v1", girder.queue[0])
    assert seen == [b"abc"] and girder.downloads == [{"id": "a" * 24, "token": "tok-job-j1"}]


def test_download_after_cancel_is_cancellation_not_error(girder, monkeypatch):
    girder.add_job("j1", "toy")
    girder.download_status["a" * 24] = 409
    girder.status["j1"] = 5  # CANCELED
    monkeypatch.setitem(hive_worker.TASKS, "toy", lambda ctx, params: list(ctx.download("a" * 24)))
    hive_worker._handle("http://girder.test/api/v1", girder.queue[0])
    assert girder.final_statuses("j1") == []
