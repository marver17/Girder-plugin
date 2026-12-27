"""Ritentativi sugli errori transitori di Girder nelle attese (`wait`) e in `status()`: con il Girder finto."""
import argparse
import logging
from types import SimpleNamespace

import pytest
import requests
from fake import FakeGC, http_error

import girder_bids
from girder_bids import cli, jobs

RESULTS = ("GET", "bids_hive/session/e1/results")
RESULTS2 = ("GET", "bids_hive/session/e2/results")


def state(status, job="j1", **extra):
    return {"diadema": {"mriqc": {"status": status, "job_id": job, **extra}}}


@pytest.fixture
def gc():
    g = FakeGC()
    g.folder("ds", "ds001", "coll", "collection")
    g.folder("s1", "sub-01", "ds")
    g.folder("e1", "ses-01", "s1")
    g.folder("e2", "ses-02", "s1")
    return g


@pytest.fixture
def h(gc):
    return girder_bids.Hive(gc)


@pytest.fixture
def clock(monkeypatch):
    """Orologio finto: `sleep` avanza il tempo e registra le attese."""
    now, sleeps = [0.0], []
    monkeypatch.setattr(jobs.time, "monotonic", lambda: now[0])

    def sleep(s):
        sleeps.append(s)
        now[0] += s

    monkeypatch.setattr(jobs.time, "sleep", sleep)
    return SimpleNamespace(now=now, sleeps=sleeps)


def run(h):
    return jobs.Run(h, "mriqc", "e1", "j1")


def posts(gc):
    return [c for c in gc.calls if c[0] == "POST"]


def test_wait_retries_503_twice_then_reads_the_state(h, gc, clock, caplog):
    gc.routes[RESULTS] = ["seq", http_error(503, "down"), http_error(503, "down"), state("completed", results={"a": 1})]
    with caplog.at_level(logging.WARNING, logger="girder_bids"):
        assert run(h).wait(poll=2) is not None
    assert clock.sleeps == [5, 10]  # le due attese del ritentativo; poi lo stato e' gia' finito
    retries = [r.getMessage() for r in caplog.records if "retry" in r.getMessage()]
    assert len(retries) == 2 and all("j1" in m and "sub-" not in m for m in retries)


def test_wait_keeps_polling_after_a_retry(h, gc, clock):
    gc.routes[RESULTS] = ["seq", http_error(503, "down"), state("running"), state("completed")]
    run(h).wait(poll=2)
    assert clock.sleeps == [5, 2]  # ritentativo, poi il normale intervallo di polling


@pytest.mark.parametrize("error", [requests.exceptions.ConnectionError("refused"),
                                   requests.exceptions.ReadTimeout("slow"),
                                   requests.exceptions.ChunkedEncodingError("cut")])
def test_network_errors_are_retried(h, gc, clock, error):
    gc.routes[RESULTS] = ["seq", error, state("completed")]
    run(h).wait()
    assert clock.sleeps == [5]


def test_ssl_error_exits_at_once(h, gc, clock):
    gc.routes[RESULTS] = requests.exceptions.SSLError("certificate verify failed")
    with pytest.raises(girder_bids.GirderBidsError) as e:
        run(h).wait()
    assert not isinstance(e.value, girder_bids.GirderUnavailable) and clock.sleeps == []


def test_403_exits_at_once(h, gc, clock):
    gc.routes[RESULTS] = http_error(403, "Access denied")
    with pytest.raises(girder_bids.PermissionDenied):
        run(h).wait()
    assert clock.sleeps == [] and sum(1 for c in gc.calls if c[1] == RESULTS[1]) == 1


@pytest.mark.parametrize("code", [500, 502, 503, 504])
def test_5xx_are_transient(h, gc, clock, code):
    gc.routes[RESULTS] = ["seq", http_error(code, "x"), state("running")]
    assert run(h).status() == "running"
    assert clock.sleeps == [5]


@pytest.mark.parametrize("code", [400, 401, 403, 404])
def test_4xx_are_not_transient(h, gc, clock, code):
    gc.routes[RESULTS] = http_error(code, "x")
    with pytest.raises(girder_bids.GirderBidsError) as e:
        run(h).status()
    assert not isinstance(e.value, girder_bids.GirderUnavailable) and e.value.status == code
    assert clock.sleeps == []


def test_retry_budget_is_respected(h, gc, clock):
    gc.routes[RESULTS] = http_error(502, "bad gateway")
    with pytest.raises(girder_bids.GirderUnavailable) as e:
        run(h).wait(retry_for=20)
    assert clock.sleeps == [5, 10, 5] and sum(clock.sleeps) == 20  # l'ultima attesa e' ritagliata sul budget
    assert e.value.status == 502


