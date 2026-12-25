"""
Test F1.b/F1.g: worker DIADEMA (`hive_worker`): esecuzione dei job consegnati da Girder.
Il server e' simulato a livello HTTP con `responses` (vedi conftest.py): il worker usa il
vero `girder_client.GirderClient`. Il contratto server e' in
`bids_hive/plugin_tests/test_pull_jobs.py` (F1.a).

CONTRATTO DEL WORKER
====================

Pacchetto e dipendenze
    Top-level `hive-worker/`, modulo `hive_worker`; dipende solo da `girder_client`
    (mai `girder` server ne' `girder_bids_hive`).

API del modulo
    `hive_worker.TASKS`        dict `tool_id -> run`; `@hive_worker.register("tool")`
                                  inserisce la funzione `run(ctx, params)` nel dict.
    `hive_worker.main() -> int`   avvia il server HTTP (anche `python -m hive_worker`).
    `hive_worker.make_server(api_url, secret, port)`  server HTTP (vedi test_server.py).

Configurazione
    GIRDER_API_URL  URL dell'API (es. https://host/api/v1), obbligatoria.
    WORKER_SECRET   secret condiviso con Girder (setting `diadema.workers`), almeno 32 caratteri.
    WORKER_PORT     porta HTTP (default 8000).
    Senza configurazione `main()` ritorna 2 senza richieste di rete.

Server HTTP (F1.g; contratto in `test_server.py`)
    `POST /jobs` col payload della consegna `{"job", "jobToken", "leaseSeconds"}`
    (stesso formato del vecchio claim): 202 e job eseguito in un thread; 409 se occupato.
    Il job ha `kwargs = {"tool_id": ..., ...}`: il task e' `TASKS[tool_id]`
    e `params` e' l'intero dict `kwargs`.

Esecuzione di un job
    `run(ctx, params)` e' chiamato con:
      ctx.download(id) byte di un file del job, col job token (nessun altro token)
      ctx.progress(current, total, message)
                      `PUT job/:id` col job token con progressCurrent/progressTotal/
                      progressMessage; e' anche l'heartbeat (rinnova la lease)
      ctx.cancelled() True se l'ultimo PUT/GET ha visto status CANCELED (5) o un 401 sul job
                      token (revocato dal reaper o da cancel); se non l'ha ancora visto fa
                      `GET job/:id` col job token. Una volta True resta True.
      ctx.tmpdir      cartella temporanea del job, esistente durante `run`, rimossa sempre
                      (successo, eccezione, cancellazione).
    `ctx.progress` non solleva mai per CANCELED o 401: imposta solo lo stato "cancelled".
    Se `run` ritorna senza cancellazione: `PUT status=3` (SUCCESS) col job token.
    Se `run` solleva: `PUT status=4` (ERROR) con `log` "Error: <tipo>: <messaggio>".
    Tool sconosciuto: ERROR.
    Log del job: una riga per ogni nuovo messaggio di progresso, `ctx.log(text)`, l'output del
    tool (`ctx.open_tool_log`/`flush_tool_log`), entro `JOB_LOG_LIMIT`; il file intero del tool
    e' caricato come derivato `logs/<tool>-<job>.log` (anche su errore, non su cancellazione).
    Cancellato (CANCELED o 401 visti): nessun PUT di stato finale (ne' 3 ne' 4) per quel job.

Solo dati sintetici: nessun dato clinico.
"""

import os
import time

import pytest

from conftest import CANCELED, ERROR, SUCCESS, JOB_TOKEN, SESSION

def _import():
    import hive_worker

    return hive_worker


# ── configurazione e claim ───────────────────────────────────────────────────


def test_registro_e_decoratore(registry):
    dw = _import()

    @dw.register("fake")
    def run(ctx, params):
        pass

    assert dw.TASKS["fake"] is run


@pytest.mark.parametrize("secret", [None, "corto"])
def test_senza_configurazione_esce_con_2_senza_rete(girder, monkeypatch, secret):
    dw = _import()
    monkeypatch.setenv("GIRDER_API_URL", "http://girder.test/api/v1")
    if secret:
        monkeypatch.setenv("WORKER_SECRET", secret)
    else:
        monkeypatch.delenv("WORKER_SECRET", raising=False)
    assert dw.main() == 2
    assert girder.urls() == []


# ── caso nominale ────────────────────────────────────────────────────────────


def test_job_riuscito_progresso_e_token(girder, run_worker, registry):
    girder.add_job("j1", "fake", extra=7)
    girder.files["a" * 24] = b"abc"
    visti = {}

    def run(ctx, params):
        visti["params"] = params
        visti["data"] = b"".join(ctx.download("a" * 24))
        ctx.progress(1, 4, "passo uno")

    registry["fake"] = run
    assert run_worker("--max-tasks", "1") == 0
    assert visti["params"]["tool_id"] == "fake" and visti["params"]["extra"] == 7
    assert visti["data"] == b"abc"
    assert girder.downloads == [{"id": "a" * 24, "token": f"{JOB_TOKEN}-j1"}]
    prog = [p for p in girder.puts if "progressCurrent" in p["params"]][0]
    assert prog["token"] == f"{JOB_TOKEN}-j1"
    assert (prog["params"]["progressCurrent"], prog["params"]["progressTotal"],
            prog["params"]["progressMessage"]) == ("1", "4", "passo uno")
    assert girder.final_statuses("j1") == [SUCCESS]
    assert girder.puts[-1]["token"] == f"{JOB_TOKEN}-j1"


