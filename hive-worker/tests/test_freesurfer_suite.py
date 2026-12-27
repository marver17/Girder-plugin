"""I manifest della suite FreeSurfer (freesurfer-worker/manifests/): caricano nel worker e danno nomi e
sidecar BIDS-Derivatives per input con acq-/run-. Nessun comando FreeSurfer viene eseguito."""

import json
import re
from pathlib import Path

import pytest

from hive_worker import runner

SUITE = Path(__file__).resolve().parents[2] / "freesurfer-worker/manifests"
MANIFESTS = runner.load_manifests(SUITE)
INPUT = "sub-001_ses-01_acq-mprage_run-2"
ORDER = ("sub", "ses", "acq", "ce", "rec", "run", "from", "to", "mode", "space", "label", "desc")


def test_tutti_caricano():
    assert len(MANIFESTS) == len(list(SUITE.glob("*.yaml"))) == 10


class Ctx:
    def __init__(self, tmp):
        self.tmpdir, self.uploaded = str(tmp), {}

    def upload_derivative(self, path, datatype):
        self.uploaded[Path(path).name] = Path(path).read_text()
        return "i"

    def log(self, *a):
        pass

    progress = log


def _bids(name):
    *entities, suffix = name.split(".", 1)[0].split("_")
    keys = [e.split("-", 1)[0] for e in entities]
    assert all(re.fullmatch(r"[a-z]+-[A-Za-z0-9]+", e) for e in entities), name
    assert keys == sorted(set(keys), key=ORDER.index), name
    assert re.fullmatch(r"[A-Za-z0-9]+", suffix), name


@pytest.mark.parametrize("tool", sorted(t for t, m in MANIFESTS.items() if "files" in m["results"]))
def test_nomi_bids_e_sidecar(tmp_path, tool):
    manifest = MANIFESTS[tool]
    out = tmp_path / "out"
    out.mkdir()
    for o in manifest["results"]["files"]["outputs"]:
        (out / o["path"]).write_text("a,b\n1,2\n")
    inputs = []
    for n, (role, spec) in enumerate(manifest["inputs"]["roles"].items()):
        mod = spec["modalities"][0]
        inputs.append({"item_id": str(n), "role": role, "modality": mod, "datatype": "anat",
                       "stem": f"{INPUT}_{mod}", "source": f"sub-001/ses-01/anat/{INPUT}_{mod}.nii.gz"})
    ctx = Ctx(tmp_path)
    runner._upload_files(ctx, {"participant_label": "001", "session_label": "01", "inputs": inputs},
                         {**manifest, "version_command": None}, out)
    assert ctx.uploaded
    for name, body in ctx.uploaded.items():
        assert name.startswith(f"{INPUT}_"), name
        _bids(name)
        if name.endswith(".lta"):
            assert json.loads(ctx.uploaded[name.removesuffix(".lta") + ".json"])["Sources"] == [
                f"bids:raw:{i['source']}" for i in inputs]
        if not name.endswith(".json"):
            continue
        side = json.loads(body)
        assert side["Sources"] == [f"bids:raw:{i['source']}" for i in inputs]
        if "_space-T1w_" in name:  # registrata: il riferimento e' la T1w, non `orig`
            assert side["SpatialReference"].endswith("_T1w.nii.gz")
        elif "_from-" in name:
            assert "SpatialReference" not in side
        else:
            assert side["SpatialReference"] == "orig"


def test_robust_register_sempre_satit():
    assert "--satit" in MANIFESTS["fs-robust-register"]["command"]


def test_statistiche_nella_radice_elencate():
    assert runner._is_report(Path("samseg.stats")) and runner._is_report(Path("stats/aseg.stats"))
    assert not runner._is_report(Path("mri/seg.mgz")) and not runner._is_report(Path("mri/x.stats"))
