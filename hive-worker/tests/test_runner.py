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
