"""Riaggancio, log, storico, derivati, repr, upload: con il Girder finto."""
import argparse
import hashlib
import json
import os

import pytest
import requests
from fake import UploadFakeGC, http_error
from test_unit import RESULTS, gc, h, launch, no_sleep, ses, state  # noqa: F401 (fixture)

import girder_bids
from girder_bids import cli
from girder_bids import upload as upload_module
from girder_bids.client import Dataset

J = "a" * 24
LOG = ["line 1\n", "running sub-01_ses-01_T1w\n", "boom in sub-01\n"]


def test_job_reattach(h, gc):
    gc.routes[("GET", f"job/{J}")] = {"type": "diadema_mriqc", "meta": {"session": "#folder/e1"}, "log": []}
    run = h.job(J)
    assert (run.tool, run.folder_id) == ("mriqc", "e1")
    assert repr(run).startswith("<Run mriqc ds001/sub-01/ses-01 job=")
    gc.routes[("GET", f"job/{J}")] = {"type": "bids_hive.bids-validator", "meta": {"target": "#folder/ds"}}
    assert isinstance(h.job(J), girder_bids.Validation)
    gc.routes[("GET", f"job/{J}")] = {"type": "celery", "meta": {}}
    with pytest.raises(girder_bids.NotFound, match="not a BIDS"):
        h.job(J)
    gc.routes[("GET", f"job/{J}")] = http_error(403, "Read access denied")
    with pytest.raises(girder_bids.PermissionDenied):
        h.job(J)


def test_session_runs(h, gc):
    gc.routes[RESULTS] = state("completed")
    assert [r.job_id for r in ses(h).runs()] == ["j1"]
    assert ses(h).run_of("mriqc").tool == "mriqc"
    with pytest.raises(girder_bids.NotFound):
        ses(h).run_of("freesurfer")


def test_already_active_has_job_id(h, gc):
    gc.routes[("POST", "bids_hive/session/e1/run/mriqc")] = http_error(409, "already running")
    gc.routes[RESULTS] = state("running")
    with pytest.raises(girder_bids.JobAlreadyActive, match="h.job") as error:
        h.mriqc.run(ses(h))
    assert error.value.job_id == "j1"


def test_log_and_failure_tail(h, gc):
    run = launch(h, gc)
    gc.routes[RESULTS] = state("error", error={"message": "tool failed"})
    gc.routes[("GET", "job/j1")] = {"log": LOG}
    assert run.log() == "".join(LOG)
    assert run.log(tail=1) == "boom in sub-01"
    with pytest.raises(girder_bids.JobFailed) as error:
        run.wait()
    assert "boom in sub-***" in error.value.log_tail and "ses-01" not in error.value.log_tail
    assert "boom" not in str(error.value) and "log_tail" in str(error.value)
    gc.routes[("GET", "job/j1")] = http_error(403, "denied")
    with pytest.raises(girder_bids.PermissionDenied, match="administrators"):
        run.log()
    with pytest.raises(girder_bids.JobFailed) as error:
        run.wait()
    assert "visible only" in error.value.log_tail


def test_wait_verbose_prints_new_lines(h, gc, capsys):
    run = launch(h, gc)
    gc.routes[RESULTS] = ["seq", state("running"), state("running"), state("completed")]
    progress = {"current": 1, "total": 2, "message": "half"}
    gc.routes[("GET", "job/j1")] = ["seq", {"log": LOG[:1], "progress": progress},
                                    {"log": LOG[:2], "progress": progress}, {"log": LOG[1:]}]  # testa tagliata
    run.wait(verbose=True)
    assert capsys.readouterr().out == "[progress 50%] half\n" + "".join(LOG)


def test_batch_failed_has_session_and_skipped_are_downloaded(h, gc, tmp_path):
    gc.folder("e2", "ses-02", "s1")
    gc.routes[("GET", "bids_hive/batch/targets")] = {"targets": [
        {"folder_id": f, "subject_label": "sub-01", "session_label": s, "path": f"sub-01/{s}"}
        for f, s in (("e1", "ses-01"), ("e2", "ses-02"))]}
    gc.routes[("POST", "bids_hive/batch/run/mriqc")] = {"batch_id": "b1", "targets": [
        {"folderId": "e1", "path": "sub-01/ses-01", "jobId": "j1", "dispatch": "queued"},
        {"folderId": "e2", "path": "sub-01/ses-02", "jobId": None, "dispatch": "skipped", "message": "done"}]}
    batch = h.mriqc.run(Dataset(h, gc.folders["ds"]))
    assert repr(batch) == "<Batch mriqc ds001: 1 queued, 1 skipped [mriqc] id=b1>"
    gc.routes[RESULTS] = state("error", error={"message": "boom"})
    with pytest.raises(girder_bids.BatchFailed) as error:
        batch.wait()
    assert error.value.failed[0]["session"] == "sub-01/ses-01" and error.value.failed[0]["message"] == "boom"
    assert "sub-01" not in str(error.value)

    gc.folder("d", "derivatives", "ds")
    gc.folder("m", "mriqc", "d")
    gc.item("m", "sub-01_ses-02_T1w.html")
    gc.routes[("GET", "bids_hive/session/e2/results")] = state("completed", job="j0")
    assert set(batch.results()) == {"e2"}
    assert [p.name for p in batch.download(tmp_path)] == ["sub-01_ses-02_T1w.html"]


