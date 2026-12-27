"""Risorse reali del contenitore (cgroup v2, poi v1), non quelle del nodo.

In un pod `os.cpu_count()` e la memoria totale sono quelle della macchina: MRIQC con limite di 4 CPU e
10 GiB ha scelto 16 processi e visto 30 GB (prova su minikube, 2026-12-23). I parametri del manifest con
`limit: cpus` o `limit: memory_gb` prendono da qui il default e il tetto.
"""

import math
import os

CGROUP = "/sys/fs/cgroup"
MEMORY_SHARE = 0.9  # margine per il worker e per i picchi del tool sopra il proprio limite dichiarato


def _read(path):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return None


def cpus(root=CGROUP):
    """CPU utilizzabili: quota del cgroup e affinita' del processo, la minore; almeno 1."""
    found = [len(os.sched_getaffinity(0))] if hasattr(os, "sched_getaffinity") else [os.cpu_count() or 1]
    v2 = _read(f"{root}/cpu.max")  # "max 100000" oppure "400000 100000"
    try:  # un file malformato si ignora: meglio le CPU del nodo che un job fallito
        if v2 and not v2.startswith("max"):
            quota, period = (int(x) for x in v2.split()[:2])
            found.append(math.ceil(quota / period))
        else:
            quota, period = _read(f"{root}/cpu/cpu.cfs_quota_us"), _read(f"{root}/cpu/cpu.cfs_period_us")
            if quota and period and int(quota) > 0:
                found.append(math.ceil(int(quota) / int(period)))
    except (ValueError, ZeroDivisionError):
        pass
    return max(1, min(found))


def memory_gb(root=CGROUP):
    """GB utilizzabili dal tool (90% del limite del cgroup, altrimenti della RAM); None se ignota."""
    limit = None
    raw = _read(f"{root}/memory.max") or _read(f"{root}/memory/memory.limit_in_bytes")
    if raw and raw.isdigit() and int(raw) < 2 ** 60:  # "max" o v1 senza limite (valore enorme): nessun limite
        limit = int(raw)
    try:
        ram = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    except (ValueError, OSError, AttributeError):
        ram = None
    known = [v for v in (limit, ram) if v]
    return round(min(known) * MEMORY_SHARE / 1024 ** 3, 1) if known else None


def _gib(value):
    return round(value / 1024 ** 3, 1)


def memory_limit():
    """Limite di memoria del cgroup v2 in byte; None se assente o "max"."""
    raw = _read(f"{CGROUP}/memory.max")
    return int(raw) if raw and raw.isdigit() else None


def memory_peak():
    """Massimo di memoria usato dal contenitore (byte, page cache compresa); None senza cgroup v2 o kernel < 5.19."""
    raw = _read(f"{CGROUP}/memory.peak")
    return int(raw) if raw and raw.isdigit() else None


def oom_kills():
    """Processi del cgroup uccisi per memoria (`oom_kill` di memory.events); 0 se il file manca."""
    for line in (_read(f"{CGROUP}/memory.events") or "").splitlines():
        key, _, value = line.partition(" ")
        if key == "oom_kill" and value.isdigit():
            return int(value)
    return 0


def describe_memory(limit=None, peak=None):
    """(picco, limite) come testo in GiB. Senza limite del cgroup v2 (o non leggibile) lo si dice."""
    return (f"{_gib(peak)} GiB" if peak else "unknown",
            f"{_gib(limit)} GiB" if limit else "not detected")


def declared_memory_gib():
    """Memoria che il worker dichiara a Girder: il limite del cgroup, altrimenti `WORKER_MEMORY_GB`; None se
    non si sa (Girder allora non filtra i job). Il limite grezzo, non il 90% di `memory_gb`."""
    limit = memory_limit()
    if limit:
        return _gib(limit)
    try:
        value = float(os.environ.get("WORKER_MEMORY_GB") or 0)
    except ValueError:
        return None
    return value if 0 < value < float("inf") else None
