import json
from pathlib import Path

import pytest
from fake import MANIFESTS, FakeGC, http_error
from girder_client import HttpError

import girder_bids
from girder_bids import cli
from girder_bids import GirderBidsError, ResultsExist, jobs
from girder_bids.client import Dataset, Session
from girder_bids.download import download_pipeline


@pytest.fixture
def gc():
    g = FakeGC()
    g.folder("ds", "ds001", "coll", "collection")
    g.item("ds", "dataset_description.json")
    g.folder("s1", "sub-01", "ds")
    g.folder("e1", "ses-01", "s1")
    return g


@pytest.fixture
def h(gc):
    return girder_bids.Hive(gc)


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    clock = [0.0]
    sleeps = []
    monkeypatch.setattr(jobs.time, "monotonic", lambda: clock[0])

    def sleep(s):
        sleeps.append(s)
        clock[0] += s

    monkeypatch.setattr(jobs.time, "sleep", sleep)
    return sleeps


def ses(h):
    return Dataset(h, h.gc.folders["ds"]).subject("01").session("ses-01")


def state(status, job="j1", **extra):
    return {"diadema": {"mriqc": {"status": status, "job_id": job, **extra}}}


RESULTS = ("GET", "bids_hive/session/e1/results")


def launch(h, gc):
    gc.routes[("POST", "bids_hive/session/e1/run/mriqc")] = {"job_id": "j1"}
    return h.mriqc.run(ses(h), modality="T1w")


def test_connect_needs_url_and_credentials(monkeypatch):
    for var in ("GIRDER_API_URL", "GIRDER_API_KEY"):
        monkeypatch.delenv(var, raising=False)
    with pytest.raises(girder_bids.GirderBidsError, match="GIRDER_API_URL"):
        girder_bids.connect()
    with pytest.raises(girder_bids.GirderBidsError, match="GIRDER_API_KEY"):
        girder_bids.connect("http://x/api/v1")


def test_connect_sends_api_key_in_body_not_query(monkeypatch):
    seen = {}

    def post(self, path, parameters=None, data=None, **kw):
        seen.update(path=path, parameters=parameters, data=data)
        return {"authToken": {"token": "T"}}
    monkeypatch.setattr(girder_bids.client.girder_client.GirderClient, "post", post)
    h = girder_bids.connect("http://x/api/v1", api_key="K" * 40)
    assert seen == {"path": "api_key/token", "parameters": None, "data": {"key": "K" * 40}}
    assert h.gc.token == "T"


def test_catalog(h):
    assert h.mriqc.id == "mriqc" and h.bids_validator.id == "bids-validator"
    assert not hasattr(h, "freesurfer")
    assert "bids_validator" in dir(h)
    with pytest.raises(girder_bids.ParameterError, match="whole dataset"):
        h.bids_validator.run(ses(h))


@pytest.mark.parametrize("params", [{"modality": "PET"}, {"timeout": 1}, {"timeout": "600"}, {"nope": 1}])
def test_params_checked_before_launch(h, params):
    with pytest.raises(girder_bids.ParameterError):
        h.mriqc.run(ses(h), **params)
    assert not [c for c in h.gc.calls if c[0] == "POST"]


def test_labels(h):
    ds = Dataset(h, h.gc.folders["ds"])
    assert ds.subject("sub-01").id == ds.subject("01").id == "s1"
    assert ses(h).id == "e1"
    with pytest.raises(girder_bids.NotFound):
        ds.subject("02")
    h.gc.folder("s2", "sub-02", "ds")
    with pytest.raises(girder_bids.NotFound, match="no ses- folders"):
        ds.subject("02").session("01")


def test_bad_path_is_not_echoed(h):
    with pytest.raises(girder_bids.NotFound) as e:
        h.dataset("/collection/X/sub-secret")
    assert "secret" not in str(e.value)