@pytest.mark.parametrize("level,cls", [(0, girder_bids.PermissionDenied), (1, girder_bids.NotFound)])
def test_empty_batch_distinguishes_read_only(h, gc, level, cls):
    gc.folders["e1"]["_accessLevel"] = level
    gc.routes[("GET", "bids_hive/batch/targets")] = {"targets": []}
    with pytest.raises(cls, match="WRITE"):
        h.mriqc.run(Dataset(h, gc.folders["ds"]))


def test_download_derivatives(h, gc, tmp_path):
    ds = Dataset(h, gc.folders["ds"])
    with pytest.raises(girder_bids.NotFound):
        ds.download_derivatives("mriqc", tmp_path)
    gc.folder("d", "derivatives", "ds")
    gc.folder("v", "bids-validator", "d")
    gc.folder("r", "reports", "v")
    gc.item("v", "dataset_description.json")
    gc.item("r", "report.json")
    paths = ds.download_derivatives("bids_validator", tmp_path)
    assert {p.relative_to(tmp_path).as_posix() for p in paths} == {"dataset_description.json",
                                                                  "reports/report.json"}


def test_repr_never_raises(h):
    assert repr(Dataset(h, h.gc.folders["ds"])) == "<Dataset ds001 id=ds>"
    assert repr(ses(h)) == "<Session ds001/sub-01/ses-01 id=e1>"
    assert "folder nope" in repr(girder_bids.Run(h, "mriqc", "nope", "j1"))


def test_history(h, gc):
    gc.routes[("GET", "bids_hive/folder/e1/jobs")] = [
        {"job_id": "j2", "tool": "mriqc", "status": "completed", "session_folder_id": "e1", "user": {"login": "you"},
         "params": {"timeout": 600, "params": {"x": 1}}, "tool_version": "26.1", "batch_id": "b1"},
        {"job_id": "j1", "tool": "mriqc", "status": "inactive", "session_folder_id": "e1", "user": {"login": None},
         "params": {}}]
    rows = ses(h).history("mriqc", limit=2)
    assert [(r["job_id"], r["status"], r["user"], r["version"], r["params"]) for r in rows] == [
        ("j2", "completed", "you", "26.1", {"x": 1, "timeout": 600}), ("j1", "queued", None, None, None)]
    assert rows[0]["session"] == "ds001/sub-01/ses-01" and rows[0]["batch_id"] == "b1"
    assert ("GET", "bids_hive/folder/e1/jobs", {"limit": 2, "toolId": "mriqc"}) in gc.calls
    assert not [c for c in gc.calls if c[1].startswith("job")]


def test_history_dataset_jobs(h, gc, caplog):
    """Validazione e mriqc-group: niente sessione, la cartella e' in `target_folder_id`."""
    gc.routes[("GET", "bids_hive/folder/ds/jobs")] = [
        {"job_id": job_id, "tool": tool, "status": "completed", "session_folder_id": None, "target_folder_id": "ds",
         "created": "c", "updated": "u", "params": params}
        for job_id, tool, params in (("j4", "mriqc-group", {"timeout": 600}), ("j3", "bids-validator", {}))]
    rows = Dataset(h, gc.folders["ds"]).history()
    assert [(r["job_id"], r["tool"], r["status"], r["created"], r["updated"], r["session"], r["folder_id"])
            for r in rows] == [("j4", "mriqc-group", "completed", "c", "u", "ds001", "ds"),
                               ("j3", "bids-validator", "completed", "c", "u", "ds001", "ds")]
    assert not caplog.records


# upload

