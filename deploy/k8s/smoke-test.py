#!/usr/bin/env python3
"""Prova di un deploy: registra il worker bids-validator, approva il manifest, valida un dataset sintetico,
copia una cartella (coda `local`) e cancella tutto. Solo libreria standard, TLS sempre verificato.

  smoke-test.py --overlay minikube --ip <IP Ingress> [--register-only]

--ip risolve i nomi *.neurogirder.internal senza toccare /etc/hosts. --register-only si ferma dopo la
registrazione del worker (cluster vero: il manifest lo approva l'admin dalla pagina Workers).
"""
import argparse
import base64
import gzip
import json
import socket
import ssl
import struct
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

HOST = "girder.neurogirder.internal"
API = f"https://{HOST}/api/v1"

p = argparse.ArgumentParser()
p.add_argument("--overlay", default="minikube")
p.add_argument("--ip")
p.add_argument("--register-only", action="store_true")
a = p.parse_args()

overlay = Path(__file__).parent / "overlays" / a.overlay
env = dict(line.split("=", 1) for line in (overlay / ".env").read_text().split())
if a.ip:
    _resolve = socket.getaddrinfo
    socket.getaddrinfo = lambda host, *args, **kw: _resolve(a.ip if host == HOST else host, *args, **kw)
ctx = ssl.create_default_context(cafile=str(overlay / "certs" / "ca.crt"))
token = None


def call(method, path, data=None, headers=None, **params):
    url = f"{API}/{path}" + ("?" + urllib.parse.urlencode(params) if params else "")
    headers = {"Content-Type": "application/octet-stream", **(headers or {})}  # senza: urllib manda un form
    if token:
        headers["Girder-Token"] = token
    if data is None and method in ("POST", "PUT"):
        data = b""
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, context=ctx, timeout=60) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        sys.exit(f"{method} {path}: {e.code} {e.read()[:300]!r}")


def wait(what, read, done, seconds=300):
    for _ in range(seconds // 3):
        value = read()
        if done(value):
            return value
        time.sleep(3)
    sys.exit(f"timeout: {what}: {value}")


def upload(folder, name, content):
    call("POST", "file", data=content, parentType="folder", parentId=folder, name=name, size=len(content))


def mkdir(parent, name):
    return call("POST", "folder", parentType="folder", parentId=parent, name=name)["_id"]


def nifti():
    h = bytearray(352)
    struct.pack_into("<i", h, 0, 348)
    struct.pack_into("<8h", h, 40, 3, 8, 8, 8, 1, 1, 1, 1)
    struct.pack_into("<2h", h, 70, 4, 16)
    struct.pack_into("<8f", h, 76, 1, 1, 1, 1, 1, 1, 1, 1)
    struct.pack_into("<f", h, 108, 352)
    h[344:348] = b"n+1\0"
    return gzip.compress(bytes(h) + bytes(8 * 8 * 8 * 2))


auth = base64.b64encode(f"admin:{env['GIRDER_ADMIN_PASSWORD']}".encode()).decode()
me = call("GET", "user/authentication", headers={"Authorization": f"Basic {auth}"})
token, user = me["authToken"]["token"], me["user"]["_id"]
print("login: ok")

# il setting si riscrive per intero: gli altri worker gia' registrati restano
workers = call("GET", "system/setting", key="diadema.workers") or []
workers = [w for w in workers if w["name"] != "validator"] + [{
    "name": "validator", "mode": "push", "url": "http://bids-validator-worker:8000",
    "tools": ["bids-validator"], "secret": env["BIDS_VALIDATOR_WORKER_SECRET"]}]
# nel corpo, non nella query string: il secret finirebbe nel log degli accessi di Girder
call("PUT", "system/setting", urllib.parse.urlencode({"key": "diadema.workers", "value": json.dumps(workers)}).encode(),
     headers={"Content-Type": "application/x-www-form-urlencoded"})
print("worker registrato")
if a.register_only:
    sys.exit(0)

test = call("POST", "bids_hive/workers/test", name="validator")
assert test["ok"], test
call("POST", "bids_hive/workers/manifest/approve", name="validator", tool="bids-validator",
     digest=test["manifests"]["bids-validator"]["digest"])
print("manifest approvato")

private = next(f["_id"] for f in call("GET", "folder", parentType="user", parentId=user) if f["name"] == "Private")
ds = call("POST", "bids_import/staging", name=f"smoke-{int(time.time())}", destinationType="folder",
          destinationId=private)["_id"]
copy = None
try:
    upload(ds, "dataset_description.json", b'{"Name": "smoke", "BIDSVersion": "1.9.0"}')
    anat = mkdir(mkdir(mkdir(ds, "sub-01"), "ses-01"), "anat")
    upload(anat, "sub-01_ses-01_T1w.nii.gz", nifti())
    call("POST", f"bids_import/dataset/{ds}/validate")
    state = wait("validazione", lambda: call("GET", f"bids_import/dataset/{ds}/validation"),
                 lambda s: s.get("status") not in (None, "queued", "running", "processing", "pending"))
    print("validazione:", state.get("status"), json.dumps(state)[:300])
    assert state.get("status") in ("completed", "success", "done"), state
    # copia di cartella: la esegue celery-worker dalla coda `local`
    call("POST", f"folder/{ds}/copy", parentType="folder", parentId=private, name="smoke-copy", progress="false")
    found = wait("copia", lambda: call("GET", "folder", parentType="folder", parentId=private, name="smoke-copy"),
                 bool, 120)
    copy = found[0]["_id"]
    wait("copia", lambda: call("GET", f"folder/{copy}/details"), lambda d: d["nFolders"] >= 1, 120)
    print("copia cartella: ok")
finally:
    for folder in (ds, copy):
        if folder:
            call("DELETE", f"folder/{folder}")
    print("dati di prova cancellati")
