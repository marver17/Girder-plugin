"""Test F1.h: manifest YAML e runner generico (la parita' con mriqc.py e' in test_mriqc.py)."""

import functools
import os
import subprocess
import sys
from pathlib import Path

import pytest

import hive_worker as dw
from hive_worker import runner

ROOT = Path(__file__).resolve().parents[1]


def test_avvio_registra_mriqc_col_runner_generico_e_ripiego_python():
    code = ("import hive_worker as dw, hive_worker.__main__, hive_worker.mriqc as py, hive_worker.runner as r;"
            "t = dw.TASKS['mriqc']; assert t.func is r.run_manifest and t.keywords['manifest']['tool'] == 'mriqc';"
            "assert t.keywords['fallback'] is py.run")
    env = dict(os.environ, PYTHONPATH=str(ROOT))
    r = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[-500:]


def test_manifest_non_approvato_usa_il_task_python():
    calls = []
    out = runner.run_manifest("ctx", {"inputs": []}, runner.MANIFESTS["mriqc"],
                              fallback=lambda ctx, p: calls.append(p) or "py")
    assert out == "py" and calls == [{"inputs": []}]


def test_manifest_non_approvato_senza_ripiego_e_errore():
    with pytest.raises(RuntimeError, match="not approved"):
        runner.run_manifest("ctx", {}, runner.MANIFESTS["mriqc"])


def test_runner_python_lascia_il_task_esistente(registry):
    legacy = lambda ctx, params: None  # noqa: E731
    registry["mriqc"] = legacy
    runner.install({"mriqc": {**runner.MANIFESTS["mriqc"], "runner": "python"}})
    assert registry["mriqc"] is legacy


@pytest.mark.parametrize("bad", [
    "command: [x, '{secret}']\nresults: {per_input: {derivatives: ['*']}}",
    "command: [x]\nresults: {per_input: {derivatives: ['{0}.html']}}",
    "command: [x]\nresults: {per_input: {derivatives: ['../*.html']}}",
    "command: [x]\nresults: {per_input: {derivatives: ['*'], metrics: '/etc/*.json'}}",
])
def test_manifest_non_valido_blocca_il_caricamento(tmp_path, bad):
    (tmp_path / "x.yaml").write_text("tool: x\n" + bad + "\n")
    with pytest.raises(ValueError):
        runner.load_manifests(tmp_path)


def test_contenuto_diverso_da_quello_approvato_error_senza_avviare_il_tool(girder, run_worker, registry,
                                                                         monkeypatch):
    started = []
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: started.append(a))
    registry["mriqc"] = functools.partial(runner.run_manifest, manifest=runner.MANIFESTS["mriqc"])
    girder.add_job("j1", "mriqc", participant_label="001", timeout=60, manifest_digest="0" * 64,
                   inputs=[{"item_id": "a" * 24, "file_id": "b" * 24, "modality": "T1w", "datatype": "anat"}])
    run_worker()
    assert started == [] and girder.downloads == []
    assert girder.final_statuses("j1") == [dw.ERROR]
    assert "approve it again" in "".join(p["params"].get("log", "") for p in girder.puts)


def test_worker_tools_limita_i_tool_offerti():
    """WORKER_TOOLS: l'immagine di bids-validator non offre mriqc (non ne ha il binario)."""
    code = "import hive_worker as dw, hive_worker.__main__; assert sorted(dw.TASKS) == ['bids-validator'], dw.TASKS"
    env = dict(os.environ, PYTHONPATH=str(ROOT), WORKER_TOOLS="bids-validator")
    r = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[-500:]


_TOY = {
    "tool": "toy", "title": "Toy", "inputs": {"mode": "all_matching", "modalities": ["T1w"], "layout": "bids"},
    "params": {"level": {"type": "enum", "values": ["low", "high"], "default": "low"},
               "n_iter": {"type": "integer", "default": 3, "min": 1, "max": 10},
               "verbose": {"type": "boolean", "default": False}},
    "command": [sys.executable, "-c", "import sys; print(sys.argv[1:])", "{level}", "--n={n_iter}", "{verbose}"],
    "results": {"per_input": {"derivatives": ["*.none"]}},
}


@pytest.mark.parametrize("sent,argv", [
    ({"level": "high", "verbose": True}, "['high', '--n=3', 'true']"),
    ({"level": "high; rm -rf /"}, None),
    ({"n_iter": "1; ls"}, None),
])
def test_parametri_generici_come_argomenti_singoli(girder, run_worker, registry, monkeypatch, sent, argv):
    monkeypatch.setattr(runner, "POLL_SECONDS", 0.05)
    registry["toy"] = functools.partial(runner.run_manifest, manifest=_TOY)
    girder.files["b" * 24] = b"\x1f\x8b"  # contenuto finto, gia` gzip
    girder.add_job("j1", "toy", participant_label="001", timeout=60, params=sent,
                   manifest_digest=runner.digest(_TOY),
                   inputs=[{"item_id": "a" * 24, "file_id": "b" * 24, "modality": "T1w", "datatype": "anat"}])
    run_worker()
    log = "".join(p["params"].get("log", "") for p in girder.puts)
    if argv:
        assert argv in log and girder.final_statuses("j1") == [dw.SUCCESS], log
    else:
        assert "toy finished" not in log and girder.final_statuses("j1") == [dw.ERROR]


def test_load_manifests_accetta_i_parametri_del_manifest(tmp_path):
    import yaml

    (tmp_path / "toy.yaml").write_text(yaml.safe_dump(_TOY))
    assert set(runner.load_manifests(tmp_path)) == {"toy"}


_NUM = {"params": {"n_iter": {"type": "integer", "default": 3, "min": 1, "max": 10},
                   "ratio": {"type": "float", "default": 0.5, "min": 0, "max": 1}}}


@pytest.mark.parametrize("sent", [{"n_iter": 0}, {"n_iter": 11}, {"ratio": 1.5}, {"ratio": float("nan")},
                                  {"n_iter": True}])
def test_parametri_numerici_fuori_limite_rifiutati(sent):
    """Job accodato col manifest vecchio e consegnato dopo una riapprovazione piu' stretta."""
    with pytest.raises(ValueError, match="invalid parameter"):
        runner._param_args(_NUM, sent)


@pytest.mark.parametrize("value,text", [(1e-7, "0.0000001"), (0.25, "0.25"), (1, "1"), (0.0, "0"), (1.0, "1")])
def test_float_senza_notazione_scientifica(value, text):
    assert runner._param_args(_NUM, {"ratio": value})["ratio"] == text
