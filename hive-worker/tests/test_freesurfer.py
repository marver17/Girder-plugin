"""Tool freesurfer sul runner generico, con un finto recon-all che crea una subjects dir sintetica."""

import functools
import json
import os
import stat
import sys
from pathlib import Path

import pytest

import hive_worker as dw
from hive_worker import runner

FAKE = '''#!%s
import os, sys
a = sys.argv[1:]
if "--version" in a:
    print("freesurfer-linux-fake-8.1.0-20250101" + os.environ.get("WORKER_SECRET", ""))
    sys.exit(0)
print("ARGV " + " ".join(a))
subj = os.path.join(a[a.index("-sd") + 1], a[a.index("-s") + 1])
for d in ("stats", "scripts", "mri/transforms", "surf", "tmp", "touch"):
    os.makedirs(os.path.join(subj, d), exist_ok=True)
def w(rel, text="x"):
    open(os.path.join(subj, rel), "w").write(text)
if os.environ.get("FAKE_NO_STATS"):
    import shutil
    shutil.rmtree(os.path.join(subj, "stats"))
else:
  w("stats/aseg.stats", "# Measure EstimatedTotalIntraCranialVol, eTIV, Estimated Total Intracranial Volume, 1500000.0, mm^3\\n"
  "1 17 4000 4100.5 Left-Hippocampus 80 10 1 2 3\\n")
if not os.environ.get("FAKE_NO_STATS"):
  w("stats/lh.aparc.stats", "insula 100 200 300 2.5 0.4 0 0 0 0\\n")
dump = "".join(f"{k}={v}\\n" for k, v in os.environ.items())
w("scripts/recon-all.env", dump)
w("scripts/recon-all.log", dump)
print(dump)
w("mri/aparc+aseg.mgz")
w("mri/transforms/talairach.xfm")
w("surf/lh.white")
w("tmp/scratch")
w("touch/a.touch")
if not os.path.islink(os.path.join(subj, "surf/lh.pial")):
    os.symlink("lh.white", os.path.join(subj, "surf/lh.pial"))
    os.symlink("/etc/hostname", os.path.join(subj, "surf/outside"))
sys.exit(int(os.environ.get("FAKE_EXIT", "0")))
'''

M = runner.MANIFESTS["freesurfer"]
SESSION_ID = "c" * 24


