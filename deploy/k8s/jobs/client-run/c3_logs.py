"""Ultime righe del log dei job del batch C3 (FreeSurfer), con le etichette sub-/ses- mascherate. Solo diagnosi."""
import os
import re

import girder_bids
import girder_client

BATCH = "6b300c2e54180fcbdc0921e9"


def connect():
    url = os.environ["GIRDER_API_URL"]
    token = girder_client.GirderClient(apiUrl=url).post(
        "api_key/token", data={"key": os.environ["GIRDER_API_KEY"].strip()})["authToken"]["token"]
    return girder_bids.connect(url, token=token)


h = connect()
st = h.gc.get(f"bids_hive/batch/{BATCH}/status")
for i, t in enumerate(st.get("targets", [])):
    job = h.gc.get(f"job/{t['jobId']}") if t.get("jobId") else {}
    log = job.get("log") or []
    text = "".join(log) if isinstance(log, list) else str(log)
    lines = re.sub(r"(sub|ses)-[A-Za-z0-9]+", r"\1-X", text).splitlines()
    att = {k: job.get(k) for k in ("status", "updated") }
    lease = {k: v for k, v in (job.get("diadema") or {}).items() if k in ("attempts", "lease_expires", "worker", "attempt")}
    print(f"== target {i}: folder status {t.get('status')}, job {att}, {lease}, {len(lines)} log lines")
    print("\n".join(l for l in lines[-40:] if "Lease" in l or "attempt" in l.lower() or "requeue" in l.lower() or "OOM" in l or "killed" in l.lower()))
