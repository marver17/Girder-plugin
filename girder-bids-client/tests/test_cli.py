"""Riga di comando e allineamento al server, con il Girder finto."""
import copy
import json

import pytest
from fake import MANIFESTS, http_error
from test_unit import RESULTS, gc, h, no_sleep, ses, state, tree  # noqa: F401 (fixture)

import girder_bids
from girder_bids import cli
from girder_bids.client import Dataset

J = "a" * 24
SES = "e" * 24  # id (formato ObjectId) con cui la CLI chiede la sessione e1
RUN = ("POST", "bids_hive/session/e1/run/mriqc")
GROUP = {"level": "dataset", "inputs": {"mode": "dataset", "derivative": "mriqc"}, "params": {
    "timeout": {"type": "integer", "default": 1800, "min": 60, "max": 21600}}}


@pytest.fixture
def cli_gc(gc, h, monkeypatch):
    manifests = copy.deepcopy(MANIFESTS)
    manifests["mriqc"]["params"]["modality"]["multiple"] = True
    manifests["mriqc"]["params"]["despike"] = {"type": "boolean", "default": False, "flag": "--despike"}
    manifests["mriqc"]["params"]["omp_nthreads"] = {"type": "integer", "optional": True, "min": 1, "max": 8}
    manifests["mriqc-group"] = GROUP
    gc.routes[("GET", "bids_hive/tools")] = manifests
    gc.routes[RUN] = {"job_id": "j1"}
    gc.folders[SES] = gc.folders["e1"]
    monkeypatch.setenv("GIRDER_API_URL", "http://localhost:8080/api/v1")
    monkeypatch.setenv("GIRDER_API_KEY", "k" * 40)
    monkeypatch.delenv("GIRDER_TOKEN", raising=False)
    monkeypatch.setattr(cli, "connect", lambda url, api_key=None, token=None: h)
    return gc


@pytest.mark.parametrize("argv", [["datasets", "--api-key", "S3CRET"], ["--token=S3CRET", "datasets"],
                                  ["run", "mriqc", SES, "--password", "S3CRET"],
                                  ["datasets", "--girder-password", "S3CRET"], ["datasets", "--passwd=S3CRET"],
                                  ["datasets", "--girder-api-key", "S3CRET"]])
def test_credentials_rejected_in_argv(cli_gc, capsys, argv):
    assert cli.main(argv) == 2
    out = capsys.readouterr()
    assert "never accepted" in out.err and "S3CRET" not in out.err + out.out
    assert not cli_gc.calls


def test_long_words_and_url_credentials_are_not_echoed(cli_gc, capsys):
    with pytest.raises(SystemExit) as exit_:
        cli.main(["datasets", "Z" * 40])
    assert exit_.value.code == 2 and "Z" * 40 not in capsys.readouterr().err
    assert cli.main(["datasets", "--api-url", "https://me:S3CRET@host/api/v1"]) == 2
    assert "S3CRET" not in capsys.readouterr().err


def test_no_credentials_without_terminal(cli_gc, monkeypatch, capsys):
    monkeypatch.delenv("GIRDER_API_KEY")
    monkeypatch.setattr(cli.sys.stdin, "isatty", lambda: False, raising=False)
    assert cli.main(["datasets"]) == 1
    assert "GIRDER_API_KEY" in capsys.readouterr().err


def test_run_params_from_manifest(cli_gc, capsys):
    argv = ["run", "mriqc", SES, "--modality", "T1w", "--modality=T2w", "--despike", "--omp-nthreads", "4",
            "--timeout", "600", "--json"]
    assert cli.main(argv) == 0
    assert json.loads(capsys.readouterr().out) == {"job_id": "j1", "tool": "mriqc", "folder_id": "e1"}
    assert cli_gc.calls[-1] == (*RUN, {"modality": '["T1w", "T2w"]', "despike": True, "omp_nthreads": 4,
                                       "timeout": 600, "force": False})
    assert cli.main(["run", "mriqc", SES, "--modality", "T1w", "--no-despike"]) == 0
    assert cli_gc.calls[-1][2] == {"modality": "T1w", "despike": False, "force": False}


@pytest.mark.parametrize("extra", [["--nope", "1"], ["--timeout", "1"], ["--timeout", "x"], ["--modality", "PET"],
                                   ["stray"]])
def test_run_bad_params(cli_gc, capsys, extra):
    try:
        code = cli.main(["run", "mriqc", SES, *extra])
    except SystemExit as e:  # errore di argparse sul tipo
        code = e.code
    assert code == 2
    assert not [c for c in cli_gc.calls if c[0] == "POST"]


