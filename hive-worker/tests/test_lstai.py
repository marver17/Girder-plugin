"""Tool lstai sul runner generico, con un finto `lst` che scrive output sintetici."""

import functools
import json
import os
import stat
import sys

import pytest

import hive_worker as dw
from hive_worker import runner

FAKE = '''#!%s
import os, sys
a = sys.argv[1:]
print("ARGV " + " ".join(a))
print("ENV " + " ".join(sorted(os.environ)))
out = a[a.index("--output") + 1]
def w(name, text="x"):
    open(os.path.join(out, name), "w").write(text)
def mask(name):  # header NIfTI-1 minimo: voxel 1 x 1 x 2 mm
    import gzip, struct
    h = bytearray(352)
    struct.pack_into("<i", h, 0, 348)
    struct.pack_into("<8f", h, 76, 1, 1, 1, 2, 0, 0, 0, 0)
    gzip.open(os.path.join(out, name), "wb").write(bytes(h))
mode = os.environ.get("FAKE_MODE", "")
if mode == "empty":
    sys.exit(0)
mask("space-flair_seg-lst.nii.gz")
w("lesion_stats.csv", "Bad,Header\\n1,2\\n" if mode == "badcsv" else "Num_Lesions,Num_Vox,Lesion_Volume\\n3,750," + ("1.5" if mode == "ml" else "1500.0") + "\\n")
if "--probability_map" in a:  # come il vero lst: in --temp, con il prefisso fisso sub-X_ses-Y
    out = a[a.index("--temp") + 1]
    os.makedirs(out, exist_ok=True)
    for s in ("", "_1", "_2", "_3"):
        mask("sub-X_ses-Y_space-FLAIR_seg-lst_prob" + s + ".nii.gz")
    out = a[a.index("--output") + 1]
if "--segment_only" in a:
    sys.exit(0)
mask("space-flair_desc-annotated_seg-lst.nii.gz")
w("annotated_lesion_stats.csv", "Region,Num_Lesions,Num_Vox,Lesion_Volume\\n"
  "Periventricular,2,500,1000.0\\nJuxtacortical,0,0,0\\nSubcortical,1,250,500.0\\nInfratentorial,0,0,0\\n")
sys.exit(int(os.environ.get("FAKE_EXIT", "0")))
'''

M = runner.MANIFESTS["lstai"]
SESSION_ID = "c" * 24
P = "sub-001_ses-01_"


