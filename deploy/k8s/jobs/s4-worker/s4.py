"""S4: secret errato, URL http pubblico, nomi con `../` nell'upload.

I casi sul secret non richiedono il Secret Kubernetes; URL e upload richiedono le API key.
Test in-process corrispondenti: test_pull_workers.py (401, test_setting_rejects),
test_pull_push.py::test_setting_rejects_invalid (URL), test_pull_results.py (nomi dei derivati); il secret del
worker push in hive-worker/tests/test_server.py::test_wrong_secret_is_403 (dal pod non e' raggiungibile:
NetworkPolicy).
"""
import requests

from sec import (API, SECRET_HEADER, TOOL, Dataset, Probe, actors, client, expect, launch, record, run, skip,
                 status)

T = "S4"


def wrong_secret():
    for label, headers in (("no secret", {}), ("empty", {SECRET_HEADER: ""}), ("wrong", {SECRET_HEADER: "x" * 43})):
        r = requests.post(f"{API}/bids_hive/workers/claim", headers=headers, json={"tools": ["mriqc"]}, timeout=60)
        expect(T, f"claim, {label}", r.status_code, 401)
        r = requests.get(f"{API}/bids_hive/workers/queue", headers=headers, timeout=60)
        expect(T, f"queue, {label}", r.status_code, 401)
    expect(T, "settings, anonymous", status(client(), "get", "bids_hive/settings"), 401)
    expect(T, "upload without a job token",
           status(client(), "post", f"bids_hive/job/{'0' * 24}/derivative", {"name": "x", "datatype": "anat"},
                  data=b"x"), 401)


def secret_misuse(probe):
    r = requests.get(f"{API}/bids_hive/workers/queue", params={SECRET_HEADER: probe.secret}, timeout=60)
    expect(T, "right secret in the query string", r.status_code, 401)
    code, payload = probe.claim(tools=("mriqc",))
    record(T, "tools not assigned to the worker are not served", code == 200 and payload["job"] is None)


def urls(who):
    admin = who["admin"]
    workers = admin.get("bids_hive/settings")["diadema.workers"]
    expect(T, "settings, non admin", status(who["owner"], "get", "bids_hive/settings"), 403)
    expect(T, "change workers, non admin",
           status(who["owner"], "put", "bids_hive/settings", json={"diadema.workers": []}), 403)
    for url in ("http://example.org:8000", "http://8.8.8.8:8000", "http://[2600::1]:8000", "ftp://s-bad:21"):
        bad = {"name": "s-bad", "mode": "push", "url": url, "tools": [TOOL], "enabled": False}  # mai contattato
        got = status(admin, "put", "bids_hive/settings", json={"diadema.workers": workers + [bad]})
        expect(T, f"worker URL {url}", got, 400)
        if got == 200:  # difetto: si rimette la configurazione di prima
            admin.put("bids_hive/settings", json={"diadema.workers": workers})


def names(who, ds, probe):
    job = launch(who["owner"], ds.ses[0])
    token = probe.take(job)

    def post(**params):
        return status(token, "post", f"bids_hive/job/{job}/derivative", params, data=b"{}")

    good = "sub-sec01_ses-a1_T1w.json"
    for name, datatype in (("../x", "anat"), ("sub-sec01_ses-a1_../x", "anat"), ("sub-sec01_ses-a1_a/b", "anat"),
                           ("sub-sec01_ses-a1_a\\b", "anat"), (".hidden", "anat"),
                           ("sub-sec02_ses-a1_T1w.json", "anat"), (good, "../anat"), (good, "derivatives")):
        expect(T, f"upload name={name!r} datatype={datatype!r}", post(name=name, datatype=datatype), 400)
    expect(T, "upload tree path ../x", post(name="x", datatype="tree", path="../x"), 400)
    expect(T, "upload anat path ..", post(name=good, datatype="anat", path=".."), 400)
    expect(T, "a valid name is accepted", post(name=good, datatype="anat"), 200)


def main():
    wrong_secret()
    who = actors(T)
    if not who:
        skip(T, "worker URL and upload names", "need the Secret neurogirder-sectest")
        return
    urls(who)
    ds = probe = None
    try:
        probe = Probe(who)
        ds = Dataset(who)
        secret_misuse(probe)
        names(who, ds, probe)
    finally:
        if probe:
            probe.remove()
        if ds:
            ds.remove()


run(T, main)