@pytest.mark.parametrize("status,message,cls", [
    (403, "Access denied for folder", girder_bids.PermissionDenied),
    (404, "no", girder_bids.NotFound),
    (409, "already running", girder_bids.JobAlreadyActive),
    (400, "Unsupported tool: 'x'", girder_bids.ToolNotAvailable),
    (500, "boom sub-42", girder_bids.GirderBidsError),
])
def test_errors_translated(h, gc, status, message, cls):
    session = ses(h)
    gc.routes[("POST", "bids_hive/session/e1/run/mriqc")] = http_error(status, message)
    with pytest.raises(cls) as e:
        h.mriqc.run(session)
    assert e.value.status == status and "sub-42" not in str(e.value) and "http://" not in str(e.value)
    assert e.value.__suppress_context__


def test_run_wait_results(h, gc, no_sleep):
    run = launch(h, gc)
    assert gc.calls[-1][2] == {"modality": "T1w", "force": False}
    gc.routes[RESULTS] = ["seq", state("queued"), state("running"), state("completed", results={"a": 1})]
    assert run.wait(poll=2) is run
    assert no_sleep == [2, 3.0]
    assert run.results() == {"a": 1}


def test_wait_error_and_timeout(h, gc, no_sleep):
    run = launch(h, gc)
    gc.routes[RESULTS] = state("running", results={"old": 1})
    with pytest.raises(girder_bids.ResultsNotAvailable):
        run.results()
    with pytest.raises(girder_bids.WaitTimeout):
        run.wait(timeout=100, poll=10)
    assert sum(no_sleep) == 100 and max(no_sleep) <= 30
    gc.routes[RESULTS] = state("error", error={"message": "Error while running the job."})
    with pytest.raises(girder_bids.JobFailed, match="j1.*Error while running"):
        run.wait()


def test_relaunched_session(h, gc):
    run = launch(h, gc)
    gc.routes[RESULTS] = state("running", job="j2")
    gc.routes[("GET", "job/j1")] = {"status": 3}
    assert run.status() == "completed"
    with pytest.raises(girder_bids.ResultsNotAvailable):
        run.results()
    with pytest.raises(girder_bids.GirderBidsError, match="no longer the current"):
        run.cancel()  # mai il job di un altro


def test_batch(h, gc):
    gc.routes[("GET", "bids_hive/batch/targets")] = {"max_targets": 200, "targets": [
        {"folder_id": f, "subject_label": "sub-01", "session_label": f, "path": f} for f in ("e1", "e2")]}
    skipped = {"folderId": "e2", "jobId": None, "dispatch": "skipped", "message": "already running"}
    gc.routes[("POST", "bids_hive/batch/run/mriqc")] = {"batch_id": "b", "targets": [
        {"folderId": "e1", "jobId": "j1", "dispatch": "queued", "message": None}, skipped]}
    batch = h.mriqc.run(Dataset(h, gc.folders["ds"]), timeout=600)
    assert gc.calls[-1][2]["params"] == {"timeout": 600} and gc.calls[-1][2]["skipCompleted"] is True
    assert [r.job_id for r in batch.runs] == ["j1"] and batch.skipped[0]["folderId"] == "e2"
    gc.routes[RESULTS] = ["seq", state("running"), state("completed")]
    batch.wait()
    assert not [c for c in gc.calls if "e2" in c[1]]  # job altrui: non si aspetta
    gc.routes[RESULTS] = state("error")
    with pytest.raises(girder_bids.BatchFailed, match="j1"):
        batch.wait()


@pytest.mark.parametrize("job_status,ok", [(3, True), (5, False)])
def test_batch_session_relaunched_by_others(h, gc, job_status, ok):
    batch = jobs.Batch(h, "mriqc", {"batch_id": "b", "targets": [
        {"folderId": "e1", "jobId": "j1", "dispatch": "queued", "message": None}]})
    gc.routes[RESULTS] = state("running", job="j2")  # la sessione ora e' di j2
    gc.routes[("GET", "job/j1")] = ["seq", {"status": 821}, {"status": job_status}]  # 821: ancora attivo
    if ok:
        assert batch.wait(timeout=100) is batch
    else:
        with pytest.raises(girder_bids.BatchFailed, match="cancelled"):
            batch.wait(timeout=100)
    assert batch.results() == {}


