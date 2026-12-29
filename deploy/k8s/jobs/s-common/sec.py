"""Parte comune dei test di sicurezza S1-S4 (docs/suite-test-alfa.md, L5), eseguiti nel cluster.

Attori dalle API key del Secret `neurogirder-sectest`; dati solo sintetici, in una collection privata creata a ogni
corsa e cancellata alla fine. Il tool `secprobe` e il worker pull `s-probe` sono temporanei: nessun worker vero offre
`secprobe`, quindi i job dei test non avviano calcolo. In uscita solo nomi dei casi, codici e conteggi: mai corpi di
risposta, token, chiavi o percorsi.
"""
import gzip
import io
import json
import os
import struct
import sys
import uuid

import girder_client
import requests

API = os.environ.get("GIRDER_API_URL", "").rstrip("/")
ROLES = ("admin", "owner", "reader", "stranger")
TOOL, PROBE = "secprobe", "s-probe"
MANIFEST = {"tool": TOOL, "version": 1, "name": "secprobe", "title": "Security probe",
            "inputs": {"mode": "all_matching", "modalities": ["T1w"], "layout": "bids"},
            "command": ["true"], "results": {"per_input": {"derivatives": ["*.json"]}}}
SECRET_HEADER = "X-Diadema-Worker-Secret"
RESULTS = []
SKIPPED = []


def env(name):
    return os.environ.get(name, "").strip()


def client(token=None):
    gc = girder_client.GirderClient(apiUrl=API)
    if token:
        gc.token = token
    return gc


def login(role):
    # la chiave nel corpo, non nella query
    token = client().post("api_key/token", data={"key": env(f"{role.upper()}_API_KEY")})["authToken"]["token"]
    return client(token)


def actors(test):
    """{ruolo: client} piu' `anon`. Senza le quattro chiavi: {} (il chiamante salta i casi)."""
    missing = [r for r in ROLES if not env(f"{r.upper()}_API_KEY")]
    if missing:
        skip(test, "API keys", f"missing in the Secret: {', '.join(missing)}")
        return {}
    who = {r: login(r) for r in ROLES}
    me = {r: who[r].get("user/me") for r in ROLES}
    # senza quattro utenti diversi, con il solo admin amministratore, la matrice non proverebbe nulla
    if len({u["_id"] for u in me.values()}) != 4 or not me["admin"]["admin"] \
            or any(me[r]["admin"] for r in ROLES[1:]):
        raise SystemExit("the four keys must belong to four different users, only `admin` being a site admin")
    who["anon"] = client()
    who["ids"] = {r: me[r]["_id"] for r in ROLES}
    return who


def call(gc, method, path, params=None, **kw):
    """(stato, corpo JSON o None). Il corpo serve ai controlli, non si stampa mai."""
    try:
        resp = gc.sendRestRequest(method, path, parameters=params, jsonResp=False, **kw)
    except girder_client.HttpError as e:
        return e.status, None
    try:
        return resp.status_code, resp.json()
    except ValueError:
        return resp.status_code, resp.content


def status(gc, method, path, params=None, **kw):
    return call(gc, method, path, params, **kw)[0]


def record(test, case, ok, expected="", got=""):
    RESULTS.append(bool(ok))
    print(json.dumps({"test": test, "case": case, "expected": expected, "got": got,
                      "result": "pass" if ok else "FAIL"}), flush=True)


def expect(test, case, got, expected):
    allowed = expected if isinstance(expected, tuple) else (expected,)
    record(test, case, got in allowed, "|".join(map(str, allowed)), got)


def skip(test, case, why):
    SKIPPED.append(case)
    print(json.dumps({"test": test, "case": case, "result": "skipped", "why": why}), flush=True)


def finish(test):
    failed = RESULTS.count(False)
    print(json.dumps({"test": test, "summary": True, "cases": len(RESULTS), "failed": failed,
                      "skipped": len(SKIPPED)}), flush=True)
    # un caso saltato (mancano le chiavi) o nessun caso non e' un test superato
    sys.exit(1 if failed or SKIPPED or not RESULTS else 0)


def run(test, body):
    """Errori senza traceback: il messaggio di girder_client contiene il corpo della risposta."""
    try:
        body()
    except SystemExit:
        raise
    except Exception as e:
        where = e.__traceback__
        while where.tb_next and where.tb_next.tb_frame.f_code.co_filename.startswith("/opt/script"):
            where = where.tb_next
        record(test, "setup", False, "no error",
               f"{type(e).__name__} {getattr(e, 'status', '')} at line {where.tb_lineno}")
    finish(test)


# ── dati sintetici ──────────────────────────────────────────────────────────


def nifti():
    """NIfTI-1 4x4x4 uint8, spacing 1 mm, tutto zero."""
    head = bytearray(352)
    struct.pack_into("<i", head, 0, 348)
    struct.pack_into("<8h", head, 40, 3, 4, 4, 4, 1, 1, 1, 1)
    struct.pack_into("<2h", head, 70, 2, 8)
    struct.pack_into("<8f", head, 76, 1, 1, 1, 1, 1, 1, 1, 1)
    struct.pack_into("<f", head, 108, 352)
    head[344:348] = b"n+1\0"
    return gzip.compress(bytes(head) + bytes(64), mtime=0)


def upload(gc, folder_id, name, data):
    return gc.uploadStreamToFolder(folder_id, io.BytesIO(data), name, len(data))


