"""Bug #62/#66: OOM visto dai file del cgroup v2, picco di memoria, worker ucciso insieme al tool."""

import json
import stat
from pathlib import Path

import pytest

import hive_worker as dw
from hive_worker import limits

GIB = 1024 ** 3


@pytest.fixture
def cgroup(tmp_path, monkeypatch):
    root = tmp_path / "cgroup"
    root.mkdir()
    (root / "memory.max").write_text(str(45 * GIB))
    (root / "memory.peak").write_text(str(int(25.4 * GIB)))
    (root / "memory.events").write_text("low 0\noom 0\noom_kill 0\n")
    monkeypatch.setattr(limits, "CGROUP", str(root))
    return root


def _kill(root):
    (root / "memory.events").write_text("low 0\noom 1\noom_kill 1\n")


def _run(girder, registry, task, **kwargs):
    registry["fake"] = task
    girder.add_job("j1", "fake", **kwargs)
    dw._handle("http://girder.test/api/v1", girder.queue.pop(0))
    return "".join(p["params"].get("log", "") for p in girder.puts)


def test_oom_kill_del_tool_chiude_in_errore_con_limite_e_picco(girder, registry, cgroup):
    def run(ctx, params):
        _kill(cgroup)
        raise RuntimeError("recon-all failed (exit 1)")

    text = _run(girder, registry, run)
    final = [p["params"] for p in girder.puts if "status" in p["params"]][-1]
    assert girder.final_statuses("j1") == [dw.ERROR]
    assert final["progressMessage"] == "Out of memory: limit 45.0 GiB, peak 25.4 GiB"
    assert final["progressMessage"] in text and "exit 1" in text


def test_senza_oom_il_messaggio_resta_quello_del_tool(girder, registry, cgroup):
    def run(ctx, params):
        raise RuntimeError("recon-all failed (exit 1)")

    text = _run(girder, registry, run)
    assert "Out of memory" not in text and "exit 1" in text
    assert "memory peak 25.4 GiB (limit 45.0 GiB)" in text


def test_job_riuscito_scrive_il_picco_nel_log_e_nei_risultati(girder, registry, cgroup):
    text = _run(girder, registry, lambda ctx, params: {"results": {"x": 1}, "items": {}})
    assert girder.final_statuses("j1") == [dw.SUCCESS]
    assert "memory peak 25.4 GiB (limit 45.0 GiB)" in text
    assert girder.results_posts[0]["payload"]["results"] == {"x": 1, "memory_peak_gib": 25.4}


def test_senza_cgroup_v2_nessun_errore_e_nessuna_riga(girder, registry, tmp_path, monkeypatch):
    monkeypatch.setattr(limits, "CGROUP", str(tmp_path / "assente"))
    text = _run(girder, registry, lambda ctx, params: {"results": {"x": 1}, "items": {}})
    assert girder.final_statuses("j1") == [dw.SUCCESS] and "memory" not in text
    assert girder.results_posts[0]["payload"]["results"] == {"x": 1}


def test_marcatore_riservato_durante_il_job_e_sparito_dopo(girder, registry, cgroup):
    seen = []

    def run(ctx, params):
        marker = Path(ctx.tmpdir) / dw.MARKER
        seen.append((marker, stat.S_IMODE(marker.stat().st_mode), json.loads(marker.read_text())))

    text = _run(girder, registry, run)
    marker, mode, data = seen[0]
    assert mode == 0o600 and data["id"] == "j1" and data["token"] == "tok-job-j1" and data["limit"] == 45 * GIB
    assert not marker.exists() and "tok-job-j1" not in text


def _leftover(tmp_path, monkeypatch, boot=None):
    monkeypatch.setattr(dw.tempfile, "tempdir", str(tmp_path))
    d = tmp_path / "diadema-dead"
    d.mkdir()
    (d / dw.MARKER).write_text(json.dumps(
        {"id": "j1", "token": "tok-job-j1", "boot_id": boot or dw._boot_id(), "limit": 45 * GIB}))
    return d


def test_al_riavvio_il_job_del_worker_ucciso_va_in_errore(girder, tmp_path, monkeypatch):
    girder.add_job("j1", "fake")
    d = _leftover(tmp_path, monkeypatch)
    assert dw._purge_job_dirs("http://girder.test/api/v1") is True
    put = girder.puts[-1]
    assert put["token"] == "tok-job-j1" and int(put["params"]["status"]) == dw.ERROR
    assert put["params"]["progressMessage"] == "Out of memory (worker killed, probably for lack of memory): limit 45.0 GiB"
    assert "tok-job-j1" not in put["params"]["log"] and not d.exists() and girder.releases == []


def test_nodo_riavviato_il_job_si_rilascia(girder, tmp_path, monkeypatch):
    girder.add_job("j1", "fake")
    d = _leftover(tmp_path, monkeypatch, boot="un-altro-avvio")
    assert dw._purge_job_dirs("http://girder.test/api/v1") is False
    assert [r["job"] for r in girder.releases] == ["j1"] and girder.final_statuses("j1") == []
    assert not d.exists()


