"""S2: revoca a sessione aperta (stesso token) e con un job in coda: negato alla richiesta successiva.

Test in-process corrispondenti: test_launch_access.py (upload_refused_after_write_is_revoked,
batch_status_hides_folders_no_longer_readable), test_pull_security.py::test_owner_who_lost_read_blocks_the_download,
test_qc.py::test_read_revoked_on_one_file.
"""
import errno
import json
import os

from sec import TOOL, Dataset, Probe, actors, call, expect, launch, qc_set, record, run, status

T = "S2"


def open_session(who, ds, qc):
    from girder_bids.mount import GirderFS

    reader, ses = who["reader"], ds.ses[0]
    fs, name = GirderFS(reader, ses), "/anat/sub-sec01_ses-a1_T1w.nii.gz"
    fs.getattr(name)  # elenco gia' in cache prima della revoca
    case = call(reader, "get", f"bids_hive/qc/{qc}/cases")[1][0]["id"]
    ops = {
        "folder": (f"folder/{ses}", None),
        "file download": (f"file/{ds.file[0]}/download", None),
        "session results": (f"bids_hive/session/{ses}/results", None),
        "job history": (f"bids_hive/folder/{ds.root}/jobs", None),
        "cohort export": ("bids_hive/cohort/export", {"rootId": ds.root}),
    }
    for label, (path, params) in ops.items():
        expect(T, f"before: {label}", status(reader, "get", path, params), 200)
    expect(T, "before: qc case", status(reader, "get", f"bids_hive/qc/{qc}/case/{case}"), 200)

    ds.access(owner=2)  # revoca del reader, il suo token resta lo stesso
    for label, (path, params) in ops.items():
        expect(T, f"after: {label}", status(reader, "get", path, params), 403)
    expect(T, "after: qc case", status(reader, "get", f"bids_hive/qc/{qc}/case/{case}"), 404)
    expect(T, "after: qc queue is empty", len(call(reader, "get", f"bids_hive/qc/{qc}/cases")[1]), 0)
    try:
        fs.open(name, os.O_RDONLY)
        got = "opened"
    except OSError as e:
        got = errno.errorcode.get(e.errno, "error")
    expect(T, "after: mount open with a cached listing", got, "EACCES")


def queued_job(who, ds, probe):
    owner, ses = who["owner"], ds.ses[0]
    job = launch(owner, ses)
    ds.access()  # revoca dell'owner mentre il job e' in coda
    expect(T, "queued job: folder [owner]", status(owner, "get", f"folder/{ses}"), 403)
    expect(T, "queued job: results [owner]", status(owner, "get", f"bids_hive/session/{ses}/results"), 403)
    expect(T, "queued job: relaunch [owner]",
           status(owner, "post", f"bids_hive/session/{ds.ses[1]}/run/{TOOL}"), 403)
    got, doc = call(owner, "get", f"job/{job}")
    expect(T, "queued job: own job document stays readable [owner]", got, 200)
    leaked = "sec01" in json.dumps(doc)
    record(T, "queued job: no subject label left in the job document [owner]", not leaked, "absent",
           "present" if leaked else "absent")
    # il claim riesce (il job e' in coda); conta che il worker non legga e non scriva piu' i dati
    worker = probe.take(job)
    expect(T, "queued job: worker download", status(worker, "get", f"bids_hive/job/{job}/file/{ds.file[0]}"), 403)
    expect(T, "queued job: worker upload",
           status(worker, "post", f"bids_hive/job/{job}/derivative",
                  {"name": "sub-sec01_ses-a1_T1w.json", "datatype": "anat"}, data=b"{}"), 403)


def main():
    who = actors(T)
    if not who:
        return
    ds = probe = qc = None
    try:
        probe = Probe(who)
        ds = Dataset(who)
        qc = qc_set(who, ds)
        open_session(who, ds, qc)
        ds.access(owner=2, reader=0)
        queued_job(who, ds, probe)
    finally:
        if qc:
            call(who["admin"], "delete", f"bids_hive/qc/{qc}")
        if probe:
            probe.remove()
        if ds:
            ds.remove()


run(T, main)
