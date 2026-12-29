"""Batch di un tool sulle unita' di ds004199-a2, seguito fino alla fine, con i tempi presi dai job: serve C2, C3, C5,
C6, C7, C8. Argomenti (SCRIPT_ARGS): tool=mriqc n=0 (soggetti, 0 = tutti) variant=<nome, default unico> batch=<id di
un batch gia' lanciato: lo segue soltanto>
min=0.98 (quota di bersagli completati sotto la quale esce 1; e' la soglia di C2). Nei log solo ID e conteggi; una riga "CSV," per job e una riga JSON."""
import collections
import datetime
import json
import os
import statistics
import sys
import time

DATASET = "/collection/OpenNeuro/ds004199-a2"
PARAMS = {"mriqc": {"modality": "T1w", "nprocs": 4, "omp_nthreads": 4, "mem_gb": 12, "timeout": 5400},
          "freesurfer": {"openmp": 4, "timeout": 36000}, "lstai": {"timeout": 14400}}
RUNNING, TERMINAL = 2, (3, 4, 5)


def args():
    return dict(a.split("=", 1) for a in os.environ.get("SCRIPT_ARGS", "").split())


def connect():
    import girder_bids
    import girder_client
    url = os.environ["GIRDER_API_URL"]
    # la chiave nel corpo, non nella query
    token = girder_client.GirderClient(apiUrl=url).post(
        "api_key/token", data={"key": os.environ["GIRDER_API_KEY"].strip()})["authToken"]["token"]
    return girder_bids.connect(url, token=token)


def parse(stamp):
    return datetime.datetime.fromisoformat(stamp.replace("Z", "+00:00"))


def seconds(a, b):
    return (parse(b) - parse(a)).total_seconds()


def measure(job):
    """(stato, attesa in coda s, durata dell'ultima esecuzione s, numero di esecuzioni)."""
    stamps = job.get("timestamps") or []
    starts = [t["time"] for t in stamps if t["status"] == RUNNING]
    ends = [t["time"] for t in stamps if t["status"] in TERMINAL]
    wait = seconds(job["created"], starts[0]) if starts else None
    run = seconds(starts[-1], ends[-1]) if starts and ends else None
    return job["status"], wait, run, len(starts)


def retry(call):
    while True:
        try:
            return call()
        except Exception as e:  # Girder o MongoDB riavviati (C8): si riprova fino alla scadenza del Job
            print(f"{now()} retry: {type(e).__name__}", flush=True)
            time.sleep(20)


def now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%H:%M:%S")


def follow(h, batch_id):
    last, t0 = None, time.time()
    while True:
        st = retry(lambda: h.gc.get(f"bids_hive/batch/{batch_id}/status"))
        if st.get("summary") != last:
            last = st.get("summary")
            print(f"{now()} +{time.time() - t0:.0f}s {json.dumps(last)}", flush=True)
        if st.get("done"):
            return st
        time.sleep(15)


def verdict(statuses, targets, minimum):
    """Quota di bersagli del batch col job riuscito (3): i rifiutati al lancio contano come falliti."""
    return targets > 0 and sum(s == 3 for s in statuses) / targets >= minimum


def main():
    a = args()
    tool, n = a.get("tool", "mriqc"), int(a.get("n", 0))
    variant = a.get("variant") or f"t{int(time.time())}"
    h = connect()
    batch_id = a.get("batch")
    if not batch_id:
        root = h.dataset(DATASET)
        targets = h.gc.get("bids_hive/batch/targets", parameters={"folderId": root.id, "toolId": tool})["targets"]
        labels = sorted({t["subject_label"] for t in targets})[:n or None]
        body = {"rootFolderId": root.id,
                "targets": [{"folderId": t["folder_id"], "subjectLabel": t["subject_label"],
                             "sessionLabel": t["session_label"], "path": t["path"]}
                            for t in targets if t["subject_label"] in labels],
                "params": {**PARAMS[tool], "variant": variant}, "force": False, "skipCompleted": False}
        t0 = time.time()
        out = h.gc.post(f"bids_hive/batch/run/{tool}", json=body)
        batch_id = out["batch_id"]
        print(f"{now()} batch {batch_id} tool {tool} variant {variant}: "
              f"{sum(1 for t in out['targets'] if t.get('jobId'))} queued of {len(out['targets'])} "
              f"in {time.time() - t0:.2f} s", flush=True)
    st = follow(h, batch_id)
    ids = [t.get("jobId") or t.get("job_id") for t in st.get("targets", [])]
    jobs = [retry(lambda: h.gc.get(f"job/{i}")) for i in ids if i]
    rows = [(j["_id"], *measure(j)) for j in jobs]
    print("CSV,job,status,queue_s,run_s,executions")
    for r in rows:
        print("CSV," + ",".join("" if v is None else str(round(v) if isinstance(v, float) else v) for v in r))
    runs = [r[3] for r in rows if r[1] == 3 and r[3] is not None]
    ends = [t["time"] for j in jobs for t in j.get("timestamps") or [] if t["status"] in TERMINAL]
    total = seconds(min((j["created"] for j in jobs), key=parse), max(ends, key=parse)) if ends else None
    print(json.dumps({"batch": batch_id, "tool": tool, "variant": variant, "jobs": len(rows), "targets": len(ids),
                      "statuses": collections.Counter(r[1] for r in rows), "batch_seconds": total,
                      "jobs_per_hour": round(len(runs) / total * 3600, 1) if total else None,
                      "run_median_s": statistics.median(runs) if runs else None,
                      "retried_jobs": sum(r[4] > 1 for r in rows),
                      "failed": len(ids) - sum(r[1] == 3 for r in rows)}), flush=True)
    sys.exit(0 if verdict([r[1] for r in rows], len(ids), float(a.get("min", 0.98))) else 1)


def selftest():
    job = {"status": 3, "created": "2026-01-01T00:00:00+00:00",
           "timestamps": [{"status": 2, "time": "2026-01-01T00:00:10+00:00"},
                          {"status": 3, "time": "2026-01-01T00:01:10Z"}]}
    assert measure(job) == (3, 10, 60, 1)
    assert verdict([3] * 98 + [4] * 2, 100, 0.98) and not verdict([3] * 97, 100, 0.98) and not verdict([], 0, 0.98)
    print("selftest ok")


if __name__ == "__main__":
    selftest() if "--selftest" in sys.argv else main()