@pytest.fixture
def fs(girder, run_worker, registry, monkeypatch, tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    exe = bin_dir / "recon-all"
    exe.write_text(FAKE % sys.executable)
    exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("DIADEMA_SUBJECTS_DIR", str(tmp_path / "subjects"))
    monkeypatch.setattr(runner, "POLL_SECONDS", 0.05)
    kept = tmp_path / "subjects" / f"{SESSION_ID}.freesurfer" / "sub-001_ses-01"

    def run(job="j1", manifest=M, roles=("t1w",), params=None, **kwargs):
        registry["freesurfer"] = functools.partial(runner.run_manifest, manifest=manifest)
        inputs = []
        for n, role in enumerate(roles):
            fid = f"{n + 1:024x}"
            girder.files[fid] = b"\x1f\x8bfinto"
            inputs.append({"item_id": f"{n + 11:024x}", "file_id": fid, "role": role,
                           "modality": "T1w", "datatype": "anat"})
        girder.add_job(job, "freesurfer", participant_label="001", session_label="01", session_id=SESSION_ID,
                       timeout=3600, tree=True, inputs=inputs, params=params or {},
                       manifest_digest=runner.digest(manifest), **kwargs)
        run_worker()
        return "".join(p["params"].get("log", "") for p in girder.puts if p["id"] == job)

    run.kept = kept
    return run


def _argv(log):
    return next(line for line in log.splitlines() if line.startswith("ARGV ")).split()[1:]


def _uploaded(girder, job="j1"):
    return {f"{d['path']}/{d['name']}" if d["path"] else d["name"]
            for d in girder.derivatives if d["job"] == job and d["datatype"] == "tree"}


def test_logged_command_has_no_labels_or_working_paths(fs, girder, tmp_path):
    log = fs(roles=("t1w",))
    line = next(line for line in log.splitlines() if line.startswith("Command: "))
    assert "-s 'sub-***_ses-***' -sd '{work_dir}' -i '{input_dir}/t1w_0.nii.gz'" in line
    assert "sub-001" not in line and str(tmp_path) not in line and "diadema-" not in line


def test_command_line_like_the_cli(fs, girder):
    log = fs(roles=("t1w", "t1w", "t2w"),
             params={"openmp": 2, "parallel": True, "three_t": True, "flags": ["-qcache", "-parallel"], "hemi": "lh"})
    assert girder.final_statuses("j1") == [dw.SUCCESS], log
    argv = _argv(log)
    assert argv[:2] == ["-s", "sub-001_ses-01"] and argv[2] == "-sd" and argv[3].endswith(f"{SESSION_ID}.freesurfer")
    rest = argv[4:]
    assert rest[0:6:2] == ["-i", "-i", "-T2"] and rest[6] == "-T2pial" and "-FLAIR" not in rest
    assert rest[7:] == ["-all", "-hemi", "lh", "-openmp", "2", "-parallel", "-3T", "-no-isrunning", "-qcache"]


def test_tree_upload_summary_and_cleanup(fs, girder):
    fs()
    names = _uploaded(girder)
    assert {"stats/aseg.stats", "stats/freesurfer_stats.json", "scripts/recon-all.log", "mri/aparc+aseg.mgz",
            "mri/transforms/talairach.xfm", "surf/lh.white", "surf/lh.pial"} <= names
    assert not any(n.startswith(("tmp/", "touch/")) or n == "surf/outside" for n in names)
    payload = girder.results_posts[0]["payload"]
    res = payload["results"]
    assert res["metrics"]["EstimatedTotalIntraCranialVol"] == 1500000.0
    assert res["metrics"]["Left-Hippocampus"] == 4100.5
    assert res["stats"]["cortical"]["lh"]["DK"]["insula"]["ThickAvg"] == 2.5
    assert res["freesurfer_version"].endswith("8.1.0-20250101") and res["tree_uploaded"] is True
    assert res["directive"] == "-all"
    assert payload["items"] == {f"{11:024x}": res}
    assert not fs.kept.exists()
    assert any(d["datatype"] == "logs" for d in girder.derivatives)


def test_skipped_files_are_counted_by_reason(fs, girder, monkeypatch):
    monkeypatch.setattr(runner, "MAX_FILE_BYTES", 2000)  # solo i due file col dump dell'ambiente lo superano
    log = fs()
    assert "files not uploaded (link broken or outside the folder: 1, over 0 MB: " in log, log
    assert "outside" not in "".join(d["name"] for d in girder.derivatives)


def test_resume_reuses_the_kept_subject_without_t1w(fs, girder):
    fs(params={"directive": "-autorecon1", "keep_subject_dir": True})
    assert fs.kept.is_dir()
    log = fs("j2", roles=("t1w", "t2w"), params={"directive": "-autorecon2", "keep_subject_dir": True})
    assert girder.final_statuses("j2") == [dw.SUCCESS], log
    argv = _argv(log)
    assert "-i" not in argv and "-T2" in argv


def test_resume_without_previous_outputs_is_an_error(fs, girder):
    log = fs(params={"directive": "-autorecon3"})
    assert girder.final_statuses("j1") == [dw.ERROR] and "keep_subject_dir" in log and "ARGV" not in log


def test_failed_resume_keeps_the_subject(fs, girder, monkeypatch):
    fs(params={"keep_subject_dir": True})
    monkeypatch.setenv("FAKE_EXIT", "1")
    fs("j2", params={"directive": "-autorecon2"})
    assert girder.final_statuses("j2") == [dw.ERROR] and fs.kept.is_dir()


def test_tree_over_the_size_limit_uploads_only_stats_and_logs(fs, girder):
    m = json.loads(json.dumps(M))
    m["results"]["tree"]["max_mb"] = 0
    fs(manifest=m)
    assert girder.final_statuses("j1") == [dw.SUCCESS]
    assert all(n.startswith(("stats/", "scripts/")) for n in _uploaded(girder))
    assert girder.results_posts[0]["payload"]["results"]["tree_uploaded"] is False
    assert not fs.kept.exists()  # senza keep_subject_dir non restano dati sul worker
    message = girder.results_posts[0]["payload"]["results"]["message"]
    assert "keep_subject_dir" in message and "removed" in message


@pytest.mark.parametrize("params", [
    {"flags": ["-expert"]}, {"flags": "-qcache"}, {"openmp": 1000}, {"parallel": "yes"},
    {"directive": "-all; rm -rf /"}, {"hemi": "xx"}, {"flags": ["-dontrun"]},
])
def test_values_are_rechecked_by_the_worker(fs, girder, params):
    log = fs(params=params)
    assert girder.final_statuses("j1") == [dw.ERROR] and "ARGV" not in log


def test_session_id_is_validated(fs, girder, registry):
    registry["freesurfer"] = functools.partial(runner.run_manifest, manifest=M)
    girder.add_job("j9", "freesurfer", participant_label="001", session_label="01", session_id="../x",
                   tree=True, inputs=[{"item_id": "a" * 24, "file_id": "b" * 24, "role": "t1w",
                                       "modality": "T1w", "datatype": "anat"}],
                   manifest_digest=runner.digest(M))
    from conftest import API
    from hive_worker import _handle

    _handle(API, girder.queue.pop(0))
    assert girder.final_statuses("j9") == [dw.ERROR]


def test_manifest_cli_name_is_validated(tmp_path):
    import yaml

    for name, m in runner.MANIFESTS.items():
        assert m.get("cli") == {"freesurfer": "recon-all", "lstai": "lst", "mriqc": "mriqc"}.get(name)
    (tmp_path / "x.yaml").write_text(yaml.safe_dump({**M, "cli": "Bad Name"}))
    with pytest.raises(ValueError):
        runner.load_manifests(tmp_path)


def test_secrets_never_reach_the_tool(fs, girder, monkeypatch):
    secrets = {"WORKER_SECRET": "s3cr3t-worker", "GIRDER_API_KEY": "s3cr3t-key", "MY_TOKEN": "s3cr3t-token",
               "DB_PASSWORD": "s3cr3t-pwd", "GIRDER_EXTRA": "s3cr3t-girder"}
    for name, value in secrets.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("FREESURFER_HOME", "/opt/fs-home")
    log = fs()
    assert girder.final_statuses("j1") == [dw.SUCCESS]
    seen = log + "".join(d["body"].decode("utf-8", "replace") for d in girder.derivatives) \
        + girder.results_posts[0]["text"]
    assert "s3cr3t" not in seen
    assert "FREESURFER_HOME=/opt/fs-home" in log and "PATH=" in log
    assert "scripts/recon-all.env" not in _uploaded(girder)


def test_every_subprocess_gets_the_clean_environment(monkeypatch):
    from hive_worker import mriqc

    monkeypatch.setenv("WORKER_SECRET", "s3cr3t")
    code = "import os; print(os.environ.get('WORKER_SECRET', 'clean'))"
    assert runner.tool_version([sys.executable, "-c", code]) == "clean"
    for module in (runner, mriqc):
        source = open(module.__file__).read()
        calls = source.count("subprocess.run(") + source.count("subprocess.Popen(")
        assert calls and source.count("env=clean_env()") == calls, module.__name__


def test_two_pial_surfaces_are_refused(fs, girder):
    log = fs(roles=("t1w", "t2w", "flair"))
    assert girder.final_statuses("j1") == [dw.ERROR] and "ARGV" not in log


@pytest.mark.parametrize("directive,final", [("-all", dw.ERROR), ("-autorecon3", dw.ERROR),
                                             ("-autorecon1", dw.SUCCESS)])
def test_missing_statistics(fs, girder, monkeypatch, directive, final):
    if directive == "-autorecon3":
        fs("j0", params={"keep_subject_dir": True})
    monkeypatch.setenv("FAKE_NO_STATS", "1")
    log = fs(params={"directive": directive, "keep_subject_dir": True})
    assert girder.final_statuses("j1") == [final], log
    if final == dw.ERROR:
        assert "no statistics" in log and not [d for d in girder.derivatives if d["job"] == "j1"
                                              and d["datatype"] == "tree"]


def test_resume_counts_only_the_inputs_passed(fs, girder):
    fs(params={"keep_subject_dir": True})
    fs("j2", roles=("t1w", "t2w"), params={"directive": "-autorecon2", "keep_subject_dir": True})
    assert girder.results_posts[1]["payload"]["results"]["files_count"] == 1


@pytest.mark.parametrize("days,survives", [(None, False), ("30", True), ("nope", False)])
def test_kept_subjects_expire(fs, girder, monkeypatch, days, survives):
    root = fs.kept.parent.parent
    old = root / ("d" * 24) / "sub-9_ses-1"
    other = root / "not-a-session" / "keep"
    for folder in (old, other):
        folder.mkdir(parents=True)
        os.utime(folder, (1, 0))
    import time
    os.utime(old, (time.time() - 3 * 86400,) * 2)  # 3 giorni: oltre il default di 2
    if days:
        monkeypatch.setenv("FREESURFER_KEEP_DAYS", days)
    fs()
    assert old.exists() is survives and other.exists()


def test_purge_runs_at_startup(tmp_path, monkeypatch):
    old = tmp_path / ("e" * 24) / "sub-1"
    old.mkdir(parents=True)
    os.utime(old, (1, 1))
    monkeypatch.setenv("DIADEMA_SUBJECTS_DIR", str(tmp_path))
    runner.purge_subjects()
    assert not old.parent.exists()
    assert "runner.purge_subjects()" in (runner.MANIFEST_DIR.parent / "__main__.py").read_text()


@pytest.mark.parametrize("days", ["0", "-3", "0.01"])
def test_keep_days_has_a_floor_of_one_day(tmp_path, monkeypatch, days):
    import time

    recent = tmp_path / ("e" * 24) / "sub-1"
    recent.mkdir(parents=True)
    os.utime(recent, (time.time() - 3600,) * 2)
    monkeypatch.setenv("DIADEMA_SUBJECTS_DIR", str(tmp_path))
    monkeypatch.setenv("FREESURFER_KEEP_DAYS", days)
    runner.purge_subjects()
    assert recent.exists()


def test_the_current_session_is_not_purged_before_a_resume(fs, girder):
    fs(params={"keep_subject_dir": True})
    os.utime(fs.kept, (1, 1))  # scaduta, ma e' la sessione di questo job
    log = fs("j2", params={"directive": "-autorecon2", "keep_subject_dir": True})
    assert girder.final_statuses("j2") == [dw.SUCCESS], log


def test_clean_env_drops_the_worker_cwd(monkeypatch):
    monkeypatch.setenv("PWD", "/root")  # base FreeSurfer: tcsh userebbe la cartella del worker
    monkeypatch.setenv("OLDPWD", "/")
    env = dw.clean_env()
    assert "PWD" not in env and "OLDPWD" not in env and "PATH" in env


# ── varianti (F4) ────────────────────────────────────────────────────────────


def test_each_variant_keeps_its_own_subject(fs, girder, tmp_path):
    fs(params={"keep_subject_dir": True}, variant="a")
    assert (tmp_path / "subjects" / f"{SESSION_ID}-a.freesurfer" / "sub-001_ses-01").is_dir()
    log = fs("j2", params={"directive": "-autorecon2", "keep_subject_dir": True}, variant="b")
    assert girder.final_statuses("j2") == [dw.ERROR], log  # niente soggetto di un'altra variante


def test_tool_version_travels_with_every_derivative(fs, girder):
    fs()
    versions = {d.get("toolVersion") for d in girder.derivatives}
    assert len(versions) == 1 and None not in versions


def test_another_tool_version_stops_before_computing(fs, girder):
    fs(tool_version="1.0.0")
    assert girder.final_statuses("j1") == [dw.ERROR] and not girder.derivatives
    assert any("new variant name" in str(p["params"].get("log")) for p in girder.puts)


def test_another_tool_of_the_session_never_deletes_the_kept_recon_all_subject(fs, girder, run_worker, registry):
    """Perdita di dati: un altro comando della suite sulla stessa sessione usava (e rimuoveva) la stessa cartella."""
    fs(params={"directive": "-autorecon1", "keep_subject_dir": True})
    assert girder.final_statuses("j1") == [dw.SUCCESS]
    other = runner.load_manifests(Path(__file__).parent / "fixtures" / "suite")["toybox-mask"]
    registry["toybox-mask"] = functools.partial(runner.run_manifest, manifest=other)
    girder.add_job("j2", "toybox-mask", participant_label="001", session_label="01", session_id=SESSION_ID,
                   timeout=60, manifest_digest=runner.digest(other), inputs=[
                       {"item_id": f"{11:024x}", "file_id": f"{1:024x}", "role": "t1w", "modality": "T1w",
                        "datatype": "anat"}])
    run_worker()
    assert girder.final_statuses("j2") == [dw.SUCCESS], girder.put_text()
    assert any(fs.kept.rglob("*"))


def test_a_subject_kept_by_a_previous_worker_is_resumed(fs, girder):
    old = fs.kept.parents[1] / SESSION_ID / "sub-001_ses-01"
    fs("j0", params={"directive": "-autorecon1", "keep_subject_dir": True})
    old.parent.mkdir()
    fs.kept.rename(old)  # come la lasciava il worker senza il nome del tool nel percorso
    os.utime(old, (0, 0))  # anche scaduta: si sposta prima della purga
    log = fs("j1", params={"directive": "-autorecon2", "keep_subject_dir": True})
    assert girder.final_statuses("j1") == [dw.SUCCESS], log
    assert fs.kept.is_dir() and not old.exists()
