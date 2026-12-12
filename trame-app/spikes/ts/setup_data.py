"""Spike TS: crea utenti e dati sintetici `ts-spike-*` nello stack dev (admin da variabili d'ambiente)."""
import json, os, secrets, sys, tempfile
from pathlib import Path

import girder_client
import nibabel as nib
import numpy as np

API = os.environ.get("GIRDER_API", "http://girder-dev:8080/api/v1")
OUT = Path(os.environ["TS_OUT"])  # cartella scratchpad (file 600)

gc = girder_client.GirderClient(apiUrl=API)
gc.authenticate(os.environ["GIRDER_ADMIN_LOGIN"], os.environ["GIRDER_ADMIN_PASSWORD"])

ids, creds = {}, []
for n in ("alice", "bob"):
    pw = secrets.token_urlsafe(16)
    u = gc.post("user", parameters=dict(login=f"ts-spike-{n}", password=pw, email=f"ts-spike-{n}@example.invalid",
                                         firstName="Ts", lastName=n))
    ids[n] = u["_id"]
    creds.append(f"TS_{n.upper()}_LOGIN=ts-spike-{n}\nTS_{n.upper()}_PASSWORD={pw}\n")
(OUT / "users.env").write_text("".join(creds)); os.chmod(OUT / "users.env", 0o600)

coll = gc.post("collection", parameters=dict(name="ts-spike-coll", public="false"))
ids["coll"] = coll["_id"]
acc = lambda d: json.dumps({"users": d, "groups": []})
gc.put(f"collection/{coll['_id']}/access", parameters=dict(access=acc([
    {"id": ids["alice"], "level": 1}, {"id": ids["bob"], "level": 0}]), public="false"))

def folder(parent, ptype, name, users=None):
    f = gc.post("folder", parameters=dict(parentId=parent, parentType=ptype, name=name))
    if users is not None:
        gc.put(f"folder/{f['_id']}/access", parameters=dict(access=acc(users), public="false", recurse="false"))
    return f

A = {"id": ids["alice"], "level": 1}
B = {"id": ids["bob"], "level": 0}
s1 = folder(coll["_id"], "collection", "sub-01", [A])          # bob non ha accesso
s2 = folder(coll["_id"], "collection", "sub-02", [A, B])
ids["sub01"], ids["sub02"] = s1["_id"], s2["_id"]
anat = {}
for k, s in (("sub01", s1), ("sub02", s2)):
    ses = folder(s["_id"], "folder", "ses-01")
    anat[k] = folder(ses["_id"], "folder", "anat")
    ids[f"anat_{k}"] = anat[k]["_id"]

tmp = Path(tempfile.mkdtemp())
for k, n, tag in (("sub01", 3, "ts-secret-marker"), ("sub02", 25, "ts-visible-marker")):
    for i in range(n):
        p = tmp / f"sub-{k[-2:]}_ses-01_run-{i:02d}_T1w.nii.gz"
        nib.save(nib.Nifti1Image(np.random.rand(8, 8, 8).astype("float32"), np.eye(4)), p)
        it = gc.createItem(anat[k]["_id"], p.name)
        gc.uploadFileToItem(it["_id"], str(p))
        gc.addMetadataToItem(it["_id"], {"bids": {"subject": k[-2:], "session": "01", "modality": "T1w"}, "tag": tag})
(OUT / "ids.json").write_text(json.dumps(ids)); os.chmod(OUT / "ids.json", 0o600)
print("creato", {k: v for k, v in ids.items()})
