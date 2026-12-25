"""
Test F1.c2: metodi `Context.upload_derivative` / `Context.post_results` e consegna dei risultati
in `_handle`. Descrivono il comportamento CORRETTO (design F1.c, sez. 5).

CONTRATTO
    ctx.upload_derivative(path, datatype) -> item_id
        `POST bids_hive/job/:id/derivative?name=<basename>&datatype=<dt>`, corpo grezzo
        `application/octet-stream`, col JOB token (mai col token dati). Ritorna `item_id` della risposta.
    ctx.post_results(payload)
        `POST bids_hive/job/:id/results` con JSON, col JOB token.
    Su 401/409 di entrambi: `ctx.cancelled()` diventa True e si solleva `Context.Cancelled`.
    `_handle`: se `run` ritorna un valore non None e il job non e' cancellato, `post_results` viene
    chiamato DENTRO la finestra dell'heartbeat, prima del PUT SUCCESS. Cancellato: nessun PUT finale.
"""

import os
import pytest

from conftest import ERROR, SUCCESS, JOB_TOKEN


def _dw():
    import hive_worker

    return hive_worker


def _ctx(tmp_path, jid="j1"):
    dw = _dw()
    return dw.Context("http://girder.test/api/v1", {"_id": jid}, f"{JOB_TOKEN}-{jid}", str(tmp_path))


@pytest.fixture
def ctx(girder, tmp_path):
    girder.status["j1"] = 2
    return _ctx(tmp_path)


def test_cancelled_esiste_come_classe_di_context():
    dw = _dw()
    assert issubclass(dw.Context.Cancelled, Exception)


def test_upload_derivative_usa_job_token_e_corpo_grezzo(girder, ctx, tmp_path):
    f = tmp_path / "sintetico_T1w.json"
    f.write_bytes(b'{"snr": 1.5}')
    item_id = ctx.upload_derivative(str(f), "anat")
    (d,) = girder.derivatives
    assert d["token"] == f"{JOB_TOKEN}-j1"
    assert (d["job"], d["name"], d["datatype"]) == ("j1", "sintetico_T1w.json", "anat")
    assert d["body"] == b'{"snr": 1.5}'
    assert d["content_type"] == "application/octet-stream"
    assert d["content_length"] == str(len(d["body"]))
    assert item_id == f"{1:024x}"


def test_upload_derivative_file_vuoto_senza_chunked(girder, ctx, tmp_path):
    f = tmp_path / "synthseg.tiv.dat"
    f.write_bytes(b"")
    ctx.upload_derivative(str(f), "tree", path="stats")
    (d,) = girder.derivatives
    assert d["body"] == b"" and d["content_length"] == "0" and d["transfer_encoding"] is None


def test_post_results_usa_job_token(girder, ctx):
    ctx.post_results({"results": {"a": 1}, "items": {"x" * 24: {"b": 2}}})
    (r,) = girder.results_posts
    assert r["token"] == f"{JOB_TOKEN}-j1" and r["job"] == "j1"
    assert r["payload"] == {"results": {"a": 1}, "items": {"x" * 24: {"b": 2}}}


@pytest.mark.parametrize("code", [401, 409])
def test_upload_derivative_401_409_cancella_e_solleva(girder, ctx, tmp_path, code):
    f = tmp_path / "x.html"
    f.write_bytes(b"<html/>")
    girder.derivative_status["j1"] = code
    girder.cancel_on_409.add("j1")
    with pytest.raises(_dw().Context.Cancelled):
        ctx.upload_derivative(str(f), "anat")
    assert ctx.cancelled() is True


@pytest.mark.parametrize("code", [401, 409])
def test_post_results_401_409_cancella_e_solleva(girder, ctx, code):
    girder.results_status["j1"] = code
    girder.cancel_on_409.add("j1")
    with pytest.raises(_dw().Context.Cancelled):
        ctx.post_results({"results": {}, "items": {}})
    assert ctx.cancelled() is True


