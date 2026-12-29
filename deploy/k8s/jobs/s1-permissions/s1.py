"""S1: matrice utente x operazione via REST con id diretti. L'estraneo non vede ne' conta nulla.

Test in-process corrispondenti (qui la conferma end-to-end): bids_hive/plugin_tests/test_launch_access.py,
test_security_p0s.py, test_readonly_scope.py, test_qc.py::test_permissions_every_route, test_cohort.py::test_acl.
"""
import errno
import os

from sec import TOOL, Dataset, Probe, actors, call, expect, launch, nifti, qc_set, record, run, status

T = "S1"
ORDER = ("anon", "stranger", "reader", "owner", "admin")
READ = (401, 403, 200, 200, 200)
DENIED = (401, 403, 403, None, None)


def row(who, case, codes, method, path, params=None, **kw):
    """Una riga della matrice; `codes` nell'ordine di ORDER, None = attore non provato."""
    for actor, code in zip(ORDER, codes):
        if code is not None:
            expect(T, f"{case} [{actor}]", status(who[actor], method, path, params, **kw), code)


def fs_result(action):
    try:
        return action()
    except OSError as e:
        return errno.errorcode.get(e.errno, "error")


def mount(who, ds):
    """Il filesystem del mount di girder_bids (stesse chiamate REST), senza FUSE."""
    from girder_bids.mount import GirderFS

    name = "/anat/sub-sec01_ses-a1_T1w.nii.gz"

    def read(fs):
        fs.readdir("/", 0)
        fh = fs.open(name, os.O_RDONLY)
        return "read" if fs.read(name, 10**6, 0, fh) == nifti() else "wrong bytes"

    for actor in ORDER:
        expect(T, f"mount read [{actor}]", fs_result(lambda: read(GirderFS(who[actor], ds.ses[0]))),
               "EACCES" if actor in ("anon", "stranger") else "read")
    fs = GirderFS(who["owner"], ds.ses[0])
    expect(T, "mount write [owner]", fs_result(lambda: fs.open(name, os.O_WRONLY) and "opened"), "EROFS")


def view(who, ds, job, batch, qc):
    ses, item, file = ds.ses[0], ds.item[0], ds.file[0]
    row(who, "view folder", READ, "get", f"folder/{ses}")
    row(who, "view folder counts", READ, "get", f"folder/{ses}/details")
    row(who, "view item", READ, "get", f"item/{item}")
    row(who, "list items", READ, "get", "item", {"folderId": ds.anat})
    row(who, "view file", READ, "get", f"file/{file}")
    row(who, "session results", READ, "get", f"bids_hive/session/{ses}/results")
    row(who, "session files", READ, "get", f"bids_hive/session/{ses}/files")
    row(who, "participant label", READ, "get", f"bids_hive/session/{ses}/participant_label")
    row(who, "job history", READ, "get", f"bids_hive/folder/{ds.root}/jobs")
    row(who, "batch targets", READ, "get", "bids_hive/batch/targets", {"folderId": ds.root, "toolId": TOOL})
    row(who, "job document and log", (401, 403, 403, 200, 200), "get", f"job/{job}")
    row(who, "batch status", (401, 403, 403, 200, 200), "get", f"bids_hive/batch/{batch}/status")
    for actor in ("stranger", "reader"):
        listed = call(who[actor], "get", "bids_hive/batch")[1]
        record(T, f"batch list hides it [{actor}]", all(b["batch_id"] != batch for b in listed))
    found = call(who["stranger"], "get", "resource/search",
                 {"q": "sub-sec", "mode": "prefix", "types": '["folder", "item"]'})[1]
    ids = {d["_id"] for docs in found.values() for d in docs}
    record(T, "search finds nothing [stranger]", not ids & {*ds.ses, *ds.item})

    row(who, "download item", READ, "get", f"item/{item}/download", stream=True)
    row(who, "download file", READ, "get", f"file/{file}/download", stream=True)
    row(who, "download folder", READ, "get", f"folder/{ds.root}/download", stream=True)
    row(who, "download resources", READ, "get", "resource/download", {"resources": f'{{"item": ["{item}"]}}'},
        stream=True)

    root = {"rootId": ds.root}
    row(who, "cohort search", READ, "get", "bids_hive/cohort", root)
    row(who, "cohort export", READ, "get", "bids_hive/cohort/export", root)
    for actor, seen in (("stranger", False), ("reader", True)):
        rows = call(who[actor], "get", "bids_hive/cohort", {"sub": "sec01,sec02", "limit": 0})[1]["rows"]
        record(T, f"cohort without root {'shows' if seen else 'does not count'} the dataset [{actor}]",
               any(r["rootId"] == ds.root for r in rows) is seen)
        listed = call(who[actor], "get", "bids_hive/cohort/datasets", {"limit": 0})[1]["datasets"]
        record(T, f"dataset menu {'shows' if seen else 'hides'} it [{actor}]",
               any(d["id"] == ds.root for d in listed) is seen)

    for actor in ("stranger", "reader", "owner"):
        listed = call(who[actor], "get", "bids_hive/qc", {"limit": 0})[1]
        record(T, f"qc list [{actor}]", any(s["id"] == qc for s in listed) is (actor != "stranger"))
    case = call(who["owner"], "get", f"bids_hive/qc/{qc}/cases")[1][0]["id"]
    for label, path in (("set", ""), ("cases", "/cases"), ("case", f"/case/{case}"), ("export", "/export")):
        row(who, f"qc {label}", READ, "get", f"bids_hive/qc/{qc}{path}")
    create = {"source": "regola", "rule": '{"base": {"suffix": "T1w"}}', "rootId": ds.root, "dryRun": "true"}
    row(who, "qc create from the dataset", (401, 403, None, 200, None), "post", "bids_hive/qc", create)
    for actor, code in zip(ORDER, READ):
        revision = (call(who["admin"], "get", f"bids_hive/qc/{qc}/case/{case}")[1] or {}).get("revision")
        expect(T, f"qc outcome [{actor}]", status(who[actor], "post", f"bids_hive/qc/{qc}/case/{case}/outcome",
                                                  json={"outcome": "pass", "revision": revision}), code)
    row(who, "qc raters", DENIED, "put", f"bids_hive/qc/{qc}/raters", {"userIds": "[]"})
    row(who, "qc close", DENIED, "put", f"bids_hive/qc/{qc}/close")
    row(who, "qc delete", DENIED, "delete", f"bids_hive/qc/{qc}")
    mount(who, ds)


