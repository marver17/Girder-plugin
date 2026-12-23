"""Riassunto dei file `stats/*.stats` di FreeSurfer: parser copiati da `bids_hive/tasks/freesurfer.py`
(il worker non dipende dal plugin). Un file illeggibile si salta."""

import logging
from pathlib import Path

log = logging.getLogger("hive_worker")


def _lines(path):
    try:
        return Path(path).read_text(errors="replace").splitlines()
    except OSError as exc:
        log.warning("stats file not read: %s", type(exc).__name__)
        return []


def _global_measures(path):
    """Righe `# Measure Nome, Campo, Descrizione, Valore, Unita'`."""
    measures = {}
    for line in _lines(path):
        parts = [p.strip() for p in line.split(",")]
        if "# Measure" in line and len(parts) >= 4:
            try:
                measures[parts[0].replace("# Measure", "").strip()] = float(parts[3])
            except ValueError:
                pass
    return measures


def _rows(path, columns):
    for line in _lines(path):
        parts = line.split()
        if parts and not line.startswith("#") and len(parts) >= columns:
            yield parts


def _aseg(path):
    """{StructName: volume_mm3}."""
    out = {}
    for p in _rows(path, 5):
        try:
            out[p[4]] = float(p[3])
        except ValueError:
            pass
    return out


def _aparc(path):
    out = {}
    for p in _rows(path, 10):
        try:
            out[p[0]] = {"NumVert": int(p[1]), "SurfArea": int(p[2]), "GrayVol": int(p[3]),
                         "ThickAvg": float(p[4]), "ThickStd": float(p[5])}
        except ValueError:
            pass
    return out


def collect(subject_dir):
    """{"stats": {global, subcortical, cortical}, "metrics": {nome: valore}} (metrics: per il widget)."""
    stats_dir = Path(subject_dir) / "stats"
    stats = {"global": {}, "subcortical": {}, "cortical": {"lh": {}, "rh": {}}}
    aseg = stats_dir / "aseg.stats"
    if aseg.exists():
        stats["global"].update(_global_measures(aseg))
        stats["subcortical"] = _aseg(aseg)
    for hemi in ("lh", "rh"):
        dk = stats_dir / f"{hemi}.aparc.stats"
        if dk.exists():
            stats["cortical"][hemi]["DK"] = _aparc(dk)
            stats["global"].update({f"{hemi}_{k}": v for k, v in _global_measures(dk).items()})
        destrieux = stats_dir / f"{hemi}.aparc.a2009s.stats"
        if destrieux.exists():
            stats["cortical"][hemi]["Destrieux"] = _aparc(destrieux)
    return {"stats": stats, "metrics": {**stats["global"], **stats["subcortical"]}}
