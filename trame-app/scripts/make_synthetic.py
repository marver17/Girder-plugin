"""Genera dati SINTETICI (nessun dato paziente) per lo spike T0.

Uso: python make_synthetic.py <cartella_output>

Griglia 256^3 a 1 mm con affine NON banale (rotazione 15 gradi attorno a z, flip di x,
origine fuori centro). Gli oggetti sono posizionati in coordinate RAS note, cosi' la
verifica dell'orientamento e' numerica (RAS -> valore) e non visiva.
"""
import json
import sys
from pathlib import Path

import nibabel as nib
import numpy as np

N = 256
# Etichette FreeSurfer reali (id -> nome in FreeSurferColorLUT)
LABELS = {
    2: "Left-Cerebral-White-Matter", 3: "Left-Cerebral-Cortex", 4: "Left-Lateral-Ventricle",
    10: "Left-Thalamus", 11: "Left-Caudate", 12: "Left-Putamen", 17: "Left-Hippocampus",
    41: "Right-Cerebral-White-Matter", 42: "Right-Cerebral-Cortex", 43: "Right-Lateral-Ventricle",
    49: "Right-Thalamus", 50: "Right-Caudate", 51: "Right-Putamen", 53: "Right-Hippocampus",
    16: "Brain-Stem",
}


def make_affine(zoom=1.0, n=N):
    th = np.deg2rad(15)
    rot = np.array([[np.cos(th), -np.sin(th), 0], [np.sin(th), np.cos(th), 0], [0, 0, 1]])
    flip = np.diag([-1, 1, 1])  # x del voxel punta verso sinistra (LAS-like)
    a = np.eye(4)
    a[:3, :3] = rot @ flip * zoom
    # centro del volume in RAS = (7, -12, 20), non (0,0,0)
    a[:3, 3] = np.array([7, -12, 20]) - a[:3, :3] @ (np.array([n, n, n]) - 1) / 2
    return a


def ras_grid(affine, n):
    ijk = np.stack(np.meshgrid(*[np.arange(n)] * 3, indexing="ij"), -1).reshape(-1, 3)
    return (ijk @ affine[:3, :3].T + affine[:3, 3]).reshape(n, n, n, 3)


def main(out):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    aff = make_affine()
    ras = ras_grid(aff, N)
    c = np.array([7.0, -12.0, 20.0])
    d = ras - c  # coordinate relative al centro, in mm RAS
    x, y, z = d[..., 0], d[..., 1], d[..., 2]

    # "cervello": ellissoide; testa piu' grande. Posizione RAS: x>0 = destra.
    brain = (x / 70) ** 2 + (y / 90) ** 2 + (z / 60) ** 2 < 1
    cortex = brain & ((x / 62) ** 2 + (y / 82) ** 2 + (z / 52) ** 2 >= 1)
    wm = brain & ~cortex
    seg = np.zeros((N, N, N), np.int16)
    seg[wm & (x < 0)] = 2
    seg[wm & (x >= 0)] = 41
    seg[cortex & (x < 0)] = 3
    seg[cortex & (x >= 0)] = 42

    def blob(cx, cy, cz, r):
        return (x - cx) ** 2 + (y - cy) ** 2 + (z - cz) ** 2 < r ** 2

    # strutture pari (L = x<0, R = x>0) con posizioni leggermente diverse per lato
    for lab, (cx, cy, cz, r) in {
        4: (-12, 5, 12, 9), 43: (12, 5, 12, 9), 10: (-14, -12, 5, 8), 49: (14, -12, 5, 8),
        11: (-14, 15, 8, 6), 50: (14, 15, 8, 6), 12: (-26, 6, 2, 8), 51: (26, 6, 2, 8),
        17: (-26, -26, -12, 7), 53: (26, -26, -12, 7), 16: (0, -30, -30, 9),
    }.items():
        seg[blob(cx, cy, cz, r) & brain] = lab

    # T1: intensita' per tessuto + OGGETTO ASIMMETRICO: sfera luminosa (r=6) nell'emisfero
    # DESTRO ANTERIORE SUPERIORE, a RAS = c + (30, 40, 30), e cubetto (8 mm) in
    # SINISTRA POSTERIORE a c + (-30, -40, 0): permettono di distinguere ogni flip.
    t1 = np.zeros((N, N, N), np.float32)
    t1[(x / 85) ** 2 + (y / 105) ** 2 + (z / 75) ** 2 < 1] = 300  # scalpo
    t1[brain] = 700
    t1[wm] = 900
    t1[seg == 4] = 150
    t1[seg == 43] = 150
    t1[blob(30, 40, 30, 6)] = 1500
    t1[(abs(x + 30) < 4) & (abs(y + 40) < 4) & (abs(z) < 4)] = 1500
    rng = np.random.default_rng(0)
    t1 += rng.normal(0, 15, t1.shape).astype(np.float32)
    flair = np.zeros_like(t1)
    flair[brain] = 400
    flair[wm] = 300
    flair[seg == 4] = 50
    flair[seg == 43] = 50
    lesioni = np.zeros((N, N, N), np.uint8)
    for cx, cy, cz, r in [(-20, 20, 22, 4), (22, -15, 25, 5), (-5, 30, 28, 3), (35, 10, 15, 3)]:
        m = blob(cx, cy, cz, r) & wm
        lesioni[m] = 1
        flair[m] = 1100
    flair += rng.normal(0, 10, flair.shape).astype(np.float32)

    nib.save(nib.Nifti1Image(t1.astype(np.int16), aff), out / "T1w.nii.gz")
    nib.save(nib.Nifti1Image(flair.astype(np.int16), aff), out / "FLAIR.nii.gz")
    nib.save(nib.Nifti1Image(seg, aff), out / "aseg.nii.gz")
    nib.save(nib.Nifti1Image(lesioni, aff), out / "lesions.nii.gz")

    # maschera su griglia DIVERSA: 2 mm, 128^3, stesso centro fisico ma affine diversa
    # (stessa rotazione, passo 2 mm); copre la stessa regione delle lesioni
    aff2 = make_affine(zoom=2.0, n=128)
    d2 = ras_grid(aff2, 128) - c
    les2 = np.zeros((128,) * 3, np.uint8)
    for cx, cy, cz, r in [(-20, 20, 22, 4), (22, -15, 25, 5), (-5, 30, 28, 3), (35, 10, 15, 3)]:
        les2[((d2 - [cx, cy, cz]) ** 2).sum(-1) < r ** 2] = 1
    nib.save(nib.Nifti1Image(les2, aff2), out / "lesions_2mm.nii.gz")

    # verita' attesa per i test di orientamento: coordinate RAS -> valore
    (out / "truth.json").write_text(json.dumps({
        "sfera_destra_ant_sup_ras": (c + [30, 40, 30]).tolist(), "sfera_valore_t1": 1500,
        "cubo_sinistra_post_ras": (c + [-30, -40, 0]).tolist(),
        "aseg_left_hippocampus_ras": (c + [-26, -26, -12]).tolist(), "aseg_left_hippocampus_label": 17,
        "aseg_right_hippocampus_ras": (c + [26, -26, -12]).tolist(), "aseg_right_hippocampus_label": 53,
        "labels": LABELS,
    }, indent=1))
    print("scritto in", out, "etichette presenti:", sorted(np.unique(seg).tolist()))


if __name__ == "__main__":
    main(sys.argv[1])