def test_dopo_cancellazione_finish_non_invia_nulla(girder, ctx, tmp_path):
    f = tmp_path / "x.html"
    f.write_bytes(b"<html/>")
    girder.derivative_status["j1"] = 409
    girder.cancel_on_409.add("j1")
    with pytest.raises(_dw().Context.Cancelled):
        ctx.upload_derivative(str(f), "anat")
    ctx.finish(SUCCESS)
    assert girder.final_statuses("j1") == []


# ── _handle ──────────────────────────────────────────────────────────────────

PAYLOAD = {"results": {"n": 1}, "items": {}}


def test_handle_posta_i_risultati_nella_finestra_heartbeat_prima_di_success(girder, run_worker, registry, monkeypatch):
    dw = _dw()
    girder.add_job("j1", "fake")
    registry["fake"] = lambda ctx, params: PAYLOAD
    orig = dw.Context.stop_heartbeat

    def spy(self):
        girder.events.append(("stop_heartbeat", self._id))
        return orig(self)

    monkeypatch.setattr(dw.Context, "stop_heartbeat", spy)
    run_worker("--max-tasks", "1")
    ev = [e for e in girder.events if e[0] in ("results", "stop_heartbeat") or e == ("status", "j1", SUCCESS)]
    assert ev == [("results", "j1"), ("stop_heartbeat", "j1"), ("status", "j1", SUCCESS)]
    assert girder.results_posts[0]["token"] == f"{JOB_TOKEN}-j1"


def test_handle_run_che_ritorna_none_non_posta_risultati(girder, run_worker, registry):
    girder.add_job("j1", "fake")
    registry["fake"] = lambda ctx, params: None
    run_worker("--max-tasks", "1")
    assert girder.results_posts == [] and girder.final_statuses("j1") == [SUCCESS]


def test_handle_job_cancellato_non_posta_e_non_invia_stato_finale(girder, run_worker, registry):
    girder.add_job("j1", "fake")

    def run(ctx, params):
        girder.cancel("j1")
        assert ctx.cancelled() is True
        return PAYLOAD

    registry["fake"] = run
    run_worker("--max-tasks", "1")
    assert girder.results_posts == [] and girder.final_statuses("j1") == []


@pytest.mark.parametrize("code", [401, 409])
def test_handle_results_rifiutati_nessun_put_finale_e_il_loop_continua(girder, run_worker, registry, code):
    girder.add_job("j1", "fake")
    girder.add_job("j2", "fake")
    girder.results_status["j1"] = code
    girder.cancel_on_409.update({"j1", "j2"})
    registry["fake"] = lambda ctx, params: PAYLOAD
    assert run_worker("--max-tasks", "2") == 0
    assert girder.final_statuses("j1") == []
    assert girder.final_statuses("j2") == [SUCCESS]


def test_handle_cancelled_sollevata_dal_task_nessun_error(girder, run_worker, registry, tmp_path):
    girder.add_job("j1", "fake")
    girder.derivative_status["j1"] = 409
    girder.cancel_on_409.add("j1")

    def run(ctx, params):
        f = tmp_path / "x.html"
        f.write_bytes(b"<html/>")
        ctx.upload_derivative(str(f), "anat")

    registry["fake"] = run
    run_worker("--max-tasks", "1")
    assert girder.final_statuses("j1") == []


def test_409_con_job_ancora_running_non_e_cancellazione_ma_errore(girder, run_worker, registry, tmp_path):
    girder.add_job("j1", "fake")  # sessione rilanciata: 409 ma il job resta RUNNING
    girder.results_status["j1"] = 409
    registry["fake"] = lambda ctx, params: PAYLOAD
    run_worker("--max-tasks", "1")
    assert girder.final_statuses("j1") == [ERROR]


@pytest.mark.parametrize("code", [500, 413])
@pytest.mark.parametrize("which", ["results", "derivative"])
def test_5xx_e_413_su_derivative_e_results_error(girder, run_worker, registry, tmp_path, which, code):
    girder.add_job("j1", "fake")
    getattr(girder, f"{which}_status")["j1"] = code

    def run(ctx, params):
        f = tmp_path / "x.html"
        f.write_bytes(b"<html/>")
        ctx.upload_derivative(str(f), "anat")
        return PAYLOAD

    registry["fake"] = run
    run_worker("--max-tasks", "1")
    assert girder.final_statuses("j1") == [ERROR]


