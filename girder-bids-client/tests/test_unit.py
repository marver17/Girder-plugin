import pytest
from fake import FakeGC, http_error

import girder_bids
from girder_bids import jobs
from girder_bids.client import Dataset, Session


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


def test_catalog(h):
    assert h.mriqc.id == "mriqc" and h.bids_validator.id == "bids-validator"
    assert not hasattr(h, "freesurfer")
    assert "bids_validator" in dir(h)
    with pytest.raises(girder_bids.ToolNotAvailable, match="whole dataset"):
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
    for name in ("dataset_description.json", ".bidsignore", "sub-01_ses-01_T1w.html",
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
        ".bidsignore", "dataset_description.json", "sub-01/ses-01/anat/sub-01_ses-01_T1w.json",
        "sub-01/ses-01/anat/sub-01_ses-01_T1w.txt", "sub-01_ses-01_T1w.html"]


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
