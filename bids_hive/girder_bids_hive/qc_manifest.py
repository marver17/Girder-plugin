"""Blocco `qc` dei manifest (QC v1): cosa guardare nella revisione dei risultati di un tool.

Schema chiuso e generico, senza codice per tool:
  unit: session (un caso per sessione) | image (un caso per input, solo con `all_matching`)
  layers: al massimo 16, una `base` (mai optional) e poi overlay, labels, surface; i volumi sono .nii,
    .nii.gz o .mgz. `from: input` (in mode roles con `input: <ruolo>`;
    con `all_matching` e' l'immagine del caso) oppure `from: output` (`name` di results.files.outputs,
    o `path` letterale dentro results.tree). `optional`, `contour`, `opacity` facoltativi.
  report: percorso o glob relativo di un .html (`{stem}` obbligatorio e `{modality}` solo con unit image).
  reasons: motivi di scarto aggiunti ai predefiniti.
Il blocco valido e' gia' la forma normalizzata: il setting si rivalida per intero.
"""

import re

from .manifest import _fail, _glob, _keys

_ROLES = ("base", "overlay", "labels", "surface")
# file letterale (`+`: aparc+aseg.mgz); niente glob ne' segnaposto
_PATH_RE = re.compile(r"[A-Za-z0-9_.+/-]{1,128}")
_REASON_RE = re.compile(r"[a-z0-9_]{1,32}")
_VOLUMES = (".nii", ".nii.gz", ".mgz")
_MAX_LAYERS = 16
_PLACEHOLDER_RE = re.compile(r"\{(stem|modality)\}")


def validate_qc(tool, qc, inputs, results):
    """`inputs` e `results` sono quelli gia' normalizzati del manifest."""
    mode = inputs["mode"]
    if mode == "dataset":
        _fail(tool, "qc needs a session tool")
    _keys(tool, qc, ("unit", "layers", "report", "reasons"), "qc")
    unit = qc.get("unit")
    if unit not in ("session", "image") or (unit == "image" and mode != "all_matching"):
        _fail(tool, "qc.unit must be session, or image with inputs.mode all_matching")
    layers = qc.get("layers")
    if not isinstance(layers, list) or not 0 < len(layers) <= _MAX_LAYERS:
        _fail(tool, f"qc.layers must be a list of 1 to {_MAX_LAYERS} layers")
    for layer in layers:
        _layer(tool, layer, unit, inputs, results)
    if sum(layer["role"] == "base" for layer in layers) != 1:
        _fail(tool, "qc.layers needs exactly one base")
    if "report" in qc:
        # chi risolve il pattern cerca solo fra gli item del caso (mai altrove) e tratta l'HTML come non fidato
        report = qc["report"]
        plain = _PLACEHOLDER_RE.sub("x", report) if unit == "image" and isinstance(report, str) else report
        if not _glob(plain) or set(plain) & set("{}\n") or not plain.endswith(".html") \
                or not plain[:-len(".html")].strip("*./") or (unit == "image" and "{stem}" not in report):
            _fail(tool, "qc.report must be a relative .html pattern with a literal name "
                        "({stem}, required, and {modality} only with unit image)")
    if "reasons" in qc:
        reasons = qc["reasons"]
        if not isinstance(reasons, list) or len(reasons) > 20 or not all(
                isinstance(r, str) and _REASON_RE.fullmatch(r) for r in reasons) or len(set(reasons)) != len(reasons):
            _fail(tool, "qc.reasons must be at most 20 distinct identifiers (a-z, 0-9, _)")
    return qc


def _layer(tool, layer, unit, inputs, results):
    where = "qc.layers"
    _keys(tool, layer, ("role", "from", "input", "name", "path", "optional", "contour", "opacity"), where)
    if layer.get("role") not in _ROLES:
        _fail(tool, f"{where}.role must be one of {', '.join(_ROLES)}")
    source = {k for k in ("input", "name", "path") if k in layer}
    if layer.get("from") == "input":
        if inputs["mode"] == "roles":
            if source != {"input"} or not isinstance(layer["input"], str) or layer["input"] not in inputs["roles"]:
                _fail(tool, f"{where}: from input needs input, one of the roles of inputs.roles")
        elif source or unit != "image":
            _fail(tool, f"{where}: with all_matching, from input has no other keys and needs unit image")
    elif layer.get("from") == "output":
        if source == {"name"} and "files" in results:
            if layer["name"] not in [o["name"] for o in results["files"]["outputs"]]:
                _fail(tool, f"{where}.name must be one of results.files.outputs")
        elif source == {"path"} and "tree" in results:
            path = layer["path"]
            # segmenti vuoti (assoluto, `mri/`, `a//b`), `.` e `..` rifiutati
            if not isinstance(path, str) or not _PATH_RE.fullmatch(path) or ".." in path \
                    or set(path.split("/")) & {"", "."}:
                _fail(tool, f"{where}.path must be a relative file path")
        else:
            _fail(tool, f"{where}: from output needs name (results.files) or path (results.tree)")
    else:
        _fail(tool, f"{where}.from must be input or output")
    file = layer.get("path", layer.get("name"))  # from input: nessun nome da controllare
    if file is not None and layer["role"] != "surface" and not file.endswith(_VOLUMES):
        _fail(tool, f"{where}: a {layer['role']} layer must be a .nii, .nii.gz or .mgz file")
    if layer["role"] == "base" and layer.get("optional") is True:
        _fail(tool, f"{where}: the base cannot be optional")
    for key in ("optional", "contour"):
        if key in layer and not isinstance(layer[key], bool):
            _fail(tool, f"{where}.{key} must be true or false")
    opacity = layer.get("opacity", 1)
    if isinstance(opacity, bool) or not isinstance(opacity, (int, float)) or not 0 <= opacity <= 1:
        _fail(tool, f"{where}.opacity must be between 0 and 1")