def test_retry_disabled_with_zero(h, gc, clock):
    gc.routes[RESULTS] = http_error(503, "down")
    with pytest.raises(girder_bids.GirderUnavailable):
        run(h).wait(retry_for=0)
    assert clock.sleeps == []


def test_budget_counts_real_time_from_the_first_error(clock):
    calls = []

    def call():
        calls.append(1)
        clock.now[0] += 30  # la chiamata stessa dura 30 s
        raise girder_bids.GirderUnavailable("down", status=504)

    with pytest.raises(girder_bids.GirderUnavailable):
        jobs._retry(call, 40, "job j1")
    # il budget (40 s) scade sull'orologio, non sommando le sole attese: un terzo tentativo sarebbe a 100 s
    assert len(calls) == 3 and clock.sleeps == [5, 5]


def test_timeout_wins_over_the_retry_budget(h, gc, clock):
    gc.routes[RESULTS] = http_error(503, "down")
    with pytest.raises(girder_bids.WaitTimeout):
        run(h).wait(timeout=60, retry_for=900)
    assert sum(clock.sleeps) <= 60  # non si dorme oltre la fine dell'attesa


def test_status_retries_too(h, gc, clock):
    gc.routes[RESULTS] = ["seq", http_error(504, "timeout"), state("running")]
    assert run(h).status() == "running"
    assert clock.sleeps == [5]


def test_batch_wait_retries(h, gc, clock):
    batch = jobs.Batch(h, "mriqc", {"batch_id": "b", "targets": [
        {"folderId": "e1", "jobId": "j1", "dispatch": "queued", "message": None}]})
    gc.routes[RESULTS] = ["seq", http_error(503, "down"), state("completed")]
    assert batch.wait() is batch
    assert clock.sleeps == [5]


def test_batch_budget_is_per_request(h, gc, clock):
    gc.routes[RESULTS] = ["seq", http_error(503, "down"), state("completed")]
    gc.routes[RESULTS2] = ["seq", http_error(503, "down"), state("completed", job="j2")]
    batch = jobs.Batch(h, "mriqc", {"batch_id": "b", "targets": [
        {"folderId": "e1", "jobId": "j1", "dispatch": "queued", "message": None},
        {"folderId": "e2", "jobId": "j2", "dispatch": "queued", "message": None}]})
    batch.wait(retry_for=8)  # 5 s per sessione: con un budget condiviso sarebbero 10 s, oltre 8
    assert clock.sleeps == [5, 5]


def test_batch_failure_is_not_lost_by_a_reread(h, gc, clock):
    # il job risulta in error; una rilettura dello stato darebbe 503 e perderebbe il BatchFailed
    gc.routes[RESULTS] = ["seq", state("error"), http_error(503, "down"), state("error")]
    batch = jobs.Batch(h, "mriqc", {"batch_id": "b", "targets": [
        {"folderId": "e1", "jobId": "j1", "dispatch": "queued", "message": None}]})
    with pytest.raises(girder_bids.BatchFailed) as e:
        batch.wait()
    assert e.value.failed[0]["status"] == "error" and clock.sleeps == []


def test_launch_is_never_retried(h, gc, clock):
    gc.routes[("POST", "bids_hive/session/e1/run/mriqc")] = http_error(503, "down")
    with pytest.raises(girder_bids.GirderUnavailable):
        jobs.launch_run(h, "mriqc", SimpleNamespace(id="e1"), {}, False)
    assert len(posts(gc)) == 1 and clock.sleeps == []


def test_cancel_is_never_retried(h, gc, clock):
    gc.routes[RESULTS] = state("running")
    gc.routes[("POST", "bids_hive/session/e1/cancel/mriqc")] = http_error(503, "down")
    with pytest.raises(girder_bids.GirderUnavailable):
        run(h).cancel()
    assert len(posts(gc)) == 1 and clock.sleeps == []


def test_job_without_wait_reads_status_once(h, gc, clock, monkeypatch):
    seen = []
    monkeypatch.setattr(jobs.Run, "status", lambda self, retry_for=jobs.RETRY_FOR: seen.append(retry_for) or "running")
    monkeypatch.setattr(h, "job", lambda job_id: run(h))
    args = argparse.Namespace(job_id="j1", log=False, tail=None, wait=False, wait_timeout=None, json=False)
    cli._cmd_job(h, args)
    assert seen == [0]