def test_hasattr_survives_network_errors(gc):
    gc.routes[("GET", "bids_hive/tools")] = http_error(500, "boom")
    h = girder_bids.Hive(gc)
    assert not hasattr(h, "mriqc")
    gc.calls.clear()
    assert not hasattr(h, "_private") and not gc.calls


def tree(gc, evil=None):
    gc.folder("der", "derivatives", "ds")
    gc.folder("pipe", "mriqc", "der")
    for name in ("dataset_description.json", ".bidsignore", "README", "sub-01_ses-01_T1w.html",
                 "sub-01_ses-011_T1w.html", "sub-02_ses-01_T1w.html"):
        gc.item("pipe", name)
    gc.folder("ds1", "sub-01", "pipe")
    gc.folder("de1", "ses-01", "ds1")
    gc.folder("anat", "anat", "de1")
    gc.item("anat", "sub-01_ses-01_T1w.json", evil or "sub-01_ses-01_T1w.txt")


def test_download_layout(h, gc, tmp_path):
    tree(gc)
    run = launch(h, gc)
    gc.routes[RESULTS] = state("completed")
    paths = run.download(tmp_path)
    assert sorted(str(p.relative_to(tmp_path)) for p in paths) == [
        ".bidsignore", "README", "dataset_description.json", "sub-01/ses-01/anat/sub-01_ses-01_T1w.json",
        "sub-01/ses-01/anat/sub-01_ses-01_T1w.txt", "sub-01_ses-01_T1w.html"]


def test_download_without_subject_folder_never_guesses_the_label(gc, tmp_path):
    gc.folder("d", "derivatives", "ds")
    gc.folder("m", "mriqc", "d")
    with pytest.raises(GirderBidsError, match="participant label is unknown"):
        download_pipeline(gc, "ds", "folder", "mriqc", tmp_path, ses="ses-01")


def test_download_rejects_a_non_bids_session_name(gc, tmp_path):
    gc.folder("d", "derivatives", "ds")
    gc.folder("m", "mriqc", "d")
    with pytest.raises(GirderBidsError, match="not a BIDS session folder"):
        download_pipeline(gc, "ds", "folder", "mriqc", tmp_path, sub="sub-01", ses="ses_01")


@pytest.mark.parametrize("evil", ["../../x", "..", "/etc/passwd", "a\\b", "CON.json", "nul", "x.", "x ",
                                  "SUB-01_SES-01_T1W.JSON", "sub-01_ses-01_T1w.json"])
def test_download_rejects_unsafe_names(h, gc, tmp_path, evil):
    tree(gc, evil)
    run = launch(h, gc)
    gc.routes[RESULTS] = state("completed")
    with pytest.raises(girder_bids.GirderBidsError, match="Unsafe|same path"):
        run.download(tmp_path / "out")
    assert not (tmp_path / "x").exists()


def test_download_rejects_symlink_escape(h, gc, tmp_path):
    tree(gc)
    run = launch(h, gc)
    gc.routes[RESULTS] = state("completed")
    (tmp_path / "out").mkdir()
    (tmp_path / "out" / "sub-01").symlink_to(tmp_path)
    with pytest.raises(girder_bids.GirderBidsError, match="Unsafe"):
        run.download(tmp_path / "out")
    assert not (tmp_path / "ses-01").exists()


def test_session_needs_session_object(h):
    with pytest.raises(TypeError):
        h.mriqc.run("e1")
    assert isinstance(ses(h), Session)


def test_download_without_read_on_root(h, gc, tmp_path, monkeypatch):
    tree(gc)
    run = launch(h, gc)
    gc.routes[RESULTS] = state("completed")
    session = gc.folders["e1"]

    def get_folder(fid):
        if fid != "e1":
            raise http_error(403, "Read access denied")
        return session

    monkeypatch.setattr(gc, "getFolder", get_folder)
    with pytest.raises(girder_bids.PermissionDenied, match="dataset root is needed"):
        run.download(tmp_path)


