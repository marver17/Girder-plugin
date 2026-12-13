"""
Test F1.b: worker pull DIADEMA (`diadema_worker`), lato client dell'opzione B.
Descrivono il comportamento CORRETTO: finche' il pacchetto non esiste falliscono tutti.
Il server e' simulato a livello HTTP con `responses` (vedi conftest.py): il worker usa il
vero `girder_client.GirderClient`. Il contratto server e' in
`diadema_pipeline/plugin_tests/test_pull_jobs.py` (F1.a).

CONTRATTO DEL WORKER
====================

Pacchetto e dipendenze
    Top-level `diadema-worker/`, modulo `diadema_worker`; dipende solo da `girder_client`
    (mai `girder` server ne' `girder_diadema_pipeline`).

API del modulo
    `diadema_worker.TASKS`        dict `tool_id -> run`; `@diadema_worker.register("tool")`
                                  inserisce la funzione `run(ctx, params)` nel dict.
    `diadema_worker.main(argv=None, *, sleep=time.sleep, clock=time.monotonic) -> int`
                                  entry point del loop (anche `python -m diadema_worker`);
                                  `sleep` e `clock` sono iniettabili per i test. Ritorna 0 a
                                  uscita regolare (max-tasks/max-idle), 2 se manca la
                                  configurazione (nessuna richiesta di rete).

Configurazione
    GIRDER_API_URL  URL dell'API (es. https://host/api/v1), obbligatoria.
    GIRDER_API_KEY  API key del worker; il login e' `authenticate(apiKey=...)`; i claim
                    portano il token di sessione risultante.
    WORKER_CAPS     capacita' separate da virgole (spazi ignorati, vuoto = lista vuota);
                    il claim le invia come `caps` = lista JSON di stringhe.
    --max-tasks N   esce (codice 0) dopo N job gestiti (anche finiti in ERROR o CANCELED).
    --max-idle S    esce (codice 0) quando sono passati almeno S secondi (misurati con
                    `clock`) dall'ultimo job gestito o dall'avvio, senza lavoro.

Loop
    claim (`POST diadema_pipeline/job/claim`) -> se `job` e' null: sleep con backoff e riprova.
    Backoff con jitter: l'n-esimo sleep consecutivo (n da 0) e' in (0, min(60, 2 * 2**n)];
    dopo un job gestito riparte da n = 0. Vale anche per errori di rete (ConnectionError)
    e risposte 5xx al claim: il loop non crasha.
    Il job ha `kwargs = {"tool_id": ..., "folder_id": ..., ...}`: il task e' `TASKS[tool_id]`
    e `params` e' l'intero dict `kwargs`.

Esecuzione di un job
    `run(ctx, params)` e' chiamato con:
      ctx.gc          GirderClient autenticato col token DATI (`dataToken`)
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
    Se `run` solleva: `PUT status=4` (ERROR) con `log` generico, senza testo dell'eccezione,
    percorsi, nomi di file o etichette sub-/ses- (clinical-data-rules); il loop continua.
    Tool sconosciuto: ERROR, il loop continua.
    Cancellato (CANCELED o 401 visti): nessun PUT di stato finale (ne' 3 ne' 4) per quel job.

Solo dati sintetici: nessun dato clinico.
"""

import os

import pytest

from conftest import CANCELED, ERROR, SUCCESS, DATA_TOKEN, JOB_TOKEN, SESSION

def _import():
    import diadema_worker

    return diadema_worker


# ── configurazione e claim ───────────────────────────────────────────────────


def test_registro_e_decoratore(registry):
    dw = _import()

    @dw.register("fake")
    def run(ctx, params):
        pass

    assert dw.TASKS["fake"] is run


def test_senza_configurazione_esce_con_2_senza_rete(girder, clock, monkeypatch):
    dw = _import()
    monkeypatch.delenv("GIRDER_API_KEY", raising=False)
    monkeypatch.delenv("GIRDER_API_URL", raising=False)
    assert dw.main(["--max-tasks", "1"], sleep=clock.sleep, clock=clock.time) == 2
    assert girder.claims == [] and girder.api_key_posts == []


def test_login_con_api_key_e_caps_nel_claim(girder, run_worker, registry, env):
    env.setenv("WORKER_CAPS", "mriqc, gpu ,")
    girder.add_job("j1", "fake")
    registry["fake"] = lambda ctx, params: None
    assert run_worker("--max-tasks", "1") == 0
    assert girder.api_key_posts == ["chiave-sintetica"]
    assert girder.claims[0]["caps"] == ["mriqc", "gpu"]
    assert girder.claims[0]["token"] == SESSION