def test_token_revocato_o_marcatore_rotto_non_fermano_l_avvio(girder, tmp_path, monkeypatch):
    girder.add_job("j1", "fake")
    girder.put_401.add("j1")
    d = _leftover(tmp_path, monkeypatch)
    broken = tmp_path / "diadema-broken"
    broken.mkdir()
    (broken / dw.MARKER).write_text("{")
    assert dw._purge_job_dirs("http://girder.test/api/v1") is True
    assert not d.exists() and not broken.exists()


@pytest.mark.parametrize("max_jobs,polls", [("1", 0), ("", 1)])
def test_dopo_il_rapporto_il_worker_a_un_solo_job_esce_senza_claim(girder, env, monkeypatch, tmp_path,
                                                                   max_jobs, polls):
    girder.add_job("j1", "fake")
    _leftover(tmp_path, monkeypatch)
    calls = []
    env.setenv("WORKER_MODE", "pull")
    monkeypatch.setattr(dw, "_internal_host", lambda host: True)
    env.setenv("WORKER_MAX_JOBS", max_jobs)
    monkeypatch.setattr(dw, "poll", lambda *a, **k: calls.append(k) or 0)
    monkeypatch.setattr(dw.signal, "signal", lambda *a: None)
    assert dw.main() == 0 and len(calls) == polls


@pytest.mark.parametrize("raw,env_gb,expected", [
    (str(45 * GIB), None, 45.0), ("max", "24", 24.0), ("max", None, None), (str(45 * GIB), "24", 45.0),
    ("max", "tanta", None),
])
def test_memoria_dichiarata_a_girder(cgroup, monkeypatch, raw, env_gb, expected):
    (cgroup / "memory.max").write_text(raw)
    if env_gb:
        monkeypatch.setenv("WORKER_MEMORY_GB", env_gb)
    else:
        monkeypatch.delenv("WORKER_MEMORY_GB", raising=False)
    assert limits.declared_memory_gib() == expected


def test_versione_con_ritentativo_e_ripiego_sull_immagine(monkeypatch):
    calls = []

    def run(cmd, **kw):
        calls.append(kw["timeout"])
        raise dw.subprocess.TimeoutExpired(cmd, kw["timeout"])

    monkeypatch.setattr(dw.subprocess, "run", run)
    monkeypatch.delenv("WORKER_TOOL_VERSION", raising=False)
    assert dw.run_version(["x", "--version"]) == "unknown" and calls == [120, 120]
    monkeypatch.setenv("WORKER_TOOL_VERSION", "26.1.1")
    assert dw.run_version(["x", "--version"]) == "26.1.1"


def test_immagine_del_worker_nei_risultati(girder, registry, monkeypatch):
    monkeypatch.setenv("WORKER_IMAGE", "reg.example.org/w@sha256:abc")
    _run(girder, registry, lambda ctx, params: {"results": {}, "items": {}})
    assert girder.results_posts[0]["payload"]["results"] == {"container_image": "reg.example.org/w@sha256:abc"}


@pytest.mark.parametrize("limits_known", [True, False])
def test_mriqc_python_riceve_i_limiti_del_contenitore(girder, registry, monkeypatch, limits_known):
    """Senza manifest approvato MRIQC girerebbe sulle CPU e la memoria del nodo."""
    from hive_worker import mriqc

    if limits_known:
        monkeypatch.setattr(limits, "cpus", lambda: 4)
        monkeypatch.setattr(limits, "memory_gb", lambda: 14.4)
    seen = []

    def popen(cmd, **kw):
        seen.append(cmd)
        raise RuntimeError("stop")

    monkeypatch.setattr(mriqc.subprocess, "Popen", popen)
    monkeypatch.setattr(mriqc, "tool_version", lambda name: "26.1.1")
    girder.files["b" * 24] = b"\x1f\x8b"
    _run(girder, registry, mriqc.run, participant_label="001",
         inputs=[{"item_id": "a" * 24, "file_id": "b" * 24, "modality": "T1w", "datatype": "anat"}])
    assert (seen[0][-4:] == ["--nprocs", "4", "--mem-gb", "14"]) is limits_known
    assert ("--nprocs" in seen[0]) is limits_known


def test_le_risorse_effettive_vanno_nei_risultati(girder, registry):
    def run(ctx, params):
        ctx.resources["nprocs"] = 16
        return {"results": {}, "items": {}}

    _run(girder, registry, run)
    assert girder.results_posts[0]["payload"]["results"] == {"resources": {"nprocs": 16}}


@pytest.mark.parametrize("failure", [503, "connessione"])
def test_rapporto_fallito_il_worker_a_un_solo_job_non_prende_altro(girder, env, monkeypatch, tmp_path, failure):
    def put(self, method, **params):
        raise dw.girder_client.HttpError(503, "x", "u", "put") if failure == 503 else ConnectionError()

    d = _leftover(tmp_path, monkeypatch)
    calls = []
    env.setenv("WORKER_MODE", "pull")
    env.setenv("WORKER_MAX_JOBS", "1")
    monkeypatch.setattr(dw, "_internal_host", lambda host: True)
    monkeypatch.setattr(dw.Context, "_call", put)
    monkeypatch.setattr(dw, "poll", lambda *a, **k: calls.append(k) or 0)
    monkeypatch.setattr(dw.signal, "signal", lambda *a: None)
    assert dw.main() == 0 and not calls and not d.exists()
