"""Contorni di una sezione assiale di MNI152NLin2009cAsym (HPND-MNI) come SVG a linee.

Uso: python -I brain-from-mni.py <cartella del template> <z in mm> <svg di uscita>
Marching squares in numpy (niente scikit-image), catene di segmenti, semplificazione Douglas-Peucker.
"""
import sys

import nibabel as nib
import numpy as np

tpl, z_mm, out = sys.argv[1], float(sys.argv[2]), sys.argv[3]
name = "tpl-MNI152NLin2009cAsym_res-01_"


def load(suffix):
    img = nib.load(f"{tpl}/{name}{suffix}.nii.gz")
    ijk = np.linalg.inv(img.affine) @ np.array([0, 0, z_mm, 1])
    k = int(round(ijk[2]))
    data = np.asarray(img.dataobj[:, :, k], dtype=float)
    return data, img.affine


def smooth(a, n=1):
    for _ in range(n):
        p = np.pad(a, 1, mode="edge")
        a = (p[1:-1, 1:-1] * 4 + p[:-2, 1:-1] + p[2:, 1:-1] + p[1:-1, :-2] + p[1:-1, 2:]) / 8
    return a


def marching(a, level):
    """Segmenti dell'isolinea a 'level' sulla griglia (i, j)."""
    segs = []
    h, w = a.shape
    for i in range(h - 1):
        for j in range(w - 1):
            v = (a[i, j], a[i + 1, j], a[i + 1, j + 1], a[i, j + 1])
            c = [(i, j), (i + 1, j), (i + 1, j + 1), (i, j + 1)]
            pts = []
            for e in range(4):
                p, q = v[e], v[(e + 1) % 4]
                if (p >= level) != (q >= level):
                    t = (level - p) / (q - p)
                    (i0, j0), (i1, j1) = c[e], c[(e + 1) % 4]
                    pts.append((round(i0 + t * (i1 - i0), 4), round(j0 + t * (j1 - j0), 4)))
            if len(pts) == 2:
                segs.append((pts[0], pts[1]))
            elif len(pts) == 4:  # sella: due segmenti
                segs.append((pts[0], pts[1]))
                segs.append((pts[2], pts[3]))
    return segs


def chain(segs):
    nbr = {}
    for a, b in segs:
        nbr.setdefault(a, []).append(b)
        nbr.setdefault(b, []).append(a)
    seen, lines = set(), []
    for start in list(nbr):
        if start in seen:
            continue
        line, cur, prev = [start], start, None
        seen.add(start)
        while True:
            nxt = [p for p in nbr[cur] if p != prev and p not in seen]
            if not nxt:
                if len(line) > 2 and start in nbr[cur]:
                    line.append(start)
                break
            prev, cur = cur, nxt[0]
            seen.add(cur)
            line.append(cur)
        lines.append(np.array(line))
    return lines


def rdp(p, eps):
    if len(p) < 3:
        return p
    a, b = p[0], p[-1]
    d = b - a
    n = np.hypot(*d)
    dist = np.abs(d[0] * (p - a)[:, 1] - d[1] * (p - a)[:, 0]) / n if n else np.hypot(*(p - a).T)
    k = int(np.argmax(dist))
    if dist[k] > eps:
        return np.vstack([rdp(p[: k + 1], eps)[:-1], rdp(p[k:], eps)])
    return np.array([a, b])


def curve(p):
    """Catmull-Rom come Bezier cubiche: contorni morbidi senza spezzate."""
    closed = np.allclose(p[0], p[-1])
    q = np.vstack([p[-2:-1], p, p[1:2]]) if closed else np.vstack([p[:1], p, p[-1:]])
    f = lambda v: f"{v[1]:.1f} {v[0]:.1f}"
    out = ["M" + f(q[1])]
    for k in range(1, len(q) - 2):
        c1 = q[k] + (q[k + 1] - q[k - 1]) / 6
        c2 = q[k + 1] - (q[k + 2] - q[k]) / 6
        out.append(f"C{f(c1)} {f(c2)} {f(q[k + 1])}")
    return "".join(out) + ("Z" if closed else "")


gm, aff = load("label-GM_probseg")
wm, _ = load("label-WM_probseg")
csf, _ = load("label-CSF_probseg")
t1, _ = load("T1w")
mask, _ = load("desc-brain_mask")

# griglia di visualizzazione: righe = antero-posteriore (anteriore in alto), colonne = x radiologico
def view(a):
    # a[i=x, j=y]; MNI: x cresce verso destra del paziente -> a sinistra nell'immagine (radiologico)
    return a.T[::-1, ::-1]


layers = {
    "pial": (view(smooth(gm + wm, 2)), 0.5, 0.25, 30, 1.6),
    "white": (view(smooth(wm, 2)), 0.5, 0.25, 25, 1.0),
    # ventricoli: liquor dentro la maschera erosa (niente spazio subaracnoideo esterno)
    "csf": (view(smooth(csf * (smooth(mask, 6) > 0.99), 2)), 0.5, 0.25, 18, 1.6),
    "head": (view(smooth(t1, 2)), float(np.percentile(t1[t1 > 0], 35)), 1.0, 40, 1.6),
}

h, w = layers["pial"][0].shape
paths = []
for key, (a, level, eps, min_len, width) in layers.items():
    lines = [rdp(line, eps) for line in chain(marching(a, level)) if len(line) >= min_len]
    if key == "head":  # solo il contorno esterno della testa: la linea più lunga
        lines = sorted(lines, key=len)[-1:]
    d = " ".join(curve(line) for line in lines if len(line) > 2)
    fill = ' fill="currentColor" fill-opacity="0.35"' if key == "csf" else ""  # ventricoli pieni: si riconoscono a 10%
    paths.append(f'<path class="{key}" stroke-width="{width}"{fill} d="{d}"/>')

svg = (
    f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" color="#1B5BC2" fill="none" stroke="currentColor" '
    f'stroke-linecap="round" stroke-linejoin="round">\n'
    f"<!-- Contorni di MNI152NLin2009cAsym, z = {z_mm:g} mm. Copyright (C) 1993-2004 Louis Collins, McConnell Brain "
    "Imaging Centre, Montreal Neurological Institute, McGill University. Permission to use, copy, modify, and "
    "distribute this software and its documentation for any purpose and without fee is hereby granted, provided "
    "that the above copyright notice appear in all copies. -->\n" + "\n".join(paths) + "\n</svg>\n"
)
open(out, "w").write(svg)
print(out, len(svg), "byte", {k: v[0].shape for k, v in layers.items()})