class Dataset:
    """Collection privata: dataset BIDS con due soggetti, owner ADMIN e reader READ."""

    def __init__(self, who):
        self.who, gc = who, who["admin"]
        self.col = gc.createCollection(f"SecTest-{uuid.uuid4().hex[:6]}", "synthetic security test data",
                                       public=False)["_id"]
        root = gc.createFolder(self.col, "ds", parentType="collection", public=False)["_id"]
        self.root = root
        desc = json.dumps({"Name": "sectest", "BIDSVersion": "1.9.0"}).encode()
        upload(gc, root, "dataset_description.json", desc)
        gc.createFolder(root, "derivatives")
        self.ses, self.item, self.file = [], [], []
        for sub in ("sub-sec01", "sub-sec02"):
            ses = gc.createFolder(gc.createFolder(root, sub)["_id"], "ses-a1")["_id"]
            anat = gc.createFolder(ses, "anat")["_id"]
            f = upload(gc, anat, f"{sub}_ses-a1_T1w.nii.gz", nifti())
            self.ses.append(ses)
            self.item.append(f["itemId"])
            self.file.append(f["_id"])
        self.anat = gc.get(f"item/{self.item[0]}")["folderId"]
        self.access(owner=2, reader=0)

    def access(self, **levels):
        """ACL di tutta la collection: admin ADMIN piu' i soli ruoli indicati."""
        ids = self.who["ids"]
        acl = {"users": [{"id": ids["admin"], "level": 2}] + [{"id": ids[r], "level": v} for r, v in levels.items()],
               "groups": []}
        self.who["admin"].put(f"collection/{self.col}/access",
                              parameters={"access": json.dumps(acl), "recurse": "true", "public": "false"})

    def remove(self):
        self.who["admin"].delete(f"collection/{self.col}")


# ── tool e worker finti ─────────────────────────────────────────────────────


def manifests(admin):
    return admin.get("system/setting", parameters={"key": "diadema.tool_manifests"}) or {}


class Probe:
    """Worker pull `s-probe` e manifest `secprobe`, tolti alla fine. Non modificare i Worker durante il test."""

    def __init__(self, who):
        self.admin, self.secret = who["admin"], env("PROBE_SECRET")
        if len(self.secret) < 32:
            raise SystemExit("PROBE_SECRET in the Secret must have at least 32 characters")
        settings = self.admin.get("bids_hive/settings")
        allowed = settings.get("diadema.launch_users") or []
        if allowed and who["ids"]["owner"] not in allowed:
            raise SystemExit("launch is restricted (diadema.launch_users): add the owner user, then run again")
        self.cancel_left()
        self._workers([w for w in settings["diadema.workers"] if w["name"] != PROBE]
                      + [{"name": PROBE, "mode": "pull", "tools": [TOOL], "secret": self.secret}])
        try:
            self._approve()
        except BaseException:  # diadema.workers e' gia' cambiato: si rimette com'era
            self.remove()
            raise

    def _approve(self):
        code, _ = self.claim()  # registra il manifest offerto (ultimo contatto)
        assert code == 200, "probe claim refused"
        digest = self.admin.post("bids_hive/workers/test", parameters={"name": PROBE})["manifests"][TOOL]["digest"]
        self.admin.post("bids_hive/workers/manifest/approve",
                        parameters={"name": PROBE, "tool": TOOL, "digest": digest})

    def _workers(self, workers):
        self.admin.put("bids_hive/settings", json={"diadema.workers": workers})

    def claim(self, secret=None, tools=(TOOL,)):
        headers = {SECRET_HEADER: self.secret if secret is None else secret}
        r = requests.post(f"{API}/bids_hive/workers/claim", headers=headers, timeout=60,
                          json={"version": "sectest", "tools": list(tools), "manifests": {TOOL: MANIFEST}})
        return r.status_code, r.json() if r.ok else None

    def take(self, job_id):
        """Client col job token del job `job_id`, appena preso."""
        code, payload = self.claim()
        assert code == 200 and payload["job"] and payload["job"]["_id"] == job_id, "claim did not give this job"
        return client(payload["jobToken"])

    def cancel_left(self):
        left = self.admin.get("job/all", parameters={"types": json.dumps([f"bids_hive.{TOOL}"]),
                                                     "statuses": "[0, 1, 2]", "limit": 0})
        for job in left:
            call(self.admin, "put", f"job/{job['_id']}/cancel")

    def remove(self):
        try:
            self.cancel_left()
            left = manifests(self.admin)
            if left.pop(TOOL, None):
                self.admin.put("system/setting",
                               parameters={"key": "diadema.tool_manifests", "value": json.dumps(left)})
        finally:
            self._workers([w for w in self.admin.get("bids_hive/settings")["diadema.workers"] if w["name"] != PROBE])


def launch(gc, ses, **params):
    """id del job `secprobe` lanciato sulla sessione."""
    return gc.post(f"bids_hive/session/{ses}/run/{TOOL}", parameters=params)["job_id"]


def qc_set(who, ds):
    """Insieme QC creato dall'owner, con il reader come valutatore."""
    qc = who["owner"].post("bids_hive/qc", parameters={
        "source": "regola", "rule": '{"base": {"suffix": "T1w"}}', "rootId": ds.root, "name": "sectest"})["id"]
    who["owner"].put(f"bids_hive/qc/{qc}/raters", parameters={"userIds": json.dumps([who["ids"]["reader"]])})
    return qc


def selftest():
    def code():
        try:
            finish("T")
        except SystemExit as e:
            return e.code

    assert code() == 1  # nessun caso
    record("T", "a", True)
    assert code() == 0
    skip("T", "b", "why")
    assert code() == 1
    print("selftest ok")


if __name__ == "__main__":
    selftest()
