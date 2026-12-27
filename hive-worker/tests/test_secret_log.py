"""Segreto del worker fuori dalla portata del tool e log del job non perso su un PUT fallito (#68)."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

import hive_worker as dw

ROOT = Path(__file__).resolve().parents[1]
SECRET = "s" * 40


def test_segreto_da_file_letto_e_cancellato(tmp_path, monkeypatch):
    path = tmp_path / "secret"
    path.write_text(SECRET + "\n")
    monkeypatch.setenv("WORKER_SECRET_FILE", str(path))
    monkeypatch.setenv("WORKER_SECRET", "x" * 40)
    assert dw.load_secret() == SECRET and not path.exists()
    assert not {"WORKER_SECRET", "WORKER_SECRET_FILE"} & set(dw.clean_env())


def test_segreto_dall_ambiente_con_avviso(env, caplog):
    env.delenv("WORKER_SECRET_FILE", raising=False)
    assert dw.load_secret() == "s" * 40 and "WORKER_SECRET_FILE" in caplog.text and "ssss" not in caplog.text


def test_main_usa_il_segreto_gia_letto(env, monkeypatch):
    calls = []
    env.setenv("WORKER_MODE", "pull")
    env.delenv("WORKER_SECRET")
    monkeypatch.setattr(dw, "_internal_host", lambda host: True)
    monkeypatch.setattr(dw.signal, "signal", lambda *a: None)
    monkeypatch.setattr(dw, "_purge_job_dirs", lambda url: False)
    monkeypatch.setattr(dw, "poll", lambda url, secret, **k: calls.append(secret) or 0)
    assert dw.main(secret=SECRET) == 0 and calls == [SECRET]


@pytest.mark.parametrize("marker,code", [(True, 0), (False, 2)])
def test_riavvio_senza_piu_il_file_del_segreto_segnala_il_job(girder, env, monkeypatch, tmp_path, marker, code):
    """Il file e' cancellato e l'initContainer non riparte: il job ucciso va comunque segnalato (col job token)."""
    from test_oom import _leftover

    monkeypatch.setattr(dw.tempfile, "tempdir", str(tmp_path))
    girder.add_job("j1", "fake")
    if marker:
        _leftover(tmp_path, monkeypatch)
    env.delenv("WORKER_SECRET")
    env.setenv("WORKER_SECRET_FILE", str(tmp_path / "gone"))
    env.setenv("WORKER_MODE", "pull")
    monkeypatch.setattr(dw, "_internal_host", lambda host: True)
    assert dw.main() == code
    assert girder.final_statuses("j1") == ([dw.ERROR] if marker else [])


@pytest.mark.skipif(not sys.platform.startswith("linux") or os.geteuid() == 0, reason="solo Linux, non root")
@pytest.mark.parametrize("name", ["environ", "mem"])
def test_il_tool_non_legge_la_memoria_ne_l_ambiente_del_worker(name):
    child = f"import os; open(f'/proc/{{os.getppid()}}/{name}', 'rb')"
    code = ("import subprocess, sys, hive_worker as dw; dw.protect_process();"
            f"r = subprocess.run([sys.executable, '-c', {child!r}], capture_output=True, text=True);"
            "sys.exit(0 if 'PermissionError' in r.stderr else 1)")
    r = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env={**os.environ, "PYTHONPATH": str(ROOT)})
    assert r.returncode == 0


# ── #68 ──────────────────────────────────────────────────────────────────────


class _Girder:
    """PUT sul job che falliscono le prime `fail` volte (rete o 5xx)."""

    def __init__(self, fail, error):
        self.fail, self.error, self.accepted = fail, error, []

    def sendRestRequest(self, method, path, data=None, **kw):
        if self.fail:
            self.fail -= 1
            raise self.error
        self.accepted.append(data)
        return {"status": 2}

    def text(self):
        return "".join(p.get("log", "") for p in self.accepted)


def _ctx(tmp_path, monkeypatch, fail, error=None):
    monkeypatch.setattr(dw.time, "sleep", lambda s: None)
    ctx = dw.Context("http://girder.test/api/v1", {"_id": "j1"}, "t", str(tmp_path))
    ctx._jobgc = _Girder(fail, error or dw.girder_client.HttpError(502, "x", "u", "put"))
    return ctx


@pytest.mark.parametrize("error", [None, ConnectionError()])
def test_log_ritentato_subito(tmp_path, monkeypatch, error):
    ctx = _ctx(tmp_path, monkeypatch, fail=2, error=error)
    ctx.log("MRIQC finished\n")
    assert ctx._jobgc.text() == "MRIQC finished\n"


def test_log_tenuto_in_coda_finche_girder_non_risponde(tmp_path, monkeypatch):
    ctx = _ctx(tmp_path, monkeypatch, fail=1000)
    with ctx.open_tool_log() as f:
        f.write(b"riga uno\n")
    ctx.flush_tool_log()
    ctx.progress(20, 100, "fase")
    ctx._jobgc.fail = 0
    ctx.log("riga finale\n")
    ctx.finish(dw.SUCCESS)
    assert ctx._jobgc.text() == "riga uno\nfase\nriga finale\n"
    assert int(ctx._jobgc.accepted[-1]["status"]) == dw.SUCCESS


def test_la_coda_parte_a_blocchi_prima_dello_stato_finale(tmp_path, monkeypatch):
    monkeypatch.setattr(dw, "LOG_CHUNK", 4)
    ctx = _ctx(tmp_path, monkeypatch, fail=1000)
    ctx.log("abcdefgh")
    ctx._jobgc.fail = 0
    ctx.finish(dw.ERROR, "Error\n")
    assert [p.get("log") for p in ctx._jobgc.accepted] == ["abcd", "efgh", "Error\n"]


def test_le_righe_non_mandate_viaggiano_con_lo_stato_finale(tmp_path, monkeypatch):
    ctx = _ctx(tmp_path, monkeypatch, fail=1000)
    ctx.log("riga finale\n")
    ctx._jobgc.fail = 1 + len(dw.LOG_RETRY)  # fallisce tutto `_flush_log`, poi Girder risponde
    ctx.finish(dw.ERROR, "Error\n")
    assert [p.get("log") for p in ctx._jobgc.accepted] == ["riga finale\nError\n"]
    assert int(ctx._jobgc.accepted[0]["status"]) == dw.ERROR