def freesurfer_manifest():
    """Il manifest vero del worker, ridotto alle chiavi pubbliche di GET /tools."""
    path = Path(__file__).parents[2] / "hive-worker/hive_worker/manifests/freesurfer.yaml"
    if not path.exists():
        pytest.skip("hive-worker manifest not available")
    m = pytest.importorskip("yaml").safe_load(path.read_text())
    public = ("tool", "version", "cli", "name", "title", "description", "inputs", "params", "resources")
    return {**{k: m[k] for k in public}, "level": "session"}


@pytest.fixture
def fs(gc, h):
    gc.routes[("GET", "bids_hive/tools")] = {**MANIFESTS, "freesurfer": freesurfer_manifest()}
    gc.routes[("POST", "bids_hive/session/e1/run/freesurfer")] = {"job_id": "j1"}
    return h.freesurfer


DEFAULTS = "recon-all -s <subject> -i <T1w> [-T2 <T2w> -T2pial] [-FLAIR <FLAIR> -FLAIRpial] -all"


def test_cli_method_launches(h, gc, fs):
    run = h.freesurfer.recon_all(ses(h), openmp=8, three_t=True, parallel=True, flags=("-parallel", "-qcache"),
                                 timeout=600)
    assert gc.calls[-1][2] == {"openmp": 8, "three_t": True, "parallel": True,
                               "flags": '["-parallel", "-qcache"]', "timeout": 600, "force": False}
    assert run.command() == f"{DEFAULTS} -openmp 8 -parallel -3T -no-isrunning -qcache"
    assert repr(run) == f"<Run freesurfer ds001/sub-01/ses-01 job=j1: {run.command()}>"
    assert fs.command({"no_isrunning": False, "hemi": "lh", "keep_subject_dir": True}) == \
        f"{DEFAULTS} -hemi lh -openmp 4"
    assert fs.command({"directive": "-autorecon2", "no_isrunning": False}) == \
        "recon-all -s <subject> [-T2 <T2w> -T2pial] [-FLAIR <FLAIR> -FLAIRpial] -autorecon2 -openmp 4"
    assert "recon_all" in dir(fs) and not hasattr(fs, "other")
    assert not hasattr(h.bids_validator, "recon_all")


T1A, T1B, T2, ITEM = "a" * 24, "b" * 24, "c" * 24, "d" * 24


def test_role_files(h, gc, fs):
    gc.items[ITEM] = {"_id": ITEM}
    gc.files[T2] = {"_id": T2, "name": "x.nii.gz", "itemId": ITEM}
    run = fs.recon_all(ses(h), t1w=T1A, t2w={"_id": ITEM})  # file id e item
    assert gc.calls[-1][2] == {"t1wFileId": T1A, "t2wFileId": T2, "force": False}
    assert "-i <T1w> -T2 <T2w> -T2pial -all" in run.command()  # con la T2 scelta il server non usa la FLAIR
    run = fs.recon_all(ses(h), t1w=[T1A, T1B], t2w=T2)
    assert gc.calls[-1][2] == {"t1wFileId": f"{T1A},{T1B}", "t2wFileId": T2, "force": False}
    assert run.command().startswith("recon-all -s <subject> -i <T1w> -i <T1w> -T2 <T2w> -T2pial -all")


@pytest.mark.parametrize("files", [{"t2w": [T1A, T1B]}, {"t1w": []}, {"t1w": "sub-01_T1w.nii.gz"}])
def test_role_files_rejected(h, fs, files):
    with pytest.raises(girder_bids.ParameterError) as e:
        fs.recon_all(ses(h), **files)
    assert "sub-01" not in str(e.value) and not [c for c in h.gc.calls if c[0] == "POST"]


def test_role_files_need_one_session(h, gc, fs):
    with pytest.raises(girder_bids.ParameterError, match="one session"):
        fs.recon_all(Dataset(h, gc.folders["ds"]), t1w=T1A)