def test_job_su_bersaglio_usa_le_rotte_target(girder, tmp_path):
    """I4: job sul dataset intero -> file in target/file, risultati in target/results, log senza etichette."""
    import json
    import re

    import responses

    dw = _dw()
    girder.status["t1"] = 2
    calls = []

    def _cb(request):
        calls.append((request.url.split("/bids_hive/job/t1/")[1], request.headers.get("Girder-Token"), request.body,
                      request.headers.get("Transfer-Encoding")))
        return 200, {}, json.dumps({"item_id": "i1"})

    girder.rsps.add_callback(responses.POST, re.compile(r".*/bids_hive/job/t1/target/.*"), _cb)
    job = {"_id": "t1", "kwargs": {"tool_id": "bids-validator", "target": {"folder_id": "f"}}}
    ctx = dw.Context("http://girder.test/api/v1", job, f"{JOB_TOKEN}-t1", str(tmp_path))
    report = tmp_path / "report.json"
    report.write_text("{}")
    assert ctx.upload_target_file(str(report), "reports") == "i1"
    ctx.post_results({"results": {"errors": 0}})
    with ctx.open_tool_log() as f:
        f.write(b"validating\n")
    dw._upload_tool_log(ctx, "bids-validator", job)
    paths = [c[0] for c in calls]
    assert paths[0] == "target/file?name=report.json&dir=reports"
    assert paths[1] == "target/results"
    assert paths[-1] == "target/file?name=bids-validator-t1.log&dir=logs"
    assert all(c[1] == f"{JOB_TOKEN}-t1" for c in calls)
    empty = tmp_path / "empty.log"
    empty.write_bytes(b"")
    ctx.upload_target_file(str(empty), "logs")  # tool log vuoto: niente chunked accanto a Content-Length
    assert calls[-1][2] in (None, b"") and calls[-1][3] is None
    assert json.loads(calls[1][2]) == {"results": {"errors": 0}}


def test_finish_chiude_anche_la_notifica_di_progresso(girder, ctx):
    """Lo stato finale porta il progresso: senza, la notifica di Girder resta 'in corso' al 95%."""
    ctx.progress(95, 100, "Results uploaded")
    ctx.finish(SUCCESS)
    final = [p["params"] for p in girder.puts if int(p["params"].get("status", 0)) == SUCCESS][-1]
    assert (float(final["progressCurrent"]), float(final["progressTotal"])) == (100, 100)


def test_finish_error_senza_progresso_chiude_la_notifica_in_errore(girder, ctx):
    ctx.finish(ERROR)
    final = [p["params"] for p in girder.puts if int(p["params"].get("status", 0)) == ERROR][-1]
    assert float(final["progressTotal"]) == 0  # indeterminato: nessun 100% per un job fallito


def test_why_gives_the_http_status_but_never_the_response_text():
    import girder_client

    dw = _dw()
    e = girder_client.HttpError(400, "Assetstore sub-01_T1w.nii.gz", "http://x/derivative?name=sub-01", "POST")
    assert dw._why(e) == "HttpError 400"
    assert dw._why(OSError("sub-01")) == "OSError"


@pytest.mark.parametrize("labels,name", [
    ({}, "sub-001_toy-j1.log"),
    ({"session_label": None}, "sub-001_toy-j1.log"),  # mai "ses-None"
    ({"session_label": "01"}, "sub-001_ses-01_toy-j1.log"),
])
def test_nome_del_log_con_e_senza_sessione(tmp_path, monkeypatch, labels, name):
    dw = _dw()
    job = {"_id": "j1", "kwargs": {"participant_label": "001", **labels}}
    ctx = dw.Context("http://girder.test/api/v1", job, JOB_TOKEN, str(tmp_path))
    sent = []
    monkeypatch.setattr(ctx, "upload_derivative", lambda path, datatype: sent.append(os.path.basename(path)))
    with ctx.open_tool_log() as f:
        f.write(b"x\n")
    dw._upload_tool_log(ctx, "toy", job)
    assert sent == [name]
