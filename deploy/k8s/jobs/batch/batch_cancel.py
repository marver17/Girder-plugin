"""C9: batch MRIQC su 6 soggetti (variante unica), annulla un job in esecuzione e poi l'intero batch; misura i
secondi fino allo stato annullato e controlla che la variante non abbia derivati. Solo ID e conteggi.
Esce 1 se un annullamento impiega 60 s o piu', se un job non risulta annullato o se la variante ha derivati."""
import json
import os
import sys
import time

DATASET = "/collection/OpenNeuro/ds004199-a2"
PARAMS = {"modality": "T1w", "nprocs": 4, "omp_nthreads": 4, "mem_gb": 12, "timeout": 5400}
ACTIVE = (0, 1, 2)  # inattivo, in coda, in esecuzione
RUNNING, CANCELED = 2, 5
MAX_S = 60


def connect():
    import girder_bids
    import girder_client
    url = os.environ["GIRDER_API_URL"]
    token = girder_client.GirderClient(apiUrl=url).post(
        "api_key/token", data={"key": os.environ["GIRDER_API_KEY"].strip()})["authToken"]["token"]
    return girder_bids.connect(url, token=token)


def wait_until(check, limit=900):
    t0 = time.time()
    while not check():
        if time.time() - t0 > limit:
            raise SystemExit("timeout")
        time.sleep(2)
    return round(time.time() - t0, 1)


def items(gc, folder):
    """Item sotto la cartella, a tutti i livelli."""
    return (sum(1 for _ in gc.listItem(folder))
            + sum(items(gc, s["_id"]) for s in gc.listFolder(folder, parentFolderType="folder")))


def verdict(one, everything, statuses, derived):
    return (one < MAX_S and everything < MAX_S and bool(statuses)
            and all(s == CANCELED for s in statuses) and derived == 0)


def main():
    h = connect()
    variant = f"c9x{int(time.time())}"
    root = h.dataset(DATASET)
    targets = h.gc.get("bids_hive/batch/targets", parameters={"folderId": root.id, "toolId": "mriqc"})["targets"]
    targets = sorted(targets, key=lambda t: t["subject_label"])[:6]
    out = h.gc.post("bids_hive/batch/run/mriqc", json={
        "rootFolderId": root.id,
        "targets": [{"folderId": t["folder_id"], "subjectLabel": t["subject_label"], "sessionLabel": t["session_label"],
                     "path": t["path"]} for t in targets],
        "params": {**PARAMS, "variant": variant}, "force": False, "skipCompleted": False})
    jobs = {t["folderId"]: t["jobId"] for t in out["targets"] if t.get("jobId")}

    def status(job_id):
        return h.gc.get(f"job/{job_id}")["status"]

    print(f"batch {out['batch_id']} variant {variant}: {len(jobs)} jobs", flush=True)
    running = []
    wait_until(lambda: running.extend((f, j) for f, j in jobs.items() if status(j) == RUNNING) or running)
    time.sleep(120)  # che MRIQC sia partito davvero
    folder, job = running[0]
    h.gc.post(f"bids_hive/session/{folder}/cancel/mriqc")
    one = wait_until(lambda: status(job) == CANCELED)
    print(f"one job cancelled in {one} s ({job})", flush=True)
    h.gc.post(f"bids_hive/batch/{out['batch_id']}/cancel")
    everything = wait_until(lambda: not any(status(j) in ACTIVE for j in jobs.values()))
    time.sleep(90)  # un worker che non si fosse fermato caricherebbe ora
    derivatives = next(iter(h.gc.listFolder(root.id, parentFolderType="folder", name="derivatives")))
    pipeline = next(iter(h.gc.listFolder(derivatives["_id"], parentFolderType="folder", name=f"mriqc-{variant}")), None)
    # i derivati stanno sotto sub-*: dataset_description.json e log della pipeline non contano
    derived = sum(items(h.gc, s["_id"]) for s in h.gc.listFolder(pipeline["_id"], parentFolderType="folder")
                  if s["name"].startswith("sub-")) if pipeline else 0
    final = [status(j) for j in jobs.values()]
    ok = verdict(one, everything, final, derived)
    print(json.dumps({"test": "C9", "one_job_s": one, "batch_s": everything,
                      "statuses": final, "variant": variant, "pipeline": bool(pipeline),
                      "derived_items": derived, "ok": ok}), flush=True)
    sys.exit(0 if ok else 1)


def selftest():
    assert verdict(5, 10, [5, 5], 0) and not verdict(5, 60, [5], 0) and not verdict(5, 10, [3, 5], 0)
    assert not verdict(5, 10, [5], 1) and not verdict(5, 10, [], 0)
    print("selftest ok")


if __name__ == "__main__":
    selftest() if "--selftest" in sys.argv else main()