def test_run_wait_failure_and_redaction(cli_gc, capsys):
    cli_gc.routes[RESULTS] = state("error", error={"message": "bad sub-01 ses-02"})
    assert cli.main(["run", "mriqc", SES, "--wait"]) == 1
    err = capsys.readouterr().err
    assert "sub-***" in err and "sub-01" not in err and "--log" in err and "Traceback" not in err
    cli_gc.routes[RESULTS] = state("completed")
    assert cli.main(["run", "mriqc", SES, "--wait"]) == 0


def test_debug_and_errors(cli_gc, capsys):
    cli_gc.routes[RUN] = http_error(403, "denied on sub-01")
    assert cli.main(["run", "mriqc", SES, "--json"]) == 1
    out = capsys.readouterr()
    assert "denied on sub-***" in json.loads(out.out)["error"]
    with pytest.raises(girder_bids.PermissionDenied):
        cli.main(["--debug", "run", "mriqc", SES])


def test_validate_wait_exit_code(cli_gc, capsys):
    cli_gc.routes[("POST", "bids_import/dataset/ds/validate")] = {"job_id": "j1"}
    cli_gc.routes[("GET", "bids_import/dataset/ds/validation")] = {
        "status": "completed", "job_id": "j1",
        "results": {"valid": False, "errors": 2, "warnings": 0,
                    "codes": [{"code": "X", "severity": "error", "count": 2}]}}
    assert cli.main(["validate", "a" * 0 + "d" * 24]) == 1  # cartella inesistente: errore, non traccia
    capsys.readouterr()
    cli_gc.folders["d" * 24] = cli_gc.folders["ds"]
    assert cli.main(["validate", "d" * 24, "--wait"]) == 3
    out = capsys.readouterr().out
    assert "NOT VALID, 2 error(s)" in out and "bids-validator/reports" in out


@pytest.mark.parametrize("valid,code", [(True, 0), (False, 3)])
def test_upload_exit_code(cli_gc, monkeypatch, capsys, valid, code):
    class Validation:
        job_id, folder_id = "j1", "stg"

        def wait(self, timeout=None):
            return self

        def results(self):
            return {"valid": valid, "errors": int(not valid), "warnings": 0}

    seen = {}

    def upload(self, local_dir, destination, name=None, validate=True, verbose=True, prune=False):
        seen.update(local_dir=local_dir, destination=destination, name=name, validate=validate, verbose=verbose)
        ds = Dataset(self, {"_id": "stg", "name": "n"})
        ds.warnings, ds.validation, ds.repeated_promotion = [], Validation(), False
        return ds

    monkeypatch.setattr(girder_bids.Hive, "upload", upload)
    assert cli.main(["upload", "dir", "/collection/X", "--name", "n", "--json"]) == code
    out = capsys.readouterr()
    assert json.loads(out.out)["validation"]["valid"] is valid
    assert seen == {"local_dir": "dir", "destination": "/collection/X", "name": "n", "validate": True,
                    "verbose": False}


