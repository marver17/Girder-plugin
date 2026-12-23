"""
Test F1.g: server HTTP del worker (`make_server`), chiamato da Girder.

    GET  /health  -> 200 {"status": "idle"|"busy", "tools": [...], "manifests": {tool: impronta}}
    GET  /manifest -> 200 {tool: manifest} dei tool registrati
    POST /jobs    -> 202 job preso (eseguito in un thread), 409 occupato, 400 payload non valido
    Entrambi richiedono l'header `X-Diadema-Worker-Secret` uguale a WORKER_SECRET (403 altrimenti).

Solo dati sintetici: nessun dato clinico.
"""

import json
import threading
import urllib.error
import urllib.request

import pytest

import diadema_worker as dw

SECRET = "s" * 40


@pytest.fixture
def server(registry):
    registry["fake"] = lambda ctx, params: None
    started, release, handled = threading.Event(), threading.Event(), []

    def handle(api_url, claim):  # finto `_handle`: resta occupato finche' il test non rilascia
        handled.append((api_url, claim))
        started.set()
        release.wait(5)

    srv = dw.make_server("http://girder.test/api/v1", SECRET, port=0, host="127.0.0.1", handle=handle)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    yield base, started, release, handled
    release.set()
    srv.shutdown()


def _req(base, path, body=None, secret=SECRET):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(base + path, data=data, method="POST" if body is not None else "GET")
    if secret is not None:
        req.add_header(dw.SECRET_HEADER, secret)
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def _claim(jid="j1"):
    return {"job": {"_id": jid, "kwargs": {"tool_id": "fake"}}, "jobToken": "jt", "dataToken": "dt",
            "leaseSeconds": 300}


def test_health_idle_and_tools(server):
    base, *_ = server
    assert _req(base, "/health") == (200, {"status": "idle", "tools": ["fake"], "manifests": {}})


@pytest.mark.parametrize("secret", [None, "", "x" * 40])
def test_wrong_secret_is_403(server, secret):
    base, _, _, handled = server
    assert _req(base, "/health", secret=secret)[0] == 403
    assert _req(base, "/jobs", _claim(), secret=secret)[0] == 403
    assert handled == []


def test_job_accepted_then_busy_then_free(server):
    base, started, release, handled = server
    assert _req(base, "/jobs", _claim("j1"))[0] == 202
    assert started.wait(5)
    assert handled[0] == ("http://girder.test/api/v1", _claim("j1"))
    assert _req(base, "/health")[1]["status"] == "busy"
    assert _req(base, "/jobs", _claim("j2"))[0] == 409  # un job alla volta
    release.set()
    for _ in range(50):
        if _req(base, "/health")[1]["status"] == "idle":
            break
        threading.Event().wait(0.05)
    assert _req(base, "/health")[1]["status"] == "idle"


@pytest.mark.parametrize("body", [{}, {"job": {}}, {"job": {"_id": "j"}, "jobToken": "", "dataToken": "d"}, [1]])
def test_invalid_payload_is_400(server, body):
    base, _, _, handled = server
    assert _req(base, "/jobs", body)[0] == 400
    assert handled == []


def test_unknown_path_is_404(server):
    base, *_ = server
    assert _req(base, "/nope")[0] == 404


def test_job_log_is_capped(girder, run_worker, registry, monkeypatch):
    monkeypatch.setattr(dw, "JOB_LOG_LIMIT", 50)
    girder.add_job("j1", "fake")
    registry["fake"] = lambda ctx, params: [ctx.log("x" * 30 + "\n") for _ in range(5)]
    run_worker()
    sent = "".join(p["params"].get("log", "") for p in girder.puts if p["id"] == "j1")
    assert sent.count("x") == 50 - 1  # 30 + 19 caratteri, poi solo l'avviso
    assert sent.endswith(dw.TRUNCATED)


def test_long_log_goes_in_the_body_in_chunks(girder, run_worker, registry):
    girder.add_job("j1", "fake")
    big = "riga di output sintetico\n" * 8000  # ~200 KB
    registry["fake"] = lambda ctx, params: ctx.log(big)
    run_worker()
    assert girder.final_statuses("j1") == [3]
    assert set(girder.put_queries) == {""}  # niente nella query string (log di accesso, 414)
    chunks = [p["params"]["log"] for p in girder.puts if p["id"] == "j1" and "log" in p["params"]]
    assert "".join(chunks) == big
    assert max(map(len, chunks)) <= dw.LOG_CHUNK


def test_manifest_only_registered_tools_and_secret(server, registry):
    base, *_ = server
    assert _req(base, "/manifest", secret="x" * 40)[0] == 403
    assert _req(base, "/manifest") == (200, {})  # "fake" non ha manifest
    registry["mriqc"] = lambda ctx, params: None
    code, body = _req(base, "/manifest")
    assert code == 200 and list(body) == ["mriqc"] and body["mriqc"]["version"] == 2
    from diadema_worker.runner import digest

    assert _req(base, "/health")[1]["manifests"] == {"mriqc": digest(body["mriqc"])}  # dopo il giro JSON