def launch_and_cancel(who, ds, job, batch):
    ses = ds.ses[0]
    row(who, "launch (dry run)", (401, 403, 403, 200, 200), "post",
        f"bids_hive/session/{ds.ses[1]}/run/{TOOL}", {"dryRun": "true"})
    body = {"rootFolderId": ds.root, "targets": [{"folderId": s} for s in ds.ses], "dryRun": True}
    for actor, code in zip(ORDER, READ):
        got, out = call(who[actor], "post", f"bids_hive/batch/run/{TOOL}", json=body)
        expect(T, f"batch launch (dry run) [{actor}]", got, code)
        if actor == "reader" and got == 200:
            expect(T, "batch launch queues nothing [reader]", out["wouldQueue"], 0)

    row(who, "cancel session job", DENIED, "post", f"bids_hive/session/{ses}/cancel/{TOOL}")
    row(who, "reset session job", DENIED, "post", f"bids_hive/session/{ses}/reset/{TOOL}")
    row(who, "cancel job (core)", DENIED, "put", f"job/{job}/cancel")
    row(who, "cancel batch", DENIED, "post", f"bids_hive/batch/{batch}/cancel")
    expect(T, "job still queued after the refusals", who["admin"].get(f"job/{job}")["status"], 1)
    row(who, "cancel session job", (None, None, None, 200, None), "post", f"bids_hive/session/{ses}/cancel/{TOOL}")
    row(who, "cancel batch", (None, None, None, None, 200), "post", f"bids_hive/batch/{batch}/cancel")


def main():
    who = actors(T)
    if not who:
        return
    ds = probe = qc = None
    try:
        probe = Probe(who)
        ds = Dataset(who)
        job = launch(who["owner"], ds.ses[0])
        batch = who["owner"].post(f"bids_hive/batch/run/{TOOL}",
                                  json={"rootFolderId": ds.root, "targets": [{"folderId": ds.ses[1]}]})["batch_id"]
        qc = qc_set(who, ds)
        view(who, ds, job, batch, qc)
        launch_and_cancel(who, ds, job, batch)
    finally:
        if qc:
            call(who["admin"], "delete", f"bids_hive/qc/{qc}")
        if probe:
            probe.remove()
        if ds:
            ds.remove()


run(T, main)
