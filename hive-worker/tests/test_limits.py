"""Limiti del contenitore (cgroup) come default e tetto dei parametri `limit:` del manifest."""

from types import SimpleNamespace

import pytest

from hive_worker import limits, runner

# catturate all'import, prima che la fixture di conftest le neutralizzi per ogni test
real = SimpleNamespace(cpus=limits.cpus, memory_gb=limits.memory_gb)


def _cgroup(tmp_path, **files):
    for name, text in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return str(tmp_path)


def test_cpus_from_cgroup_v2_quota(tmp_path):
    assert real.cpus(_cgroup(tmp_path, **{"cpu.max": "400000 100000\n"})) == min(4, real.cpus("/nonexistent"))
    assert real.cpus(_cgroup(tmp_path, **{"cpu.max": "150000 100000"})) <= 2  # 1,5 CPU -> 2 processi


def test_cpus_without_quota_is_the_affinity(tmp_path):
    assert real.cpus(_cgroup(tmp_path, **{"cpu.max": "max 100000"})) == real.cpus("/nonexistent") >= 1


def test_cpus_from_cgroup_v1(tmp_path):
    root = _cgroup(tmp_path, **{"cpu/cpu.cfs_quota_us": "200000", "cpu/cpu.cfs_period_us": "100000"})
    assert real.cpus(root) == min(2, real.cpus("/nonexistent"))


def test_memory_is_90_percent_of_the_limit(tmp_path):
    assert real.memory_gb(_cgroup(tmp_path, **{"memory.max": str(10 * 1024 ** 3)})) == pytest.approx(9.0)
    unlimited = real.memory_gb(_cgroup(tmp_path / "u", **{"memory.max": "max"}))
    assert unlimited == real.memory_gb("/nonexistent")  # senza limite: la RAM della macchina


def test_memory_v1_without_limit_is_ignored(tmp_path):
    root = _cgroup(tmp_path, **{"memory/memory.limit_in_bytes": str(2 ** 63 - 4096)})
    assert real.memory_gb(root) == real.memory_gb("/nonexistent")
    limited = _cgroup(tmp_path / "l", **{"memory/memory.limit_in_bytes": str(4 * 1024 ** 3)})
    assert real.memory_gb(limited) == pytest.approx(3.6)


NPROCS = {"type": "integer", "min": 1, "max": 128, "flag": "--nprocs", "optional": True, "limit": "cpus"}
MEM = {"type": "float", "min": 1, "max": 1024, "flag": "--mem-gb", "optional": True, "limit": "memory_gb"}


@pytest.mark.parametrize("sent,expected", [(None, 4), (2, 2), (16, 4)])
def test_cpu_parameter_defaults_to_and_is_capped_by_the_container(monkeypatch, sent, expected):
    monkeypatch.setattr(runner.limits, "cpus", lambda: 4)
    assert runner._within_limits(NPROCS, sent) == expected


def test_memory_parameter(monkeypatch):
    monkeypatch.setattr(runner.limits, "memory_gb", lambda: 9.0)
    assert runner._within_limits(MEM, None) == 9.0 and runner._within_limits(MEM, 32) == 9.0


@pytest.mark.parametrize("found,expected", [(9.9, 9), (14.4, 14), (6.3, 6)])
def test_memory_default_is_whole_gb(monkeypatch, found, expected):
    """Il 90% del limite ha decimali (9.9 a 11Gi): MRIQC li rifiuta, quindi GB interi per difetto."""
    monkeypatch.setattr(runner.limits, "memory_gb", lambda: found)
    value = runner._within_limits(MEM, None)
    assert value == expected and isinstance(value, int)
    assert runner._flag_args({"params": {"mem_gb": MEM}}, {}) == ["--mem-gb", str(expected)]


@pytest.mark.parametrize("sent", [1000, 0, "8", True])
def test_invalid_values_are_not_silently_fixed(monkeypatch, sent):
    monkeypatch.setattr(runner.limits, "cpus", lambda: 4)
    assert runner._within_limits(NPROCS, sent) == sent  # _text lo rifiutera'


def test_flag_args_use_the_container_cpus(monkeypatch):
    monkeypatch.setattr(runner.limits, "cpus", lambda: 4)
    manifest = {"params": {"nprocs": NPROCS}}
    assert runner._flag_args(manifest, {}) == ["--nprocs", "4"]
    assert runner._flag_args(manifest, {"nprocs": 64}) == ["--nprocs", "4"]


def test_malformed_cgroup_files_are_ignored(tmp_path):
    assert real.cpus(_cgroup(tmp_path, **{"cpu.max": "400000"})) == real.cpus("/nonexistent")
    assert real.cpus(_cgroup(tmp_path / "z", **{"cpu.max": "1 0"})) == real.cpus("/nonexistent")
    assert real.memory_gb(_cgroup(tmp_path / "m", **{"memory.max": "lots"})) == real.memory_gb("/nonexistent")


def test_changed_value_is_logged(monkeypatch):
    monkeypatch.setattr(runner.limits, "cpus", lambda: 4)
    lines = []
    ctx = type("Ctx", (), {"log": lambda self, text: lines.append(text), "resources": {}})()
    runner._flag_args({"params": {"nprocs": NPROCS}}, {"nprocs": 64}, ctx)
    assert lines == ["nprocs: 64 -> 4 (worker container limit)\n"]


def test_valori_effettivi_annotati_per_la_provenienza(monkeypatch):
    monkeypatch.setattr(runner.limits, "cpus", lambda: 16)
    monkeypatch.setattr(runner.limits, "memory_gb", lambda: 27.0)
    ctx = type("Ctx", (), {"log": lambda self, text: None, "resources": {}})()
    mem = {"type": "float", "min": 1, "max": 1024, "flag": "--mem-gb", "optional": True, "limit": "memory_gb"}
    runner._flag_args({"params": {"nprocs": NPROCS, "mem_gb": mem}}, {}, ctx)
    assert ctx.resources == {"nprocs": 16, "mem_gb": 27}
