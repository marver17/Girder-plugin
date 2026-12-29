"""S3: il token di un job su un altro job o un'altra cartella, dopo la fine, l'annullamento e il requeue.

Test in-process corrispondenti: bids_hive/plugin_tests/test_pull_security.py e test_pull_jobs.py.
"""
from sec import TOOL, Dataset, Probe, actors, call, expect, launch, run, status

T = "S3"
NAME = "sub-sec01_ses-a1_T1w.json"


def upload(token, job, name=NAME):
    return status(token, "post", f"bids_hive/job/{job}/derivative", {"name": name, "datatype": "anat"}, data=b"{}")


def read(token, job, file_id):
    return status(token, "get", f"bids_hive/job/{job}/file/{file_id}")


def results(token, job):
    return status(token, "post", f"bids_hive/job/{job}/results", json={"results": {}, "items": {}})


def scope(ds, a, token_a, b):
    expect(T, "own input readable", read(token_a, a, ds.file[0]), 200)
    expect(T, "file of the other session through own job", read(token_a, a, ds.file[1]), 403)
    expect(T, "file through the other job", read(token_a, b, ds.file[1]), 403)
    expect(T, "upload to the other job", upload(token_a, b, "sub-sec02_ses-a1_T1w.json"), 403)
    expect(T, "results to the other job", results(token_a, b), 403)
    expect(T, "state of the other job", status(token_a, "put", f"job/{b}", data={"status": 3}), (401, 403))
    expect(T, "other folder", status(token_a, "get", f"folder/{ds.ses[1]}"), (401, 403))
    expect(T, "other file", status(token_a, "get", f"file/{ds.file[1]}/download"), (401, 403))
    expect(T, "own folder over the generic API", status(token_a, "get", f"folder/{ds.ses[0]}"), (401, 403))
    expect(T, "create a folder", status(token_a, "post", "folder", {"parentId": ds.ses[0], "name": "x"}),
           (401, 403))
    expect(T, "delete an item", status(token_a, "delete", f"item/{ds.item[0]}"), (401, 403))
    expect(T, "no user identity", (call(token_a, "get", "user/me")[1] or {}).get("_id"), None)


def dead(case, ds, token, job):
    expect(T, f"{case}: read", read(token, job, ds.file[0]), 401)
    expect(T, f"{case}: upload", upload(token, job), 401)
    expect(T, f"{case}: results", results(token, job), 401)


def main():
    who = actors(T)
    if not who:
        return
    ds = probe = None
    try:
        probe = Probe(who)
        ds = Dataset(who)
        owner = who["owner"]
        a = launch(owner, ds.ses[0])
        token_a = probe.take(a)
        b = launch(owner, ds.ses[1])
        token_b = probe.take(b)
        scope(ds, a, token_a, b)

        expect(T, "end of job accepted", status(token_a, "put", f"job/{a}", data={"status": 3}), 200)
        dead("after success", ds, token_a, a)
        expect(T, "after success: state", status(token_a, "put", f"job/{a}", data={"status": 2}), 401)

        owner.post(f"bids_hive/session/{ds.ses[1]}/cancel/{TOOL}")
        # a CANCELED il job token resta apposta (il worker legge lo stato e si ferma), ma non legge ne' scrive
        expect(T, "after cancel: read", read(token_b, b, ds.file[1]), 409)
        expect(T, "after cancel: upload", upload(token_b, b, "sub-sec02_ses-a1_T1w.json"), 409)
        expect(T, "after cancel: back to running", status(token_b, "put", f"job/{b}", data={"status": 2}), 400)

        c = launch(owner, ds.ses[0], replace="true")
        old = probe.take(c)
        expect(T, "release accepted", status(old, "post", f"bids_hive/job/{c}/release"), 200)
        dead("after requeue", ds, old, c)
        new = probe.take(c)
        expect(T, "after requeue: new token reads", read(new, c, ds.file[0]), 200)
        expect(T, "after requeue: old token stays dead", read(old, c, ds.file[0]), 401)
    finally:
        if probe:
            probe.remove()
        if ds:
            ds.remove()


run(T, main)
