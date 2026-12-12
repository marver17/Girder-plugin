"""Classe dell'app: stato, controller e collegamento fra UI ed engine."""
import time
from pathlib import Path

from trame.app import TrameApp
from trame_slicer import module as trame_slicer_module
from trame_slicer.core import LayoutManager, SlicerApp
from trame_slicer.rca_view import register_rca_factories
from trame_slicer.views import Layout, LayoutDirection, ViewLayoutDefinition

from .engine.viewer import DerivativesViewer
from .ui.layout import build_ui

LAYOUTS = {
    "MPR": Layout(LayoutDirection.Horizontal, [
        ViewLayoutDefinition.axial_view(),
        Layout(LayoutDirection.Vertical, [ViewLayoutDefinition.coronal_view(), ViewLayoutDefinition.sagittal_view()]),
    ]),
    "MPR + 3D": LayoutManager.default_grid_configuration()["Quad View"],
}


class DerivativesApp(TrameApp):
    def __init__(self, server=None, data_dir: str | None = None, lut_path: str | None = None):
        super().__init__(server)
        self.server.enable_module(trame_slicer_module)  # asset JS/CSS delle viste RCA
        # NB: SlicerApp (scena MRML, viste, render window) e' UNA per processo: tutti i
        # client browser collegati allo stesso processo condividono scena e viste.
        self.slicer_app = SlicerApp()
        self.viewer = DerivativesViewer(self.slicer_app)
        register_rca_factories(self.slicer_app.view_manager, self.server)
        self.layout_manager = LayoutManager(self.slicer_app.scene, self.slicer_app.view_manager, self.server)
        self.layout_manager.register_layout_dict(LAYOUTS)
        self.layout_manager.set_layout("MPR")
        self.lut_path = lut_path
        self._init_state()
        callbacks = {
            "set_layout": self.layout_manager.set_layout,
            "set_opacity": self.set_layer_opacity,
            "set_visible": self.set_layer_visible,
            "set_window_level": self.set_window_level,
        }
        self.ui = build_ui(self.server, self.layout_manager, callbacks)
        if data_dir:
            self.load_case(data_dir)

    def _init_state(self):
        self.state.setdefault("loading", False)
        self.state.setdefault("load_ms", {})
        self.state.setdefault("layers", [])  # [{name, visible, opacity, legend: [...]}]
        self.state.setdefault("window_level_range", [0, 1])  # min/max del window/level della T1w
        self.state.setdefault("wl_range", [0, 2000])
        self.state.setdefault("layout_id", "MPR")

    def load_case(self, data_dir: str):
        """Carica T1w + aseg (LUT FreeSurfer) + lesioni da una cartella locale. Sincrono: ok per lo spike."""
        d, tempi = Path(data_dir), {}
        v = self.viewer
        with self.state:
            self.state.loading = True
        for chiave, fn in {
            "T1w": lambda: v.load_background(str(d / "T1w.nii.gz")),
            "aseg": lambda: v.load_label_segmentation(str(d / "aseg.nii.gz"), "aseg", self.lut_path),
            "lesioni": lambda: v.load_mask_segmentation(str(d / "lesions.nii.gz"), "lesioni"),
        }.items():
            t = time.perf_counter()
            fn()
            tempi[chiave] = round((time.perf_counter() - t) * 1000)
        v.set_opacity("aseg", 0.4)
        v.set_opacity("lesioni", 0.7)
        lo, hi = v.scalar_range()
        wl_lo, wl_hi = v.auto_window_level()
        with self.state:
            self.state.load_ms = tempi
            self.state.wl_range = [lo, hi]
            self.state.window_level_range = [wl_lo, wl_hi]
            self.state.layers = [self._layer_state(n) for n in v.layers.segmentations]
            self.state.loading = False
        self.slicer_app.display_manager.reset_views()
        print(f"[diadema_trame] caricamento (ms): {tempi}", flush=True)
        return tempi

    def _layer_state(self, name):
        return {
            "name": name,
            "visible": True,
            "opacity": self.viewer.get_opacity(name),
            "legend": [vars(s) for s in self.viewer.legend(name)],
        }

    def set_layer_opacity(self, name, value):
        self.viewer.set_opacity(name, float(value))

    def set_layer_visible(self, name, visible):
        self.viewer.set_visible(name, bool(visible))

    def set_window_level(self, window, level):
        self.viewer.set_window_level(float(window), float(level))