@pytest.fixture
def local(tmp_path):
    root = tmp_path / "my study"
    anat = root / "sub-01" / "anat"
    anat.mkdir(parents=True)
    (root / ".git").mkdir()
    (root / ".git" / "x").write_text("x")
    (root / ".DS_Store").write_text("x")
    (root / "dataset_description.json").write_text("{}")
    (anat / "sub-01_T1w.json").write_text("{}")
    (anat / "sub-01_T1w.nii.gz").write_text("nifti")
    return root


def upload_gc():
    g = UploadFakeGC()
    g.folder("dest", "study-dest", "c", "collection")
    g.routes.update({
        ("GET", "user/me"): {"_id": "u", "login": "me"},
        ("POST", "bids_import/staging"): {"_id": "stg"},
        ("GET", "bids_import/staging/stg/check"): {"warnings": [{"code": "X", "path": "a"}]},
        ("POST", "bids_import/staging/stg/promote"): {"folder": {"_id": "stg", "name": "my_study"},
                                                      "warnings": [{"code": "X", "path": "a"}]},
        ("POST", "bids_import/dataset/stg/validate"): http_error(501, "not installed"),
    })
    return g


def test_upload_new(local):
    g = upload_gc()
    dataset = girder_bids.Hive(g).upload(local, "dest")
    assert dataset.id == "stg" and dataset.warnings and dataset.validation is None
    assert ("POST", "bids_import/staging",
            {"name": "my_study", "destinationType": "folder", "destinationId": "dest"}) in g.calls
    assert sorted(g.uploaded) == [("stg", "dataset_description.json"), ("stg/sub-01/anat", "sub-01_T1w.json"),
                                  ("stg/sub-01/anat", "sub-01_T1w.nii.gz")]


LATER, EARLIER = "2100-01-01T00:00:00+00:00", "2000-01-01T00:00:00+00:00"


def staged(local):
    """Staging interrotto dopo il raggruppamento del sidecar: NIfTI e JSON nello stesso item."""
    g = upload_gc()
    g.folder("root", "BIDS staging", "u", "user")
    g.folder("stg", "my_study", "root")["bidsImport"] = {"name": "my_study", "destinationId": "dest",
                                                         "created": "2026-01-01"}
    g.folder("stg/sub-01", "sub-01", "stg")
    g.folder("stg/sub-01/anat", "anat", "stg/sub-01")
    g.item("stg", "dataset_description.json")
    g.item("stg/sub-01/anat", "sub-01_T1w.nii.gz", "sub-01_T1w.json")
    for fid, size in (("f0", 2), ("f1", 5), ("f2", 2)):
        g.files[fid].update(size=size, created=LATER)
    for path in local.rglob("*"):
        os.utime(path, (1e9, 1e9))
    return g


def resume(g, local, **kwargs):
    girder_bids.Hive(g).upload(local, "dest", validate=False, **kwargs)
    assert not [c for c in g.calls if c[1] == "bids_import/staging"]


def test_resume_keeps_grouped_item(local):
    g = staged(local)
    resume(g, local, verbose=False)
    assert (g.deleted, g.uploaded, g.replaced) == ([], [], [])


def test_resume_replaces_only_the_stale_file(local):
    g = staged(local)
    g.files["f1"]["created"] = EARLIER  # NIfTI vecchio: il sidecar nello stesso item resta
    resume(g, local, verbose=False)
    assert (g.deleted, g.uploaded, g.replaced) == ([], [], ["f1"])


def test_resume_stops_before_deleting_what_is_not_local(local):
    g = staged(local)
    (local / "sub-01" / "anat" / "sub-01_T1w.json").unlink()
    with pytest.raises(girder_bids.Conflict, match="1 file.*--prune"):
        girder_bids.Hive(g).upload(local, "dest", validate=False, verbose=False)
    assert (g.deleted, g.uploaded, g.replaced) == ([], [], [])
    (local / "sub-01" / "anat" / "sub-01_T1w.nii.gz").unlink()  # tutto il soggetto: cartella intera assente
    with pytest.raises(girder_bids.Conflict, match="2 file"):
        girder_bids.Hive(g).upload(local, "dest", validate=False, verbose=False)
    assert g.deleted == []


def test_resume_removes_what_is_no_longer_local(local, capsys):
    g = staged(local)
    g.item("stg", "old.txt")
    g.item("stg/sub-01/anat", "old.json", "old.bval")
    g.folder("stg/sub-02", "sub-02", "stg")
    g.item("stg", "dataset_description.json")  # doppione
    resume(g, local, prune=True)
    assert sorted(g.deleted) == ["folder/stg/sub-02", "item/i2", "item/i3", "item/i4"]
    assert "Removed from the staging folder" in capsys.readouterr().out


