"""Misure headless (senza server ne' browser): caricamento, orientamento, overlay, render.

Uso (nel container): python headless_bench.py <cartella dati> <FreeSurferColorLUT.txt>
Il backend di rendering si sceglie con VTK_DEFAULT_OPENGL_WINDOW (EGL / OSMesa).
Il tempo di render e' quello VTK puro (nessuna codifica JPEG/RCA): la latenza end-to-end
si misura nel browser con browser_bench.py.
"""
import json
import os
import resource
import statistics
import sys
import time
from pathlib import Path

import nibabel as nib
import numpy as np
from vtkmodules.util.numpy_support import vtk_to_numpy
from vtkmodules.vtkRenderingCore import vtkWindowToImageFilter

from diadema_trame.engine.viewer import DerivativesViewer
from trame_slicer.core import LayoutManager, SlicerApp
from trame_slicer.views import DirectViewFactory, ViewLayoutDefinition


def rss_mb():
    return int(open("/proc/self/statm").read().split()[1]) * 4096 / 1e6


def grab(view):
    view.render()
    w = vtkWindowToImageFilter()
    w.SetInput(view.render_window())
    w.ReadFrontBufferOff()
    w.Update()
    im = w.GetOutput()
    nx, ny, _ = im.GetDimensions()
    return vtk_to_numpy(im.GetPointData().GetScalars()).reshape(ny, nx, -1)


