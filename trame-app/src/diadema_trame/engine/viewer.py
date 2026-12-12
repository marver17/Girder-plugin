"""Pipeline trame-slicer: volumi di sfondo e segmentazioni da etichette/maschere.

Nessun import di trame (server/UI): riceve una SlicerApp gia' costruita, cosi' si puo'
usare headless nei test.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from slicer import vtkMRMLScalarVolumeNode, vtkMRMLSegmentationNode

from trame_slicer.core import SlicerApp
from trame_slicer.core.volume_window_level import VolumeWindowLevel

from .lut import parse_freesurfer_lut


@dataclass
class SegmentInfo:
    """Voce della legenda: un segmento (etichetta) di una segmentazione."""

    segment_id: str
    value: int
    name: str
    color: str  # "#rrggbb"
    visible: bool = True


@dataclass
class Layers:
    background: vtkMRMLScalarVolumeNode | None = None
    segmentations: dict[str, vtkMRMLSegmentationNode] = field(default_factory=dict)


class DerivativesViewer:
    def __init__(self, slicer_app: SlicerApp):
        self.app = slicer_app
        self.layers = Layers()

    # --- caricamento -------------------------------------------------------------

    def load_background(self, path: str) -> vtkMRMLScalarVolumeNode:
        (node,) = self.app.io_manager.load_volumes(path)
        self.layers.background = node
        self.app.display_manager.show_volume(node, do_reset_views=True)
        return node

    def load_label_segmentation(self, path: str, name: str, lut_path: str | None = None):
        """Label map multi-etichetta (aseg) -> segmentazione, con nomi/colori dalla LUT FreeSurfer."""
        seg = self.app.io_manager.load_segmentation(path)  # usa LoadSegmentationFromFile di Slicer
        seg.SetName(name)
        if lut_path:
            lut = parse_freesurfer_lut(lut_path)
            s = seg.GetSegmentation()
            for i in range(s.GetNumberOfSegments()):
                segm = s.GetNthSegment(i)
                valore = segm.GetLabelValue()
                if valore in lut:
                    nome, (r, g, b) = lut[valore]
                    segm.SetName(nome)
                    segm.SetColor(r / 255, g / 255, b / 255)
        self._register(name, seg)
        return seg

    def load_mask_segmentation(self, path: str, name: str, color=(1.0, 0.1, 0.1)):
        """Maschera binaria (lesioni) -> segmentazione a un solo segmento."""
        seg = self.app.io_manager.load_segmentation(path)
        seg.SetName(name)
        s = seg.GetSegmentation()
        for i in range(s.GetNumberOfSegments()):
            s.GetNthSegment(i).SetName(name)
            s.GetNthSegment(i).SetColor(*color)
        self._register(name, seg)
        return seg

    def _register(self, name: str, seg: vtkMRMLSegmentationNode):
        seg.CreateDefaultDisplayNodes()
        seg.SetDisplayVisibility(True)
        self.layers.segmentations[name] = seg

    # --- controlli ---------------------------------------------------------------

    def set_opacity(self, name: str, opacity: float):
        d = self.layers.segmentations[name].GetDisplayNode()
        d.SetOpacity(opacity)  # opacita' complessiva (2D e 3D)
        d.SetOpacity2DFill(opacity)
        d.SetOpacity2DOutline(opacity)

    def set_visible(self, name: str, visible: bool):
        self.layers.segmentations[name].SetDisplayVisibility(visible)

    def set_segment_visible(self, name: str, segment_id: str, visible: bool):
        self.layers.segmentations[name].GetDisplayNode().SetSegmentVisibility(segment_id, visible)

    def get_opacity(self, name: str) -> float:
        return self.layers.segmentations[name].GetDisplayNode().GetOpacity2DFill()

    def scalar_range(self) -> tuple[float, float]:
        return VolumeWindowLevel.get_volume_scalar_range(self.layers.background)

    def auto_window_level(self) -> tuple[float, float]:
        """Min/max di visualizzazione scelti da Slicer (robusti agli outlier) e applicati alla T1w."""
        lo, hi = VolumeWindowLevel.get_volume_auto_min_max_range(self.layers.background)
        VolumeWindowLevel.set_volume_node_display_min_max_range(self.layers.background, lo, hi)
        return lo, hi

    def set_window_level(self, window: float, level: float):
        VolumeWindowLevel.set_volume_node_window_level(self.layers.background, window, level)

    def legend(self, name: str) -> list[SegmentInfo]:
        seg = self.layers.segmentations[name]
        d = seg.GetDisplayNode()
        s = seg.GetSegmentation()
        out = []
        for i in range(s.GetNumberOfSegments()):
            sid = s.GetNthSegmentID(i)
            segm = s.GetNthSegment(i)
            r, g, b = segm.GetColor()
            out.append(SegmentInfo(sid, segm.GetLabelValue(), segm.GetName(),
                                   "#%02x%02x%02x" % (round(r * 255), round(g * 255), round(b * 255)),
                                   bool(d.GetSegmentVisibility(sid))))
        return out