def test_job_and_datasets(cli_gc, capsys):
    cli_gc.routes[("GET", f"job/{J}")] = {"type": "diadema_mriqc", "meta": {"session": "#folder/e1"},
                                          "log": ["one\n", "two\n"]}
    cli_gc.routes[RESULTS] = state("running", job=J)
    assert cli.main(["job", J, "--log", "--tail", "1"]) == 0
    assert capsys.readouterr().out == f"job {J} mriqc: running\ntwo\n"
    cli_gc.listResource = lambda path, params=None: [{"_id": "ds", "name": "ds001"}]
    assert cli.main(["datasets", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == [{"id": "ds", "name": "ds001"}]


# allineamento al server


def test_dataset_tool_and_reattach(cli_gc, h, tmp_path):
    ds = Dataset(h, cli_gc.folders["ds"])
    cli_gc.routes[("POST", "bids_hive/dataset/ds/run/mriqc-group")] = {"job_id": J}
    run = h.mriqc_group.run(ds, timeout=600, force=True)
    assert isinstance(run, girder_bids.DatasetRun)
    assert cli_gc.calls[-1][2] == {"timeout": 600, "force": True}
    cli_gc.routes[("GET", "bids_hive/session/ds/results")] = {"diadema": {"mriqc-group": {
        "status": "running", "job_id": J}}}
    cli_gc.routes[("POST", "bids_hive/dataset/ds/cancel/mriqc-group")] = {}
    run.cancel()
    cli_gc.routes[("GET", f"job/{J}")] = {"type": "bids_hive.mriqc-group", "meta": {"target": "#folder/ds"}}
    assert isinstance(h.job(J), girder_bids.DatasetRun)

    cli_gc.folder("der", "derivatives", "ds")
    cli_gc.folder("mq", "mriqc", "der")
    cli_gc.folder("logs", "logs", "mq")
    cli_gc.folder("sub", "sub-01", "mq")
    cli_gc.item("mq", "group_T1w.tsv")
    cli_gc.item("mq", "sub-01_T1w.html")
    cli_gc.item("logs", f"mriqc-group-{J}.log")
    cli_gc.item("logs", "other.log")
    cli_gc.item("sub", "x+iqms.json")
    cli_gc.routes[("GET", "bids_hive/session/ds/results")] = {"diadema": {"mriqc-group": {
        "status": "completed", "job_id": J}}}
    got = sorted(str(p.relative_to(tmp_path)) for p in run.download(tmp_path))
    assert got == ["group_T1w.tsv", f"logs/mriqc-group-{J}.log"]
    assert len(ds.download_derivatives("mriqc_group", tmp_path / "all")) == 5


def test_session_download_mriqc_26(h, gc, tmp_path):
    tree(gc)
    gc.folder("fig", "figures", "ds1")
    gc.folder("logs", "logs", "pipe")
    gc.item("fig", "sub-01_ses-01_desc-x_T1w.svg")
    gc.item("fig", "sub-01_ses-02_desc-x_T1w.svg")
    gc.item("logs", "config-20260101-000000_abc.toml")
    gc.item("anat", "sub-01_ses-01_T1w+iqms.parquet")
    gc.routes[RUN] = {"job_id": "j1"}
    run = h.mriqc.run(ses(h))
    gc.routes[RESULTS] = state("completed")
    got = {str(p.relative_to(tmp_path)) for p in run.download(tmp_path)}
    assert {"sub-01/figures/sub-01_ses-01_desc-x_T1w.svg", "logs/config-20260101-000000_abc.toml",
            "sub-01/ses-01/anat/sub-01_ses-01_T1w+iqms.parquet"} <= got
    assert not any("ses-02" in p for p in got)


def test_already_active_from_extra_and_batch_skipped(h, gc):
    error = http_error(409, "already running")
    error.responseText = json.dumps({"message": "already running", "extra": {"job_id": "j7"}})
    gc.routes[RUN] = error
    with pytest.raises(girder_bids.JobAlreadyActive) as active:
        h.mriqc.run(ses(h))
    assert active.value.job_id == "j7"
    skipped = {"folderId": "e1", "jobId": None, "dispatch": "skipped", "message": "busy", "activeJobId": "j7"}
    batch = girder_bids.Batch(h, "mriqc", {"batch_id": "b", "targets": [skipped]})
    assert batch.skipped[0]["activeJobId"] == "j7"


@pytest.mark.parametrize("typed,expected", [("K" * 40, {"api_key": "K" * 40}), ("", {"interactive": True})])
def test_credentials_asked_on_terminal(cli_gc, h, monkeypatch, typed, expected):
    seen = {}
    monkeypatch.delenv("GIRDER_API_KEY")
    monkeypatch.setattr(cli.sys.stdin, "isatty", lambda: True, raising=False)
    monkeypatch.setattr("getpass.getpass", lambda prompt: typed)
    monkeypatch.setattr(cli, "connect", lambda url, api_key=None, token=None: seen.update(api_key=api_key) or h)
    monkeypatch.setattr(cli.girder_client.GirderClient, "authenticate", lambda self, **kw: seen.update(kw))
    cli_gc.listResource = lambda path, params=None: []
    monkeypatch.setattr(cli, "Hive", lambda gc: h)
    assert cli.main(["datasets"]) == 0
    assert seen == expected


# correzioni dalla revisione


def test_values_of_unknown_options_are_not_echoed(cli_gc, capsys):
    with pytest.raises(SystemExit):
        cli.main(["datasets", "--girder-pw", "hunter2"])
    err = capsys.readouterr().err
    assert "--girder-pw" in err and "hunter2" not in err


@pytest.mark.parametrize("argv", [["run", "mriqc", SES, "--"], ["run", "mriqc", SES, "--=x"],
                                  ["run", "nope", SES], ["run", "mriqc", SES, "--timeout", "nan", "--json"]])
def test_usage_errors_exit_2(cli_gc, capsys, argv):
    cli_gc.routes[("GET", "bids_hive/tools")]["mriqc"]["params"]["nprocs"] = {"type": "integer", "optional": True}
    code = cli.main(argv)
    out = capsys.readouterr()
    assert code == 2, out
    assert not [c for c in cli_gc.calls if c[0] == "POST"]
    if "--json" in argv:
        assert "error" in json.loads(out.out)


def test_upload_bad_name_is_usage_error(cli_gc, tmp_path):
    (tmp_path / "f").write_text("x")
    assert cli.main(["upload", str(tmp_path), "dest", "--name", "bad name"]) == 2


def test_job_log_wait_json_is_one_document(cli_gc, capsys):
    cli_gc.routes[("GET", f"job/{J}")] = {"type": "diadema_mriqc", "meta": {"session": "#folder/e1"}, "log": []}
    cli_gc.routes[RESULTS] = state("error", job=J)
    assert cli.main(["job", J, "--log", "--wait", "--json"]) == 1
    assert "error" in json.loads(capsys.readouterr().out)


def test_reserved_parameter_name(cli_gc, capsys):
    cli_gc.routes[("GET", "bids_hive/tools")]["mriqc"]["params"]["wait"] = {"type": "boolean"}
    assert cli.main(["run", "mriqc", SES, "--wait"]) == 2
    assert "from Python" in capsys.readouterr().err
    assert cli.main(["run", "mriqc", SES]) == 0


def test_batch_download_fetches_shared_files_once(h, gc, tmp_path):
    tree(gc)
    gc.folder("e2", "ses-02", "s1")
    gc.folder("de2", "ses-02", "ds1")
    gc.folder("logs", "logs", "pipe")
    gc.item("logs", "config-20260101-000000_abc.toml")
    gc.routes[RESULTS] = gc.routes[("GET", "bids_hive/session/e2/results")] = state("completed")
    fetched, download = [], gc.downloadFile
    gc.downloadFile = lambda fid, path: (fetched.append(fid), download(fid, path))
    batch = girder_bids.Batch(h, "mriqc", {"batch_id": "b", "targets": [
        {"folderId": f, "jobId": "j1", "dispatch": "queued", "message": ""} for f in ("e1", "e2")]})
    batch.download(tmp_path)
    assert len(fetched) == len(set(fetched))


def test_python_hints_become_cli_commands(cli_gc, capsys):
    cli_gc.routes[RUN] = http_error(409, "A 'mriqc' job is already running. Use force=true to force it.",
                                    {"job_id": "j9"})
    assert cli.main(["run", "mriqc", SES]) == 1
    err = capsys.readouterr().err
    assert "Use --force to force it. Active job j9: reattach with girder-bids job j9" in err
    assert ".." not in err and "force=" not in err and "h.job" not in err
    cli_gc.routes[RUN] = {"job_id": "j1"}
    cli_gc.routes[RESULTS] = state("error", error={"message": "Out of memory"})
    assert cli.main(["run", "mriqc", SES, "--wait"]) == 1
    err = capsys.readouterr().err
    assert "e.log_tail" not in err and "run.log()" not in err and "girder-bids job j1 --log" in err


# bug #72, #76, #78

B = "b" * 24
BATCH_STATUS = {"batch_id": B, "tool": "mriqc", "params": {}, "summary": {"queued": 1, "skipped": 1, "total": 2},
                "done": False, "targets": [
                    {"folderId": "e1", "path": "sub-01/ses-01", "jobId": J, "dispatch": "queued", "status": "queued",
                     "message": None},
                    {"folderId": "e2", "path": "sub-02/ses-01", "jobId": None, "dispatch": "skipped",
                     "status": "skipped", "message": "already completed"}]}


def test_batch_id_in_job_and_cancel(cli_gc, capsys):
    cli_gc.routes[("GET", f"job/{B}")] = http_error(400, "Invalid job id")
    cli_gc.routes[("GET", f"bids_hive/batch/{B}/status")] = BATCH_STATUS
    assert cli.main(["job", B]) == 0
    out = capsys.readouterr().out
    assert f"batch {B} mriqc: 1 queued, 1 skipped" in out and f"sub-01/ses-01 folder e1 job {J} queued" in out
    assert cli.main(["job", B, "--mask"]) == 0
    out = capsys.readouterr().out
    assert "sub-***/ses-***" in out and "sub-01" not in out
    assert cli.main(["job", B, "--log"]) == 2
    cli_gc.routes[("POST", f"bids_hive/batch/{B}/cancel")] = {
        "cancelled": 1, "skipped": 0, "details": {"cancelled": [], "skipped": []}}
    assert cli.main(["cancel", B]) == 0
    assert "1 job(s) cancelled" in capsys.readouterr().out


def test_unknown_id_is_not_a_batch(cli_gc, capsys):
    cli_gc.routes[("GET", f"job/{B}")] = http_error(400, "Invalid job id")
    cli_gc.routes[("GET", f"bids_hive/batch/{B}/status")] = http_error(400, "Invalid diadema_batch id")
    assert cli.main(["job", B]) == 1
    assert "No job or batch" in capsys.readouterr().err


def test_job_wait_with_deleted_session(cli_gc, capsys):
    cli_gc.routes[("GET", f"job/{J}")] = {"type": "diadema_mriqc", "meta": {"session": "#folder/e1"}, "status": 5}
    cli_gc.routes[RESULTS] = http_error(400, "Invalid folder id (e1).")
    assert cli.main(["job", J, "--wait"]) == 1
    err = capsys.readouterr().err
    assert "cancelled" in err and "no longer exists" in err and "400" not in err


def test_datasets_without_derivatives(cli_gc, h):
    raw = {"_id": "ds", "name": "ds001", "bids": {"description": {}}}
    derived = {"_id": "d2", "name": "mriqc", "bids": {"description": {"DatasetType": "derivative"}}}
    cli_gc.listResource = lambda path, params=None: [raw, derived]
    assert [d.name for d in h.datasets()] == ["ds001"]
    assert len(h.datasets(datasetType="derivative")) == 2  # il filtro e' del server


@pytest.mark.parametrize("files,code", [(["dataset_description.json", "README"], 1),
                                        (["dataset_description.json", "sub-01_T1w.html"], 0)])
def test_download_derivatives_without_results_fails(cli_gc, tmp_path, monkeypatch, capsys, files, code):
    monkeypatch.setattr(Dataset, "download_derivatives",
                        lambda self, tool, dest, variant=None: [tmp_path.resolve() / n for n in files])
    cli_gc.folders["d" * 24] = cli_gc.folders["ds"]
    assert cli.main(["download-derivatives", "d" * 24, "mriqc", str(tmp_path)]) == code


def test_tools_shows_cli_usage(cli_gc, capsys):
    assert cli.main(["tools", "mriqc"]) == 0
    out = capsys.readouterr().out
    assert "usage: girder-bids run mriqc TARGET" in out and "--despike/--no-despike" in out and "h.mriqc" not in out


def test_run_dataset_shows_sessions_and_jobs(cli_gc, capsys):
    cli_gc.routes[("GET", "bids_hive/batch/targets")] = {"targets": [
        {"folder_id": "e1", "subject_label": "01", "session_label": "01", "path": "sub-01/ses-01"}]}
    cli_gc.routes[("POST", "bids_hive/batch/run/mriqc")] = {"batch_id": B, "targets": [
        {"folderId": "e1", "path": "sub-01/ses-01", "jobId": J, "dispatch": "queued", "message": ""}]}
    cli_gc.folders["d" * 24] = cli_gc.folders["ds"]
    assert cli.main(["run", "mriqc", "d" * 24]) == 0
    out = capsys.readouterr().out
    assert f"sub-01/ses-01 folder e1 job {J}" in out and f"girder-bids cancel {B}" in out
    assert cli.main(["run", "mriqc", "d" * 24, "--mask"]) == 0
    assert "sub-01" not in capsys.readouterr().out


def test_batch_json_mask_hides_labels_in_messages(cli_gc, capsys):
    status = copy.deepcopy(BATCH_STATUS)
    status["targets"][1]["message"] = "already completed for sub-01"
    cli_gc.routes[("GET", f"job/{B}")] = http_error(400, "Invalid job id")
    cli_gc.routes[("GET", f"bids_hive/batch/{B}/status")] = status
    assert cli.main(["job", B, "--json", "--mask"]) == 0
    assert "sub-01" not in capsys.readouterr().out


def test_batch_fallback_keeps_unavailable(cli_gc, h):
    cli_gc.routes[("GET", f"job/{B}")] = http_error(400, "Invalid job id")
    cli_gc.routes[("GET", f"bids_hive/batch/{B}/status")] = http_error(502, "bad gateway")
    with pytest.raises(girder_bids.GirderUnavailable):
        h.job(B)