def test_caps_vuote(girder, run_worker, registry, env):
    env.setenv("WORKER_CAPS", "")
    girder.add_job("j1", "fake")
    registry["fake"] = lambda ctx, params: None
    run_worker("--max-tasks", "1")
    assert girder.claims[0]["caps"] == []


# ── caso nominale ────────────────────────────────────────────────────────────


def test_job_riuscito_progresso_e_token(girder, run_worker, registry):
    girder.add_job("j1", "fake", extra=7)
    visti = {}

    def run(ctx, params):
        visti["params"] = params
        visti["gc_token"] = ctx.gc.token
        ctx.gc.get("item/abc")
        ctx.progress(1, 4, "passo uno")

    registry["fake"] = run
    assert run_worker("--max-tasks", "1") == 0
    assert visti["params"]["tool_id"] == "fake" and visti["params"]["extra"] == 7
    assert visti["gc_token"] == f"{DATA_TOKEN}-j1"
    assert girder.data_calls == [f"{DATA_TOKEN}-j1"]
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


def test_eccezione_porta_a_error_generico_e_il_loop_continua(girder, run_worker, registry):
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
    testo = girder.put_text()
    for vietato in ("sub-", "ses-", "/data", ".nii", "non leggibile", "RuntimeError"):
        assert vietato not in testo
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


# ── loop: max-tasks, max-idle, backoff ──────────────────────────────────────


def test_max_tasks_non_prende_altri_job(girder, run_worker, registry):
    for i in range(3):
        girder.add_job(f"j{i}", "fake")
    registry["fake"] = lambda ctx, params: None
    assert run_worker("--max-tasks", "2") == 0
    assert len(girder.claims) == 2 and len(girder.queue) == 1


def test_max_idle_backoff_con_jitter_e_uscita(girder, run_worker, clock):
    assert run_worker("--max-idle", "600") == 0
    assert len(clock.sleeps) >= 8
    for n, s in enumerate(clock.sleeps):
        assert 0 < s <= min(60, 2 * 2**n)
    assert max(clock.sleeps) <= 60
    assert 600 <= clock.now < 600 + 60


def test_errori_di_rete_e_5xx_sul_claim_non_crashano(girder, run_worker, registry, clock):
    girder.claim_errors = [ConnectionError("rete"), 502, 500]
    girder.add_job("j1", "fake")
    registry["fake"] = lambda ctx, params: None
    assert run_worker("--max-tasks", "1") == 0
    assert len(clock.sleeps) == 3
    assert girder.final_statuses("j1") == [SUCCESS]


def test_backoff_riparte_dopo_un_job(girder, run_worker, registry, clock):
    girder.claim_errors = [ConnectionError("rete")] * 3
    girder.add_job("j1", "fake")
    registry["fake"] = lambda ctx, params: None
    run_worker("--max-tasks", "1")
    assert len(clock.sleeps) == 3
    girder.claim_errors = [ConnectionError("rete")]
    girder.add_job("j2", "fake")
    run_worker("--max-tasks", "1")
    assert 0 < clock.sleeps[3] <= 2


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


def test_claim_401_rifa_il_login(girder, run_worker, registry):
    girder.claim_errors = [401]
    girder.add_job("j1", "fake")
    registry["fake"] = lambda ctx, params: None
    assert run_worker("--max-tasks", "1") == 0
    assert len(girder.api_key_posts) == 2
    assert girder.final_statuses("j1") == [SUCCESS]


def test_claim_403_esce_con_errore(girder, run_worker):
    girder.claim_errors = [403]
    assert run_worker("--max-tasks", "1") == 1


def test_backoff_riparte_dopo_il_job_nella_stessa_esecuzione(girder, run_worker, registry, clock, monkeypatch):
    import random

    monkeypatch.setattr(random, "random", lambda: 0.0)  # sleep = tetto dell'intervallo
    girder.claim_errors = [ConnectionError("x")]
    girder.add_job("j1", "fake")
    girder.add_job("j2", "fake")

    def run(ctx, params):
        if params["tool_id"] == "fake" and not clock.sleeps[1:]:
            girder.claim_errors = [ConnectionError("x")]  # errore prima del secondo job

    registry["fake"] = run
    run_worker("--max-tasks", "2")
    assert clock.sleeps == [2, 2]


def test_finish_400_con_job_cancellato_e_silenzioso(girder, run_worker, registry, caplog):
    girder.add_job("j1", "fake")

    def run(ctx, params):
        girder.cancel("j1")  # il worker non lo ha ancora visto
        girder.put_400.add("j1")

    registry["fake"] = run
    with caplog.at_level("WARNING", logger="diadema_worker"):
        run_worker("--max-tasks", "1")
    assert girder.final_statuses("j1") == [SUCCESS]  # solo il tentativo rifiutato, nessun ERROR
    assert not [r for r in caplog.records if r.name == "diadema_worker"]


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