def test_tmpdir_esiste_e_viene_rimossa(girder, run_worker, registry):
    girder.add_job("j1", "fake")
    seen = {}

    def run(ctx, params):
        seen["dir"] = str(ctx.tmpdir)
        assert os.path.isdir(seen["dir"])
        open(os.path.join(seen["dir"], "x.bin"), "wb").write(b"\0")

    registry["fake"] = run
    run_worker("--max-tasks", "1")
    assert not os.path.exists(seen["dir"])


# ── errori ───────────────────────────────────────────────────────────────────


def test_eccezione_porta_a_error_con_la_causa_nel_log(girder, run_worker, registry):
    girder.add_job("j1", "fake")
    girder.add_job("j2", "fake")
    dirs = []

    def run(ctx, params):
        dirs.append(str(ctx.tmpdir))
        if len(dirs) == 1:
            raise RuntimeError("/data/sub-01/ses-02/sub-01_T1w.nii.gz non leggibile")

    registry["fake"] = run
    assert run_worker("--max-tasks", "2") == 0
    assert girder.final_statuses("j1") == [ERROR]
    assert girder.final_statuses("j2") == [SUCCESS]
    # F1.g: la causa va nel log del job (visibile a proprietario e admin)
    final = [p for p in girder.puts if p["id"] == "j1" and p["params"].get("status") == str(ERROR)][0]
    assert final["params"]["log"].startswith("Error: RuntimeError: ")
    assert not any(os.path.exists(d) for d in dirs)


def test_tool_sconosciuto_error_e_loop_continua(girder, run_worker, registry):
    girder.add_job("j1", "inesistente")
    girder.add_job("j2", "fake")
    registry["fake"] = lambda ctx, params: None
    assert run_worker("--max-tasks", "2") == 0
    assert girder.final_statuses("j1") == [ERROR]
    assert girder.final_statuses("j2") == [SUCCESS]


# ── cancellazione ────────────────────────────────────────────────────────────


def test_cancel_visto_da_progress_niente_put_finale(girder, run_worker, registry):
    girder.add_job("j1", "fake")
    seen = {}

    def run(ctx, params):
        seen["dir"] = str(ctx.tmpdir)
        girder.cancel("j1")
        ctx.progress(1, 2, "x")
        seen["cancelled"] = ctx.cancelled()

    registry["fake"] = run
    assert run_worker("--max-tasks", "1") == 0
    assert seen["cancelled"] is True
    assert girder.final_statuses("j1") == []
    assert not os.path.exists(seen["dir"])


def test_cancelled_fa_get_col_job_token(girder, run_worker, registry):
    girder.add_job("j1", "fake")
    seen = {}

    def run(ctx, params):
        seen["prima"] = ctx.cancelled()
        girder.cancel("j1")
        seen["dopo"] = ctx.cancelled()
        seen["sticky"] = ctx.cancelled()

    registry["fake"] = run
    run_worker("--max-tasks", "1")
    assert (seen["prima"], seen["dopo"], seen["sticky"]) == (False, True, True)
    assert girder.gets and all(g["token"] == f"{JOB_TOKEN}-j1" for g in girder.gets)
    assert girder.final_statuses("j1") == []


def test_401_sul_put_e_cancellazione_non_crash(girder, run_worker, registry):
    """Cancel durante il reaper: job token revocato, il PUT risponde 401."""
    girder.add_job("j1", "fake")
    girder.add_job("j2", "fake")
    seen = {}

    def run(ctx, params):
        if "dir" not in seen:
            seen["dir"] = str(ctx.tmpdir)
            girder.cancel("j1", revoke_job_token=True)
            ctx.progress(1, 2, "x")  # non deve sollevare
            seen["cancelled"] = ctx.cancelled()

    registry["fake"] = run
    assert run_worker("--max-tasks", "2") == 0
    assert seen["cancelled"] is True
    assert girder.final_statuses("j1") == []
    assert not os.path.exists(seen["dir"])
    assert girder.final_statuses("j2") == [SUCCESS]  # il loop e' proseguito


def test_401_sul_get_di_cancelled(girder, run_worker, registry):
    girder.add_job("j1", "fake")
    seen = {}

    def run(ctx, params):
        girder.put_401.add("j1")
        seen["c"] = ctx.cancelled()

    registry["fake"] = run
    run_worker("--max-tasks", "1")
    assert seen["c"] is True
    assert girder.final_statuses("j1") == []


# ── revisione ────────────────────────────────────────────────────────────────