def main(data, lut):
    data = Path(data)
    truth = json.loads((data / "truth.json").read_text())
    out = {"backend": os.environ.get("VTK_DEFAULT_OPENGL_WINDOW")}
    out["rss_import_mb"] = round(rss_mb())
    t = time.perf_counter()
    app = SlicerApp()
    app.view_manager.register_factory(DirectViewFactory(do_render_offscreen=True))
    out["slicerapp_init_s"] = round(time.perf_counter() - t, 2)
    out["rss_idle_mb"] = round(rss_mb())
    lm = LayoutManager(app.scene, app.view_manager, None) if False else None  # layout non necessario
    views = {n: app.view_manager.create_view(d) for n, d in
             {"axial": ViewLayoutDefinition.axial_view(), "coronal": ViewLayoutDefinition.coronal_view(),
              "sagittal": ViewLayoutDefinition.sagittal_view(), "3d": ViewLayoutDefinition.threed_view()}.items()}
    for v in views.values():
        v.render_window().SetSize(512, 512) if hasattr(v, "render_window") else None
    out["renderer"] = views["axial"].render_window().GetClassName()
    caps = views["axial"].render_window().ReportCapabilities()
    out["gl_renderer"] = next((r.split(":", 1)[1].strip() for r in caps.splitlines() if "renderer string" in r), "?")

    v = DerivativesViewer(app)
    tempi = {}
    for k, fn in {
        "T1w": lambda: v.load_background(str(data / "T1w.nii.gz")),
        "aseg": lambda: v.load_label_segmentation(str(data / "aseg.nii.gz"), "aseg", lut),
        "lesioni": lambda: v.load_mask_segmentation(str(data / "lesions.nii.gz"), "lesioni"),
    }.items():
        t = time.perf_counter()
        fn()
        tempi[k] = round(time.perf_counter() - t, 2)
    out["load_s"] = tempi
    out["rss_loaded_mb"] = round(rss_mb())
    v.set_opacity("aseg", 0.4)
    v.set_opacity("lesioni", 0.7)
    for vw in views.values():
        vw.reset_view()

    # --- orientamento (numerico) --------------------------------------------------
    nii = nib.load(data / "T1w.nii.gz")
    ijk2ras_nib = nii.affine
    import vtk
    m = vtk.vtkMatrix4x4()
    v.layers.background.GetIJKToRASMatrix(m)
    ijk2ras_slicer = np.array([[m.GetElement(i, j) for j in range(4)] for i in range(4)])
    out["affine_max_abs_diff_nibabel_vs_slicer"] = float(np.abs(ijk2ras_nib - ijk2ras_slicer).max())
    # RAS -> valore: 200 voxel casuali (centri di voxel, niente ambiguita' di arrotondamento).
    # Per ogni voxel nibabel dice RAS e valore; Slicer, interrogato in quel RAS, deve dare lo stesso valore.
    arr = np.asarray(nii.dataobj)
    img = v.layers.background.GetImageData()
    inv_s = np.linalg.inv(ijk2ras_slicer)
    rng = np.random.default_rng(1)
    idx = rng.integers(0, 256, size=(200, 3))
    mism = 0
    for i, j, k in idx:
        ras = ijk2ras_nib @ np.array([i, j, k, 1.0])
        a_, b_, c_ = np.rint((inv_s @ ras)[:3]).astype(int)
        mism += int(img.GetScalarComponentAsDouble(int(a_), int(b_), int(c_), 0) != arr[i, j, k])
    out["ras_to_value_t1_voxel_diversi_su_200"] = mism
    out["ijk2ras_nibabel"] = ijk2ras_nib.round(3).tolist()
    out["ijk2ras_slicer"] = ijk2ras_slicer.round(3).tolist()
    # aseg: etichetta nel punto RAS, dopo l'esportazione in labelmap (Slicer numera i segmenti
    # 1..N nell'ordine di import: l'indice si traduce in valore FreeSurfer con la legenda)
    lm_node = app.segmentation_editor.export_segmentation_to_labelmap(v.layers.segmentations["aseg"])
    lm_node.GetIJKToRASMatrix(m)
    inv_l = np.linalg.inv(np.array([[m.GetElement(i, j) for j in range(4)] for i in range(4)]))
    limg = lm_node.GetImageData()
    seg_nib = np.asarray(nib.load(data / "aseg.nii.gz").dataobj)
    leg = v.legend("aseg")
    mism = 0
    nonzero = np.argwhere(seg_nib > 0)
    for i, j, k in nonzero[rng.integers(0, len(nonzero), 300)]:
        ras = ijk2ras_nib @ np.array([i, j, k, 1.0])
        a_, b_, c_ = np.rint((inv_l @ ras)[:3]).astype(int)
        n = int(limg.GetScalarComponentAsDouble(int(a_), int(b_), int(c_), 0))
        mism += int(n < 1 or leg[n - 1].value != seg_nib[i, j, k])
    out["aseg_label_voxel_diversi_su_300"] = mism
    app.scene.RemoveNode(lm_node)

    # --- orientamento nel rendering: pixel -> RAS tramite il slice node -----------------
    # solo T1, segmentazioni nascoste; finestra stretta, cosi' solo sfera e cubo (1500) saturano
    for n in v.layers.segmentations:
        v.set_visible(n, False)
    v.set_window_level(200, 1400)
    ax = views["axial"]
    for nome, ras in (("sfera", truth["sfera_destra_ant_sup_ras"]), ("cubo", truth["cubo_sinistra_post_ras"])):
        ax.set_slice_value(ras[2])
        fr = grab(ax)[..., 0].astype(float)
        ys, xs = np.where(fr > 250)
        # separa sfera/cubo: nello slice assiale uno dei due e' fuori piano (cubo a z=0 rel., sfera a z=30)
        node = ax.slice_node if hasattr(ax, "slice_node") else None
        xy2ras = None
        if node is None:
            node = app.scene.GetNodeByID(ax.get_view_node_id())
        mm = node.GetXYToRAS()
        ctr = np.array([[mm.GetElement(i, j) for j in range(4)] for i in range(4)]) @ np.array([xs.mean(), ys.mean(), 0, 1])
        out.setdefault("render_axial_bright_centroid_ras", {})[nome] = {
            "atteso": [round(x, 1) for x in ras], "misurato": [round(float(x), 1) for x in ctr[:3]],
            "pixel": [int(xs.mean()), int(ys.mean())], "finestra": list(fr.shape[::-1]),
            "n_pixel": int(xs.size)}

    # --- overlay su griglia diversa -----------------------------------------------------
    for n in v.layers.segmentations:
        v.set_visible(n, True)
    v.set_window_level(1000, 700)
    seg2 = v.load_mask_segmentation(str(data / "lesions_2mm.nii.gz"), "lesioni_2mm", color=(0.1, 1.0, 0.1))
    v.set_opacity("lesioni_2mm", 1.0)
    img2 = seg2.GetSegmentation().GetNthSegment(0)
    from slicer import vtkOrientedImageData
    # rappresentazione "binary labelmap": geometria nativa mantenuta (2 mm), non ricampionata sull'anatomia
    lab = vtkOrientedImageData()
    seg2.GetBinaryLabelmapRepresentation(seg2.GetSegmentation().GetNthSegmentID(0), lab)
    out["overlay_2mm"] = {"spacing_labelmap": [round(x, 3) for x in lab.GetSpacing()], "dims": list(lab.GetDimensions())}
    # sovrapposizione fisica: stessa fetta, maschera 1 mm da sola vs maschera 2 mm da sola
    # (aseg nascosto); se Slicer le allinea in coordinate fisiche l'IoU dei pixel e' alto
    c = np.array(truth["sfera_destra_ant_sup_ras"]) - np.array([30, 40, 30])
    v.set_visible("aseg", False)
    iou = []
    ax_node = app.scene.GetNodeByID(ax.get_view_node_id())
    for dz in (15, 22, 25, 28, 31):
        ax.set_slice_value(float(c[2] + dz))
        v.set_visible("lesioni", True); v.set_visible("lesioni_2mm", False)
        r = grab(ax)[..., :3].astype(int); m1 = (r[..., 0] > 200) & (r[..., 1] < 90)
        v.set_visible("lesioni", False); v.set_visible("lesioni_2mm", True)
        r = grab(ax)[..., :3].astype(int); m2 = (r[..., 1] > 200) & (r[..., 0] < 90)
        if (m1 | m2).any():
            mm_px = float(np.linalg.norm([ax_node.GetXYToRAS().GetElement(i, 0) for i in range(3)]))
            shift = np.linalg.norm(np.argwhere(m1).mean(0) - np.argwhere(m2).mean(0)) * mm_px if m1.any() and m2.any() else None
            iou.append({"dz": dz, "scarto_centroidi_mm": None if shift is None else round(float(shift), 2), "mm_per_pixel": round(mm_px, 3), "px_1mm": int(m1.sum()), "px_2mm": int(m2.sum()),
                        "iou": round(float((m1 & m2).sum() / (m1 | m2).sum()), 3)})
    out["overlay_2mm"]["iou_per_fetta"] = iou
    v.set_visible("lesioni", True); v.set_visible("aseg", True)
    v.set_visible("lesioni_2mm", False)

    # --- latenza di render --------------------------------------------------------------
    lat = {}
    for nome in ("axial", "coronal", "sagittal"):
        vw = views[nome]
        lo, hi = vw.get_slice_range()
        mid = (lo + hi) / 2
        vw.set_slice_value(mid)
        vw.render()
        ts = []
        for i in range(60):
            t = time.perf_counter()
            vw.set_slice_value(mid + (i % 30) - 15)
            vw.render()
            ts.append((time.perf_counter() - t) * 1000)
        lat[nome + "_slice_ms"] = {"mediana": round(statistics.median(ts), 1), "p95": round(sorted(ts)[int(.95 * len(ts))], 1)}
    # 3D con superfici delle segmentazioni
    for n in ("aseg", "lesioni"):
        v.layers.segmentations[n].CreateClosedSurfaceRepresentation()
    t3 = []
    tv = views["3d"]
    tv.reset_view()
    tv.render()
    for i in range(20):
        t = time.perf_counter()
        tv.render_window().GetRenderers().GetFirstRenderer().GetActiveCamera().Azimuth(5)
        tv.render()
        t3.append((time.perf_counter() - t) * 1000)
    lat["3d_azimuth_ms"] = {"mediana": round(statistics.median(t3), 1), "p95": round(sorted(t3)[int(.95 * len(t3))], 1)}
    out["render_latency"] = lat
    out["rss_after_render_mb"] = round(rss_mb())
    out["ru_maxrss_mb"] = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024)
    print("RISULTATI " + json.dumps(out, indent=1))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
