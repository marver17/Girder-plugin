"""Segue un batch gia' lanciato fino alla fine (GET batch/:id/status ogni 60 s), regge errori temporanei di Girder. Solo conteggi."""
import collections
import time
import json
import os

import girder_bids
import girder_client

BATCH = "6b2fefc954180fcbdc0907fd"  # C2 su tutti i soggetti


def connect():
    url = os.environ["GIRDER_API_URL"]
    token = girder_client.GirderClient(apiUrl=url).post(
        "api_key/token", data={"key": os.environ["GIRDER_API_KEY"].strip()})["authToken"]["token"]
    return girder_bids.connect(url, token=token)


h = connect()
t0 = time.time()
while True:
    try:
        st = h.gc.get(f"bids_hive/batch/{BATCH}/status")
    except Exception as e:  # Girder o MongoDB riavviati: si riprova
        print(f"{time.time() - t0:.0f} s: {type(e).__name__}", flush=True)
        time.sleep(60)
        continue
    print(f"{time.time() - t0:.0f} s: {json.dumps(st.get('summary'))}", flush=True)
    if st.get("done"):
        break
    time.sleep(60)
print(dict(collections.Counter(t.get("status") for t in st.get("targets", []))), flush=True)
