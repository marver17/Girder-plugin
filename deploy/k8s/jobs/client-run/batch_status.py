"""Riepilogo di un batch (GET bids_hive/batch/:id/status): conteggi per stato, nessuna etichetta. BATCH qui sotto."""
import collections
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
st = h.gc.get(f"bids_hive/batch/{BATCH}/status")
print(json.dumps({"summary": st.get("summary"), "done": st.get("done")}))
print(dict(collections.Counter(t.get("status") for t in st.get("targets", []))))