@pytest.mark.parametrize("sha,mtime,current", [
    ("match", 4e9, True), ("other", 0, False), (None, 0, True),
    (None, 4102444800 - 60, False)])  # LATER meno un minuto: dentro il margine fra gli orologi
def test_already_there(tmp_path, sha, mtime, current):
    path = tmp_path / "x"
    path.write_text("ab")
    os.utime(path, (mtime, mtime))
    doc = {"size": 2, "created": LATER}
    if sha:
        doc["sha512"] = hashlib.sha512(b"ab" if sha == "match" else b"cd").hexdigest()
    assert upload_module._already_there(doc, path) is current


def test_upload_repeats_interrupted_promotion(local):
    g = upload_gc()
    moved = g.folder("stg", "my_study", "dest")
    moved["bidsImport"] = {"name": "my_study", "destinationId": "dest"}
    moved["creatorId"] = "u"
    ds = girder_bids.Hive(g).upload(local, "dest", validate=False, verbose=False)
    assert ds.id == "stg" and ds.repeated_promotion
    assert [c[1] for c in g.calls if c[0] == "POST"] == ["bids_import/staging/stg/promote"]
    assert not g.uploaded and not g.deleted
    g.routes[("POST", "bids_import/staging/stg/promote")] = http_error(403, "denied")
    with pytest.raises(girder_bids.PermissionDenied, match="administrator"):
        girder_bids.Hive(g).upload(local, "dest", validate=False, verbose=False)


@pytest.mark.parametrize("error,cls", [(http_error(400, "Path not found"), girder_bids.NotFound),
                                       (http_error(401, "who"), girder_bids.PermissionDenied),
                                       (http_error(403, "no"), girder_bids.PermissionDenied),
                                       (requests.ConnectionError(), girder_bids.GirderUnavailable)])
def test_upload_destination_errors(local, error, cls):
    g = upload_gc()

    def lookup(path):
        raise error

    g.resourceLookup = lookup
    with pytest.raises(cls) as raised:
        girder_bids.Hive(g).upload(local, "/collection/x")
    assert type(raised.value) is cls


def test_upload_rejects_two_links_to_one_folder(local):
    (local / "sub-02").symlink_to(local / "sub-01")
    with pytest.raises(girder_bids.GirderBidsError, match="same folder"):
        girder_bids.Hive(upload_gc()).upload(local, "dest")


def test_upload_rejects_broken_links(local):
    (local / "sub-01" / "anat" / "gone.nii.gz").symlink_to(local / "nowhere")
    with pytest.raises(girder_bids.GirderBidsError, match="broken links"):
        girder_bids.Hive(upload_gc()).upload(local, "dest")


def test_upload_refuses_interrupted_promotion_of_another_user(local):
    g = upload_gc()
    moved = g.folder("stg", "my_study", "dest")
    moved["bidsImport"] = {"name": "my_study", "destinationId": "dest"}
    moved["creatorId"] = "someone-else"
    with pytest.raises(girder_bids.Conflict, match="another user"):
        girder_bids.Hive(g).upload(local, "dest", validate=False, verbose=False)
    assert not [c for c in g.calls if c[0] == "POST"]


def test_timeout_on_a_queued_job_says_queued(h, gc, no_sleep):
    run = launch(h, gc)
    gc.routes[RESULTS] = state("queued")
    with pytest.raises(girder_bids.WaitTimeout, match="still queued on the server: no worker has taken it yet"):
        run.wait(timeout=10)
    gc.routes[RESULTS] = state("running")
    with pytest.raises(girder_bids.WaitTimeout, match="keeps running"):
        run.wait(timeout=10)


def test_il_motivo_della_coda_si_legge_da_cli_e_timeout(h, gc, no_sleep, capsys):
    run = launch(h, gc)
    gc.routes[RESULTS] = state("queued")
    why = "Waiting for a worker with at least 8 GiB of memory"
    gc.routes[("GET", "job/j1")] = {"progress": {"message": why}}
    with pytest.raises(girder_bids.WaitTimeout, match=f"no worker has taken it yet. {why}"):
        run.wait(timeout=10)
    assert run.queue_reason() == why
    args = argparse.Namespace(wait=False, json=False)
    cli._report(h, args, run)
    assert capsys.readouterr().out == f"job j1 mriqc: queued ({why})\n"
    args.json = True
    cli._report(h, args, run)
    assert json.loads(capsys.readouterr().out)["message"] == why
    gc.routes[("GET", "job/j1")] = http_error(403, "Read access denied")  # il log non e' di tutti
    assert run.queue_reason() == ""
