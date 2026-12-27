"""Annulla i job rimasti del batch C3 (FreeSurfer) dopo il primo turno: decisione dell utente del 2026-12-26."""
import os

import girder_bids
import girder_client

BATCH = "6b300c2e54180fcbdc0921e9"


def connect():
    url = os.environ["GIRDER_API_URL"]
    token = girder_client.GirderClient(apiUrl=url).post(
        "api_key/token", data={"key": os.environ["GIRDER_API_KEY"].strip()})["authToken"]["token"]
    return girder_bids.connect(url, token=token)


h = connect()
print(h.gc.post(f"bids_hive/batch/{BATCH}/cancel"))
st = h.gc.get(f"bids_hive/batch/{BATCH}/status")
print({k: v for k, v in st.items() if k != "targets"})