def test_heartbeat_perso_non_fa_fallire_il_job(girder, run_worker, registry, monkeypatch):
    import girder_client

    girder.add_job("j1", "fake")
    orig = girder_client.GirderClient.put

    def put(self, path, parameters=None, **kw):
        if parameters and "progressCurrent" in parameters:
            raise ConnectionError("rete")
        return orig(self, path, parameters=parameters, **kw)

    monkeypatch.setattr(girder_client.GirderClient, "put", put)
    registry["fake"] = lambda ctx, params: ctx.progress(1, 2, "x")
    run_worker("--max-tasks", "1")
    assert girder.final_statuses("j1") == [SUCCESS]


def test_heartbeat_automatico_e_cancel(girder, run_worker, registry):
    import time

    girder.add_job("j1", "fake")
    girder.queue[0]["leaseSeconds"] = 0.3  # intervallo 0.1 s
    seen = {}

    def run(ctx, params):
        time.sleep(0.5)
        beats = [p for p in girder.puts if "progressCurrent" in p["params"]]
        seen["beats"] = len(beats)
        seen["notify"] = {p["params"].get("notify") for p in beats}
        seen["renewals"] = len(girder.lease_renewals)
        girder.cancel("j1")
        time.sleep(0.4)
        seen["cancelled"] = ctx.cancelled()  # gia' visto dal thread: nessun GET

    registry["fake"] = run
    run_worker("--max-tasks", "1")
    assert seen["beats"] >= 2 and seen["renewals"] >= 2 and seen["notify"] == {"false"}
    assert seen["cancelled"] is True and girder.gets == []
    assert girder.final_statuses("j1") == []


def test_finish_400_con_job_cancellato_e_silenzioso(girder, run_worker, registry, caplog):
    girder.add_job("j1", "fake")

    def run(ctx, params):
        girder.cancel("j1")  # il worker non lo ha ancora visto
        girder.put_400.add("j1")

    registry["fake"] = run
    with caplog.at_level("WARNING", logger="hive_worker"):
        run_worker("--max-tasks", "1")
    assert girder.final_statuses("j1") == [SUCCESS]  # solo il tentativo rifiutato, nessun ERROR
    assert not [r for r in caplog.records if r.name == "hive_worker"]


def test_mkdtemp_fallito_error_e_loop_continua(girder, run_worker, registry, monkeypatch):
    import tempfile

    girder.add_job("j1", "fake")
    girder.add_job("j2", "fake")
    orig = tempfile.mkdtemp
    calls = []

    def mk(*a, **k):
        calls.append(1)
        if len(calls) == 1:
            raise OSError(28, "No space left")
        return orig(*a, **k)

    monkeypatch.setattr(tempfile, "mkdtemp", mk)
    registry["fake"] = lambda ctx, params: None
    assert run_worker("--max-tasks", "2") == 0
    assert girder.final_statuses("j1") == [ERROR]
    assert girder.final_statuses("j2") == [SUCCESS]


def test_get_di_cancelled_perso_non_fa_fallire_il_job(girder, run_worker, registry, monkeypatch):
    import girder_client

    girder.add_job("j1", "fake")
    orig = girder_client.GirderClient.get

    def get(self, path, *a, **kw):
        if path.startswith("job/"):
            raise ConnectionError("rete")
        return orig(self, path, *a, **kw)

    monkeypatch.setattr(girder_client.GirderClient, "get", get)
    seen = {}
    registry["fake"] = lambda ctx, params: seen.update(c=ctx.cancelled())
    run_worker("--max-tasks", "1")
    assert seen["c"] is False
    assert girder.final_statuses("j1") == [SUCCESS]


# ── timeout ──────────────────────────────────────────────────────────────────


def test_ogni_chiamata_a_girder_ha_un_timeout(girder, run_worker, registry):
    import hive_worker

    girder.add_job("j1", "fake")
    girder.files["a" * 24] = b"abc"

    def run(ctx, params):
        b"".join(ctx.download("a" * 24))
        ctx.progress(1, 2, "x")

    registry["fake"] = run
    run_worker()
    used = {(c.request.method, "/bids_hive/" in c.request.url): c.request.req_kwargs["timeout"]
            for c in girder.rsps.calls}
    assert used == {("GET", True): hive_worker.HTTP_TIMEOUT, ("PUT", False): hive_worker.JOB_TIMEOUT}


def test_heartbeat_si_ferma_oltre_il_timeout_del_job(girder, run_worker, registry, monkeypatch):
    """Thread principale bloccato oltre il timeout: niente piu' PUT, la lease scade e il reaper interviene."""
    import hive_worker

    monkeypatch.setattr(hive_worker, "RUN_GRACE_SECONDS", 0)
    girder.add_job("j1", "fake", timeout=1)
    girder.queue[0]["leaseSeconds"] = 0.3
    beats = []

    def run(ctx, params):
        time.sleep(1.5)
        beats.append(len(girder.puts))
        time.sleep(0.5)
        beats.append(len(girder.puts))

    registry["fake"] = run
    run_worker()
    assert beats[0] > 0 and beats[1] == beats[0]
