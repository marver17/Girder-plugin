"""Riassunto dei CSV delle statistiche di LST-AI (volumi in mm3 -> mL).

Colonne attese: `Num_Lesions`, `Num_Vox`, `Lesion_Volume` e, nel file annotato, `Region`. Il volume si
controlla contro Num_Vox x voxel della maschera (header NIfTI). DA VERIFICARE sull'immagine vera: un formato
diverso fa fallire il job, mai numeri inventati.
"""

import csv
import gzip
import math
import struct
from pathlib import Path

REGIONS = ("periventricular", "juxtacortical", "subcortical", "infratentorial")


def _voxel_mm3(mask):
    """Volume del voxel da pixdim[1:4] (NIfTI-1 o 2, in mm)."""
    try:
        with gzip.open(mask) as f:
            head = f.read(136)
        for end in "<>":
            size = struct.unpack_from(end + "i", head)[0]
            if size in (348, 540):
                fmt, offset = ("3f", 80) if size == 348 else ("3d", 112)
                volume = abs(math.prod(struct.unpack_from(end + fmt, head, offset)))
                if 0 < volume < math.inf:
                    return volume
    except (OSError, EOFError, struct.error):
        pass
    raise RuntimeError(f"Unreadable mask header: {Path(mask).name}")


def _rows(path, voxel):
    try:
        with open(path, newline="") as f:
            rows = [{k.lower().replace("_", "").strip(): v for k, v in r.items()} for r in csv.DictReader(f)]
        out = [(r.get("region", "").strip().lower(), int(float(r["numlesions"])), float(r["lesionvolume"]),
                float(r["numvox"])) for r in rows]
    except (OSError, KeyError, ValueError, TypeError, AttributeError):
        out = []
    if not out:
        raise RuntimeError(f"Unexpected or missing lesion statistics: {Path(path).name}")
    # mm3 = voxel x volume del voxel; 1% per gli arrotondamenti del CSV
    if not all(math.isclose(volume, n * voxel, rel_tol=0.01, abs_tol=0.01) for _, _, volume, n in out):
        raise RuntimeError(f"unexpected lesion statistics units: {Path(path).name}")
    return [(region, count, volume / 1000) for region, count, volume, _ in out]


def collect(out_dir):
    """{"lesion_count", "total_volume_ml", "metrics": {...}}; le regioni solo se c'e' il file annotato."""
    voxel = _voxel_mm3(Path(out_dir) / "space-flair_seg-lst.nii.gz")  # la annotata ha la stessa griglia
    total = _rows(Path(out_dir) / "lesion_stats.csv", voxel)
    metrics = {"lesion_count": sum(n for _, n, _ in total), "total_volume_ml": round(sum(v for *_, v in total), 4)}
    annotated = Path(out_dir) / "annotated_lesion_stats.csv"
    if annotated.is_file():
        for region, count, volume in _rows(annotated, voxel):
            if region in REGIONS:
                metrics[f"{region}_lesions"] = count
                metrics[f"{region}_volume_ml"] = round(volume, 4)
    return {"lesion_count": metrics["lesion_count"], "total_volume_ml": metrics["total_volume_ml"],
            "metrics": metrics}