def test_tree_download(h, gc, fs, tmp_path, caplog):
    run = fs.recon_all(ses(h))
    gc.routes[("GET", "bids_hive/session/e1/results")] = {"diadema": {"freesurfer": {
        "status": "completed", "job_id": "j1", "results": {"tree_uploaded": False}}}}
    gc.folder("der", "derivatives", "ds")
    gc.folder("pipe", "freesurfer", "der")
    gc.item("pipe", "dataset_description.json")
    gc.item("pipe", ".bidsignore")
    gc.folder("logs", "logs", "pipe")
    for name in ("sub-01_ses-01_freesurfer-j1.log", "sub-01_ses-01_freesurfer-j0.log",
                 "sub-02_ses-01_freesurfer-j1.log"):
        gc.item("logs", name)
    gc.folder("subj", "sub-01_ses-01", "pipe")
    gc.folder("other", "sub-01_ses-011", "pipe")
    gc.item("other", "nope")
    gc.folder("surf", "surf", "subj")
    gc.item("surf", "lh.white")
    paths = run.download(tmp_path)
    assert sorted(str(p.relative_to(tmp_path)) for p in paths) == [
        ".bidsignore", "dataset_description.json", "logs/sub-01_ses-01_freesurfer-j1.log",
        "sub-01_ses-01/surf/lh.white"]
    assert "only statistics" in caplog.text


def test_cli_method_batch_keeps_lists(h, gc, fs):
    gc.routes[("GET", "bids_hive/batch/targets")] = {"targets": [
        {"folder_id": "e1", "subject_label": "sub-01", "session_label": "ses-01", "path": "p"}]}
    gc.routes[("POST", "bids_hive/batch/run/freesurfer")] = {"batch_id": "b", "targets": [
        {"folderId": "e1", "jobId": "j1", "dispatch": "queued", "message": None}]}
    batch = fs.recon_all(Dataset(h, gc.folders["ds"]), flags=["-qcache"])
    assert gc.calls[-1][2]["params"] == {"flags": ["-qcache"]}
    assert batch.command() == batch.runs[0].command() == f"{DEFAULTS} -openmp 4 -no-isrunning -qcache"
    assert batch.command() in repr(batch)


def test_usage(fs, capsys):
    fs.usage()
    text = capsys.readouterr().out
    assert text.strip() == fs.recon_all.__doc__ and fs.recon_all.__name__ == "recon_all"
    for part in ("h.freesurfer.run(", "openmp", "-openmp", "1..32", "OpenMP threads", "-autorecon1",
                 "list of: -parallel, -qcache", "t1w", "-FLAIR", "list of up to 10"):
        assert part in text
    assert fs.params()["openmp"]["flag"] == "-openmp"


@pytest.mark.parametrize("params,message", [
    ({"opnemp": 2}, "Did you mean 'openmp'"),
    ({"t1": "x"}, "Did you mean 't1w'"),
    ({"-openmp": 2}, "is the parameter 'openmp'"),
    ({"-3T": True}, "is the parameter 'three_t'"),
    ({"qcache": True}, r"flags=\['-qcache'\]"),
    ({"autorecon1": True}, "directive='-autorecon1'"),
    ({"openmp": 64}, "between 1 and 32"),
    ({"openmp": True}, "an integer"),
    ({"three_t": "yes"}, "True or False"),
    ({"directive": "-nope"}, "one of"),
    ({"flags": "-qcache"}, "must be a list"),
    ({"flags": ["-qcach"]}, "Did you mean '-qcache'"),
])
def test_cli_params_rejected(h, fs, params, message):
    with pytest.raises(girder_bids.ParameterError, match=message):
        fs.recon_all(ses(h), **params)
    assert not [c for c in h.gc.calls if c[0] == "POST"]


def test_float_param(h, gc):
    tool = girder_bids.Tool(h, "x", {"params": {"thr": {"type": "float", "min": 0.0, "max": 1.0}}})
    assert tool.check_params({"thr": 1}) == {"thr": 1}
    for bad in (float("nan"), "0.5", 2.0):
        with pytest.raises(girder_bids.ParameterError):
            tool.check_params({"thr": bad})


# ── varianti (F4) ────────────────────────────────────────────────────────────


