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