@pytest.fixture
def lst(girder, run_worker, registry, monkeypatch, tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    exe = bin_dir / "lst"
    exe.write_text(FAKE % sys.executable)
    exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.delenv("DIADEMA_SUBJECTS_DIR", raising=False)
    monkeypatch.setattr(runner, "POLL_SECONDS", 0.05)

    def run(roles=("t1w", "flair"), params=None, sources=True):
        registry["lstai"] = functools.partial(runner.run_manifest, manifest=M)
        inputs = []
        for n, role in enumerate(roles):
            fid = f"{n + 1:024x}"
            girder.files[fid] = b"\x1f\x8bfinto"
            mod = {"t1w": "T1w", "flair": "FLAIR"}[role]
            inputs.append({"item_id": f"{n + 11:024x}", "file_id": fid, "role": role, "modality": mod,
                           "datatype": "anat",
                           **({"source": f"sub-001/ses-01/anat/sub-001_ses-01_{mod}.nii.gz"} if sources else {})})
        girder.add_job("j1", "lstai", participant_label="001", session_label="01", session_id=SESSION_ID,
                       timeout=3600, inputs=inputs, params=params or {}, manifest_digest=runner.digest(M))
        run_worker()
        return "".join(p["params"].get("log", "") for p in girder.puts)

    return run


T1 = "bids:raw:sub-001/ses-01/anat/sub-001_ses-01_T1w.nii.gz"
FLAIR = "bids:raw:sub-001/ses-01/anat/sub-001_ses-01_FLAIR.nii.gz"


def _anat(girder):
    return {d["name"]: d["body"] for d in girder.derivatives if d["datatype"] == "anat"}


def _argv(log):
    return next(line for line in log.splitlines() if line.startswith("ARGV ")).split()[1:]


def test_command_bids_layout_and_summary(lst, girder):
    log = lst(params={"threshold": 0.4, "device": "0", "fast_mode": True, "stripped": True, "threads": 4,
                      "lesion_threshold": 5, "clipping_min": 2.5, "clipping_max": 98.5})
    assert girder.final_statuses("j1") == [dw.SUCCESS], log
    argv = _argv(log)
    assert argv[0] == "--output" and argv[2] == "--temp" and argv[3] == argv[1] + "/temp"
    assert argv[4:7] == ["--clipping", "2.5", "98.5"]
    assert argv[7::2][:2] == ["--t1", "--flair"] and argv[8].endswith("t1w_0.nii.gz")
    assert argv[11:] == ["--threshold", "0.4", "--device", "0", "--fast-mode", "--stripped",
                         "--lesion_threshold", "5", "--threads", "4"]
    files = _anat(girder)
    assert set(files) == {P + n for n in (
        "space-FLAIR_label-lesion_mask.nii.gz", "space-FLAIR_label-lesion_mask.json",
        "space-FLAIR_desc-annotated_dseg.nii.gz", "space-FLAIR_desc-annotated_dseg.json",
        "space-FLAIR_desc-annotated_dseg.tsv", "space-FLAIR_label-lesion_stats.tsv",
        "space-FLAIR_desc-annotated_stats.tsv")}
    assert files[P + "space-FLAIR_label-lesion_stats.tsv"].startswith(b"Num_Lesions\tNum_Vox")
    assert files[P + "space-FLAIR_desc-annotated_dseg.tsv"].splitlines()[1] == b"1\tPeriventricular"
    sidecar = json.loads(files[P + "space-FLAIR_label-lesion_mask.json"])
    assert sidecar["SpatialReference"] == FLAIR and sidecar["Sources"] == [T1, FLAIR]
    assert sidecar["Type"] == "Lesion"
    assert "Type" not in json.loads(files[P + "space-FLAIR_desc-annotated_dseg.json"])
    payload = girder.results_posts[0]["payload"]
    res = payload["results"]
    assert res["lesion_count"] == 3 and res["total_volume_ml"] == 1.5
    assert res["metrics"]["periventricular_volume_ml"] == 1.0 and res["metrics"]["subcortical_lesions"] == 1
    assert "not a diagnosis" in res["message"] and res["threshold"] == 0.4
    assert set(payload["items"]) == {f"{11:024x}", f"{12:024x}"}
    assert len(res["derivative_item_ids"]) == 7


def test_defaults_without_source_names(lst, girder):
    log = lst(sources=False)
    assert girder.final_statuses("j1") == [dw.SUCCESS], log
    assert _argv(log)[4:7] == ["--clipping", "0.5", "99.5"]
    assert _argv(log)[11:] == ["--threshold", "0.5", "--device", "cpu", "--lesion_threshold", "0"]
    assert "4 optional outputs not produced" in log and "lesion_probseg.nii.gz" in log
    sidecar = json.loads(_anat(girder)[P + "space-FLAIR_label-lesion_mask.json"])
    assert sidecar["SpatialReference"] == "orig" and "Sources" not in sidecar


def test_segment_only_with_probability_maps(lst, girder):
    log = lst(params={"segment_only": True, "probability_map": True})
    assert girder.final_statuses("j1") == [dw.SUCCESS], log
    files = _anat(girder)
    assert not any("annotated" in n for n in files)
    probs = {n for n in files if n.endswith("probseg.nii.gz")}
    assert probs == {P + "space-FLAIR_label-lesion_probseg.nii.gz"} | {
        P + f"space-FLAIR_label-lesion_desc-model{i}_probseg.nii.gz" for i in (1, 2, 3)}
    assert json.loads(files[P + "space-FLAIR_label-lesion_probseg.json"])["SpatialReference"] == FLAIR
    res = girder.results_posts[0]["payload"]["results"]
    assert res["lesion_count"] == 3 and "periventricular_lesions" not in res["metrics"]


def test_volume_in_other_units_is_an_error(lst, girder, monkeypatch):
    monkeypatch.setenv("FAKE_MODE", "ml")
    log = lst()
    assert girder.final_statuses("j1") == [dw.ERROR] and "unexpected lesion statistics units" in log
    assert not _anat(girder) and not girder.results_posts


@pytest.mark.parametrize("code,expected", [(0, "1.2.0"), (1, "unknown")])
def test_tool_version_never_reports_stderr(code, expected):
    script = f"import sys; print('1.2.0', file=sys.stderr); sys.exit({code})"
    assert runner.tool_version([sys.executable, "-c", script]) == expected


def test_secrets_not_passed_to_the_tool(lst, girder, monkeypatch):
    monkeypatch.setenv("HF_TOKEN", "x")
    env = next(line for line in lst().splitlines() if line.startswith("ENV ")).split()
    assert not {"WORKER_SECRET", "GIRDER_API_URL", "HF_TOKEN"} & set(env)


@pytest.mark.parametrize("roles", [("t1w",), ("flair",)])
def test_missing_input_is_an_error_before_running(lst, girder, roles):
    log = lst(roles=roles)
    assert girder.final_statuses("j1") == [dw.ERROR] and "ARGV" not in log and not girder.derivatives


@pytest.mark.parametrize("mode,text", [("empty", "no usable output"), ("badcsv", "statistics")])
def test_unexpected_output_is_an_error_with_no_upload(lst, girder, monkeypatch, mode, text):
    monkeypatch.setenv("FAKE_MODE", mode)
    log = lst()
    assert girder.final_statuses("j1") == [dw.ERROR] and text in log
    assert not _anat(girder) and not girder.results_posts


def test_tool_failure(lst, girder, monkeypatch):
    monkeypatch.setenv("FAKE_EXIT", "1")
    lst()
    assert girder.final_statuses("j1") == [dw.ERROR] and not _anat(girder)