def test_variant_and_replace_reach_the_server(h, gc):
    gc.folder("s" * 24, "ses-01", "sub")
    path = f"bids_hive/session/{'s' * 24}/run/mriqc"
    gc.routes[("POST", path)] = {"job_id": "j1"}
    h.mriqc.run(Session(h, gc.folders["s" * 24]), variant="mine", replace=True)
    assert gc.calls[-1][2] == {"force": False, "variant": "mine", "replace": True}


def test_existing_results_raise_results_exist(h, gc):
    gc.folder("s" * 24, "ses-01", "sub")
    body = {"message": "Results already exist", "extra": {"code": "results_exist", "existing": {"files": 2}}}
    gc.routes[("POST", f"bids_hive/session/{'s' * 24}/run/mriqc")] = HttpError(409, json.dumps(body), "u", "POST")
    with pytest.raises(ResultsExist) as error:
        h.mriqc.run(Session(h, gc.folders["s" * 24]))
    assert error.value.extra["existing"] == {"files": 2}


def test_download_derivatives_picks_the_variant(h, gc, tmp_path):
    gc.folder("ds", "ds", "col", "collection")
    gc.folder("der", "derivatives", "ds")
    gc.folder("a", "mriqc-a", "der")
    gc.item("a", "group.tsv")
    gc.folders["a"]["diademaVariant"] = {"tool": "mriqc", "name": "a"}
    dataset = Dataset(h, gc.folders["ds"])
    assert [p.name for p in dataset.download_derivatives("mriqc", tmp_path)] == ["group.tsv"]
    gc.folder("g", "mriqc-group", "der")  # nome con lo stesso prefisso, non e' una variante
    assert [p.name for p in dataset.download_derivatives("mriqc", tmp_path / "g")] == ["group.tsv"]
    gc.folder("b", "mriqc-b", "der")
    gc.folders["b"]["diademaVariant"] = {"tool": "mriqc", "name": "b"}
    with pytest.raises(GirderBidsError, match="a, b"):
        dataset.download_derivatives("mriqc", tmp_path / "x")
    assert dataset.download_derivatives("mriqc", tmp_path / "y", variant="b") == []
    gc.folder("old", "mriqc", "der")
    with pytest.raises(GirderBidsError, match="-, a, b"):
        dataset.download_derivatives("mriqc", tmp_path / "z")
    assert dataset.download_derivatives("mriqc", tmp_path / "w", variant="-") == []


def test_batch_includes_sessions_completed_before_variants(h, gc):
    gc.folder("s" * 24, "ses-01", "sub")
    gc.routes[("GET", f"bids_hive/session/{'s' * 24}/results")] = {
        "diadema": {"mriqc": {"status": "completed", "job_id": "old"}}}
    target = {"folderId": "s" * 24, "jobId": None, "dispatch": "skipped", "message": "m", "code": "legacy_results"}
    batch = girder_bids.jobs.Batch(h, "mriqc", {"batch_id": "b", "variant": "abc", "targets": [target]})
    assert [r.job_id for r in batch._completed_earlier()] == ["old"]


def sessionless(gc):
    gc.folder("s2", "sub-02", "ds")
    gc.folder("a2", "anat", "s2")
    gc.folder("bad", "sub_03", "ds")
    gc.folder("s4", "sub-04", "ds")  # vuoto: non e' un'unita'


def test_units_without_sessions(h, gc):
    sessionless(gc)
    ds = Dataset(h, gc.folders["ds"])
    subject = ds.subject("02")
    assert subject.sessions() == [] and [u.id for u in subject.units()] == ["s2"]
    assert [u.id for u in ds.units()] == ["e1", "s2"]
    assert [u.label for u in ds.units()] == ["01", None]
    with pytest.raises(girder_bids.NotFound, match=r"units\(\)"):
        subject.session("01")


