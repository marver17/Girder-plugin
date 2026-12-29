"""Quante unita' di ds004199-a2 hanno T1w e FLAIR (ingressi di LST-AI) e quante sessioni ses-. Solo conteggi."""
import collections
import json
import os

DATASET = "/collection/OpenNeuro/ds004199-a2"


def connect():
    import girder_bids
    import girder_client
    url = os.environ["GIRDER_API_URL"]
    token = girder_client.GirderClient(apiUrl=url).post(
        "api_key/token", data={"key": os.environ["GIRDER_API_KEY"].strip()})["authToken"]["token"]
    return girder_bids.connect(url, token=token)


h = connect()
gc = h.gc
found = gc.get("bids_hive/cohort", parameters={"rootId": h.dataset(DATASET).id, "limit": 0})["rows"]
units = collections.defaultdict(collections.Counter)
for row in found:
    units[(row["sub"], row["ses"])][row["suffix"]] += 1
print(json.dumps({"units": len(units), "with_ses": sum(1 for _, ses in units if ses),
                  "t1w_and_flair": sum(1 for c in units.values() if c["T1w"] and c["FLAIR"]),
                  "exactly_one_each": sum(1 for c in units.values() if c["T1w"] == 1 and c["FLAIR"] == 1),
                  "images_by_suffix": sum(units.values(), collections.Counter())}))
