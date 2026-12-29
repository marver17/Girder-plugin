"""Un tool nuovo e' solo un manifest: due comandi di una suite finta (fixtures/suite/), letti da
WORKER_MANIFEST_DIR ed eseguiti dal runner generico. Il lato Girder sta in bids_hive/plugin_tests."""

import functools
import os
import subprocess
import sys
from pathlib import Path

import pytest

import hive_worker as dw
from hive_worker import limits, runner
from test_mriqc import F_T1, I_T1, NII_GZ

ROOT = Path(__file__).resolve().parents[1]
SUITE = Path(__file__).parent / "fixtures" / "suite"
MANIFESTS = runner.load_manifests(SUITE)
STEM = "sub-001_ses-01_acq-mprage"


def _run_job(girder, run_worker, registry, monkeypatch, tool):
    manifest = MANIFESTS[tool]
    monkeypatch.setattr(runner, "POLL_SECONDS", 0.05)
    registry[tool] = functools.partial(runner.run_manifest, manifest=manifest)
    girder.files[F_T1] = NII_GZ
    girder.add_job("j1", tool, participant_label="001", session_label="01", session_id="a" * 24, timeout=60,
                   manifest_digest=runner.digest(manifest), inputs=[
                       {"item_id": I_T1, "file_id": F_T1, "role": "t1w", "modality": "T1w", "datatype": "anat",
                        "stem": f"{STEM}_T1w"}])
    run_worker()
    assert girder.final_statuses("j1") == [dw.SUCCESS], girder.put_text()
    return {d["name"]: d for d in girder.derivatives}


def test_worker_manifest_dir_offre_solo_i_manifest_dell_immagine():
    code = ("import hive_worker as dw, hive_worker.__main__;"
            "assert sorted(dw.TASKS) == ['toybox-copy', 'toybox-mask'], dw.TASKS")
    env = dict(os.environ, PYTHONPATH=str(ROOT), WORKER_MANIFEST_DIR=str(SUITE))
    r = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[-800:]


def test_nomi_dalle_entita_thread_e_comando_mascherato(girder, run_worker, registry, monkeypatch):
    monkeypatch.setattr(limits, "cpus", lambda root=None: 3)
    monkeypatch.delenv("OMP_NUM_THREADS", raising=False)
    monkeypatch.setenv("ITK_GLOBAL_DEFAULT_NUMBER_OF_THREADS", "7")  # fissata dall'immagine: resta
    up = _run_job(girder, run_worker, registry, monkeypatch, "toybox-copy")
    names = {f"{STEM}_desc-copy_T1w.nii.gz", f"{STEM}_desc-copy_T1w.json", f"{STEM}_desc-threads_T1w.txt"}
    assert names <= set(up) and {up[n]["datatype"] for n in names} == {"anat"}
    assert up[f"{STEM}_desc-threads_T1w.txt"]["body"] == b"3 7\n"
    logged = "".join(p["params"].get("log", "") for p in girder.puts)
    command = next(line for line in logged.splitlines() if line.startswith("Command:"))
    assert "001" not in command and "mprage" not in command and "sub-***_ses-***" in command


def test_un_json_del_manifest_vince_sul_sidecar_generato(girder, run_worker, registry, monkeypatch):
    up = _run_job(girder, run_worker, registry, monkeypatch, "toybox-mask")
    sidecar = f"{STEM}_desc-brain_mask.json"
    assert [d["name"] for d in girder.derivatives].count(sidecar) == 1 and up[sidecar]["body"] == b"{}\n"


@pytest.mark.parametrize("cli", ["3dSkullStrip", "'@SSwarper'", "antsBrainExtraction.sh"])
def test_nomi_di_comando_veri_accettati(tmp_path, cli):
    text = (SUITE / "toybox-copy.yaml").read_text()
    (tmp_path / "x.yaml").write_text(text.replace("cli: ToyCopy", f"cli: {cli}"))
    assert runner.load_manifests(tmp_path)["toybox-copy"]["cli"] == cli.strip("'")


@pytest.mark.parametrize("old,new", [
    ("cli: ToyCopy", "cli: 'Toy Copy'"),
    ("cli: ToyCopy", "cli: bin/toy"),
    ("id: toybox,", "id: 'Toy Box',"),
    ("group: bias-correction", "group: Preprocessing"),
    ("advanced: true", "advanced: yes please"),
    ('"{entities}_desc-copy_{suffix}.nii.gz"', '"x_{entities}.nii.gz"'),
    ('"{entities}_desc-copy_{suffix}.nii.gz"', '"desc-{session}_T1w.nii.gz"'),
    ('"{entities}_desc-copy_{suffix}.nii.gz"', '"desc-copy_T1w.py"'),
    ('"{work_dir}/{subject}"', '"{entities}"'),
])
def test_campi_nuovi_non_validi_bloccano_il_caricamento(tmp_path, old, new):
    text = (SUITE / "toybox-copy.yaml").read_text()
    assert old in text
    (tmp_path / "x.yaml").write_text(text.replace(old, new))
    with pytest.raises(ValueError):
        runner.load_manifests(tmp_path)


def test_cartella_mancante_o_tool_doppio_bloccano_il_caricamento(tmp_path):
    with pytest.raises(ValueError, match="not found"):
        runner.load_manifests(tmp_path / "nope")
    for name in ("a.yaml", "b.yaml"):
        (tmp_path / name).write_text((SUITE / "toybox-mask.yaml").read_text())
    with pytest.raises(ValueError, match="twice"):
        runner.load_manifests(tmp_path)


def test_thread_solo_per_i_comandi_di_una_suite(monkeypatch):
    monkeypatch.setattr(limits, "cpus", lambda root=None: 3)
    for name in runner.THREAD_VARS:
        monkeypatch.delenv(name, raising=False)
    assert runner._thread_env(MANIFESTS["toybox-copy"]) == dict.fromkeys(runner.THREAD_VARS, "3")
    for tool in ("mriqc", "mriqc-group", "lstai", "bids-validator", "freesurfer"):  # risultati invariati
        assert runner._thread_env(runner.MANIFESTS[tool]) == {}, tool


def test_impronte_dei_manifest_di_serie():
    """Un'impronta che cambia obbliga l'admin a Test + Approve: qui solo se voluto, e scritto nel CHANGELOG."""
    assert {t: runner.digest(m) for t, m in runner.MANIFESTS.items()} == {
        "bids-validator": "04f76e053162d69ae6b5e3ac3a3781a56bfda66179f6d0a338ca34b88a9ffb3d",
        "freesurfer": "4833a1812f1f90220aaf4111c93a84a434a4d24550ed68bb3191311b464e6ee3",
        "lstai": "ca1f78a296a10e9299a1b8438091237ffb11c01394f2252530fc68d24952d110",
        "mriqc": "9e1878b861b2f66b96af04c524254cedceb09b9c31489e308bfbb561ed5f4ef5",
        "mriqc-group": "49729d956c94a2c74a187b942108edd8a38ffcde60c4a7782d19723027444ac5",
    }


def test_advanced_non_cambia_l_impronta():
    manifest = runner.MANIFESTS["lstai"]
    marked = {**manifest, "params": {n: {**p, "advanced": True} for n, p in manifest["params"].items()}}
    assert runner.digest(marked) == runner.digest(manifest) and "advanced" in marked["params"]["threshold"]