def test_run_unit_and_subject_without_sessions(h, gc):
    sessionless(gc)
    subject = Dataset(h, gc.folders["ds"]).subject("02")
    gc.routes[("POST", "bids_hive/session/s2/run/mriqc")] = {"job_id": "j2"}
    assert isinstance(h.mriqc.run(subject.units()[0]), jobs.Run)
    gc.routes[("GET", "bids_hive/batch/targets")] = {"targets": [
        {"folder_id": "s2", "subject_label": "sub-02", "session_label": None, "path": "sub-02"}]}
    gc.routes[("POST", "bids_hive/batch/run/mriqc")] = {"batch_id": "b", "targets": [
        {"folderId": "s2", "jobId": "j2", "dispatch": "queued", "message": None}]}
    assert isinstance(h.mriqc.run(subject), jobs.Batch)
    assert gc.calls[-1][2]["targets"][0]["sessionLabel"] is None


def test_cli_target_of_a_subject_without_sessions_is_the_unit(h, gc, monkeypatch):
    sessionless(gc)
    monkeypatch.setattr(h, "dataset", lambda ref: Dataset(h, gc.folders[ref]))  # id finti, non ObjectId
    target = cli._target(h, "s2")
    assert isinstance(target, girder_bids.client.Session) and target.id == "s2"
    assert isinstance(cli._target(h, "s1"), girder_bids.client.Subject)  # con sessioni resta il soggetto


@pytest.mark.parametrize("folder,message", [("s4", "Nothing to run.*data folders"), ("s2", "NIfTI files")])
def test_batch_without_targets(h, gc, folder, message):
    sessionless(gc)
    gc.routes[("GET", "bids_hive/batch/targets")] = {"targets": []}
    with pytest.raises(girder_bids.NotFound, match=message):
        h.mriqc.run(girder_bids.client.Subject(h, gc.folders[folder]))


@pytest.mark.parametrize("tree_job", [None, "j1"])
def test_download_subject_without_sessions(gc, tmp_path, tree_job):
    gc.folder("der", "derivatives", "ds")
    gc.folder("pipe", "mriqc", "der")
    for name in ("dataset_description.json", "sub-01_T1w.html", "sub-01_ses-02_T1w.html", "sub-011_T1w.html"):
        gc.item("pipe", name)
    gc.folder("ds1", "sub-01", "pipe")
    gc.folder("anat", "anat", "ds1")
    gc.item("anat", "sub-01_T1w.json")
    gc.folder("fig", "figures", "ds1")
    gc.item("fig", "sub-01_desc-a_T1w.svg", "sub-01_ses-02_desc-a_T1w.svg")
    gc.folder("e2", "ses-02", "ds1")
    gc.item("e2", "other.json")
    gc.folder("logs", "logs", "pipe")
    gc.item("logs", "sub-01_mriqc-j1.log", "sub-01_ses-02_mriqc-j1.log")
    paths = download_pipeline(gc, "ds", "folder", "mriqc", tmp_path, sub="sub-01", tree_job=tree_job)
    assert sorted(str(p.relative_to(tmp_path)) for p in paths) == [
        "dataset_description.json", "logs/sub-01_mriqc-j1.log", "sub-01/anat/sub-01_T1w.json",
        "sub-01/figures/sub-01_desc-a_T1w.svg", "sub-01_T1w.html"]


def test_run_download_subject_unit(h, gc, tmp_path):
    sessionless(gc)
    gc.folder("der", "derivatives", "ds")
    gc.folder("pipe", "mriqc", "der")
    gc.folder("ds2", "sub-02", "pipe")
    gc.item("ds2", "sub-02_T1w.json")
    gc.folder("other", "sub-01", "pipe")
    gc.item("other", "sub-01_ses-01_T1w.json")
    gc.routes[("GET", "bids_hive/session/s2/results")] = state("completed")
    paths = jobs.Run(h, "mriqc", "s2", "j1").download(tmp_path)
    assert [str(p.relative_to(tmp_path)) for p in paths] == ["sub-02/sub-02_T1w.json"]


def test_default_variant_folder_is_the_tool_name(h, gc, tmp_path):
    # #96: coi parametri di default la cartella e' derivatives/<tool>, anche se registrata come variante
    from girder_bids.download import pick_pipeline

    gc.folder("der", "derivatives", "ds")
    gc.folder("v0", "mriqc", "der")["diademaVariant"] = {"tool": "mriqc", "name": "abc"}
    assert pick_pipeline(gc, "ds", "folder", "mriqc") == "mriqc"
