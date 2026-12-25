"""Blocco `qc` dei manifest (QC v1): schema chiuso e forma normalizzata rivalidabile."""

import copy
from pathlib import Path

import pytest
import yaml
from girder.exceptions import ValidationException

from girder_bids_hive.manifest import digest, public_view, validate_manifest
from girder_bids_hive.qc_manifest import validate_qc

_DIR = Path(__file__).resolve().parents[2] / "hive-worker/hive_worker/manifests"


def _load(tool):
    return yaml.safe_load((_DIR / f"{tool}.yaml").read_text())


def _with_qc(tool, qc):
    return {**_load(tool), "qc": qc}


def _fs(**change):
    return _with_qc("freesurfer", {"unit": "session", "layers": [{"role": "base", "from": "output", "path": "a.mgz"}],
                                   **change})


def _layers(tool, *layers, unit="session", **change):
    return _with_qc(tool, {"unit": unit, "layers": list(layers), **change})


_BASE = {"role": "base", "from": "output", "path": "mri/T1.mgz"}
_LST_BASE = {"role": "base", "from": "input", "input": "flair"}
_MQ_BASE = {"role": "base", "from": "input"}


@pytest.mark.parametrize("tool,unit", [("freesurfer", "session"), ("lstai", "session"), ("mriqc", "image")])
def test_shipped_manifests_declare_a_valid_qc(tool, unit):
    raw = _load(tool)
    m = validate_manifest(copy.deepcopy(raw), tool)
    assert m["qc"] == raw["qc"] and m["qc"]["unit"] == unit
    assert "qc" not in public_view(m)
    # il setting si rivalida per intero sulla forma normalizzata
    assert validate_manifest(copy.deepcopy(m), tool) == m


def test_qc_is_optional_and_changes_the_digest():
    raw = _load("freesurfer")
    without = {k: v for k, v in raw.items() if k != "qc"}
    assert "qc" not in validate_manifest(without, "freesurfer")
    assert digest(without) != digest(raw)


@pytest.mark.parametrize("m", [
    _with_qc("freesurfer", []),
    _fs(extra=1),
    _fs(unit="subject"),
    _fs(layers=[]),
    _fs(layers=["mri/T1.mgz"]),
    _layers("freesurfer", {**_BASE, "role": "overlay"}),  # nessuna base
    _layers("freesurfer", _BASE, _BASE),  # due basi
    _layers("freesurfer", {**_BASE, "color": "red"}),
    _layers("freesurfer", _BASE, {**_BASE, "role": "mesh"}),
    _layers("freesurfer", {**_BASE, "from": "url"}),
    _layers("freesurfer", {"role": "base", "from": "output"}),
    _layers("freesurfer", {**_BASE, "path": "/etc/passwd"}),
    _layers("freesurfer", {**_BASE, "path": "../T1.mgz"}),
    _layers("freesurfer", {**_BASE, "path": "mri/*.mgz"}),
    _layers("freesurfer", {**_BASE, "path": "mri/{stem}.mgz"}),
    _layers("freesurfer", {**_BASE, "path": "mri/T1.mgz\n"}),
    _layers("freesurfer", {"role": "base", "from": "output", "name": "x.nii.gz"}),  # name senza results.files
    _layers("freesurfer", {**_BASE, "input": "t1w"}),
    _layers("freesurfer", {"role": "base", "from": "input", "input": "dwi"}),  # ruolo inesistente
    _layers("freesurfer", {"role": "base", "from": "input"}),  # manca il ruolo
    _layers("freesurfer", {"role": "base", "from": "input", "input": "t1w", "path": "a"}),
    _layers("lstai", _LST_BASE, {"role": "labels", "from": "output", "name": "altro.nii.gz"}),
    _layers("lstai", _LST_BASE, {"role": "labels", "from": "output", "path": "a.nii.gz"}),  # path senza results.tree
    _layers("lstai", _LST_BASE, unit="image"),  # image solo con all_matching
    _layers("mriqc", _MQ_BASE),  # all_matching senza ruoli: serve unit image
    _layers("mriqc", {**_MQ_BASE, "input": "t1w"}, unit="image"),
    _layers("mriqc", {"role": "base", "from": "output", "path": "a.nii.gz"}, unit="image"),
    _layers("freesurfer", {**_BASE, "contour": "yes"}),
    _layers("freesurfer", {**_BASE, "optional": 1}),
    _layers("freesurfer", {**_BASE, "opacity": 1.5}),
    _layers("freesurfer", {**_BASE, "opacity": True}),
    _layers("freesurfer", {**_BASE, "opacity": float("nan")}),
    _fs(reasons="skull_strip"),
    _fs(reasons=["Skull strip"]),
    _fs(reasons=["a" * 33]),
    _fs(reasons=["a", "a"]),
    _fs(reasons=[f"r{i}" for i in range(21)]),
    _fs(report="/a.html"),
    _fs(report="../a.html"),
    _fs(report="a/<b>.html"),
    _fs(report="{stem}.html"),  # segnaposto solo con unit image
    _layers("mriqc", _MQ_BASE, unit="image", report="{subject}.html"),
    _layers("mriqc", _MQ_BASE, unit="image", report="{stem.html"),
    _with_qc("bids-validator", {"unit": "session", "layers": [_BASE]}),  # mode dataset
    _layers("freesurfer", _BASE, *[{**_BASE, "role": "overlay"}] * 16),  # 17 layer
    _fs(report="stats/aseg.stats"),
    _fs(report="*"),
    _fs(report="**/*"),
    _fs(report="."),
    _fs(report="**/*.html"),
    _fs(report="a.html\n"),
    _layers("mriqc", _MQ_BASE, unit="image", report="**/group.html"),  # con unit image serve {stem}
    _fs(reasons=["a\n"]),
    _layers("freesurfer", {**_BASE, "opacity": -0.1}),
    _layers("freesurfer", {**_BASE, "optional": True}),  # la base non puo' mancare
    *[_layers("freesurfer", {**_BASE, "path": p}) for p in (".", "./", "mri/", "mri//T1.mgz", "mri/./T1.mgz")],
    _layers("freesurfer", {**_BASE, "path": "stats/aseg.stats"}),  # non e' un volume
    _layers("freesurfer", _BASE, {"role": "labels", "from": "output", "path": "mri/a.tsv"}),
    _layers("lstai", _LST_BASE, {"role": "labels", "from": "output", "name": "space-FLAIR_label-lesion_stats.tsv"}),
])
def test_invalid_qc_is_rejected(m):
    with pytest.raises(ValidationException):
        validate_manifest(m, m["tool"])


def test_sixteen_layers_are_accepted():
    m = _layers("freesurfer", _BASE, *[{**_BASE, "role": "overlay"}] * 15)
    assert len(validate_manifest(m, "freesurfer")["qc"]["layers"]) == 16


def test_dataset_mode_is_rejected_even_with_a_tree():
    # via validate_manifest un dataset non ha mai results.tree: la regola si prova direttamente
    qc = {"unit": "session", "layers": [_BASE]}
    with pytest.raises(ValidationException, match="session tool"):
        validate_qc("x", qc, {"mode": "dataset"}, {"tree": {}})
