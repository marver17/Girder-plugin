"""Fixture comuni ai test della shell (T1): un Girder finto a livello HTTP.

Scelta: libreria `responses` che intercetta `requests`, quindi gira il vero `girder_client`
(intestazioni, Girder-Token, HttpError, paginazione) contro un Girder finto in memoria con
utenti, token, ACL e il comportamento noto di Girder: token revocato = 200 "null" su user/me,
cartella senza permesso = 403, ID inesistente = 400. Dati solo sintetici.
"""
from __future__ import annotations

import base64
import gc
import json
import re
import types
from urllib.parse import parse_qs, urlparse

import pytest
import requests
import responses

API = "http://girder.test/api/v1"

# Valori marcatori: se compaiono in log, stato condiviso o altro, e' una fuga.
ALICE_ITEM = "sub-ALICE7_ses-01_T1w.nii.gz"
BOB_ITEM = "sub-BOB9_ses-01_T1w.nii.gz"
PAZIENTE = "ZZTEST^PAZIENTE"  # PatientName sintetico

READ, WRITE, ADMIN = 0, 1, 2


class FakeGirder:
    """Girder in memoria. Ogni risorsa: dict con _id, name, access {user_id: livello}, public."""

    def __init__(self):
        self.users: dict[str, dict] = {}      # id -> {login, password, email, ...}
        self.tokens: dict[str, str] = {}      # token -> user id (assente = anonimo)
        self.groups: dict[str, dict] = {}
        self.collections: dict[str, dict] = {}
        self.folders: dict[str, dict] = {}    # con parentId/parentType
        self.items: dict[str, dict] = {}      # con folderId, files
        self.blobs: dict[str, bytes] = {}     # file id -> contenuto
        self.log: list[tuple[str, str]] = []  # (metodo, path) delle richieste ricevute
        self.forced: list[tuple[re.Pattern, int]] = []  # (regex path, status) per forzare errori
        self.down = False
        self.total_count = True
        self._n = 0

    # --- costruzione -------------------------------------------------------
    def _id(self) -> str:
        self._n += 1
        return f"{self._n:024x}"

    def add_user(self, login, password="pw-sintetica", admin=False) -> str:
        uid = self._id()
        self.users[uid] = dict(_id=uid, login=login, password=password, firstName=login.title(), lastName="Test",
                               email=f"{login}@example.invalid", admin=admin)
        return uid

    def token_for(self, uid) -> str:
        tok = f"tok{self._id()}"
        self.tokens[tok] = uid
        return tok

    def add_group(self, name, members=()) -> str:
        gid = self._id()
        self.groups[gid] = dict(_id=gid, name=name, members=list(members))
        return gid

    def _res(self, d, owner_access, public, **kw):
        rid = self._id()
        d[rid] = dict(_id=rid, access=dict(owner_access), public=public, **kw)
        return rid

    def add_collection(self, name, access, public=False):
        return self._res(self.collections, access, public, name=name)

    def add_folder(self, name, parent_id, parent_type, access, public=False):
        return self._res(self.folders, access, public, name=name, parentId=parent_id, parentType=parent_type)

    def add_item(self, folder_id, name, content=b"NIFTI", meta=None, size=None):
        rid = self._id()
        fid = self._id()
        self.blobs[fid] = content
        self.items[rid] = dict(_id=rid, name=name, folderId=folder_id, meta=meta or {}, updated="2026-01-01T00:00:00+00:00",
                               size=len(content) if size is None else size,
                               files=[dict(_id=fid, name=name, size=len(content), created="2026-01-01T00:00:00+00:00")])
        return rid

    # --- helpers di test ---------------------------------------------------
    def revoke(self, token):
        """Come logout/scadenza su Girder: il token diventa anonimo, non 401."""
        self.tokens.pop(token, None)

    def force(self, path_regex, status):
        self.forced.append((re.compile(path_regex), status))

    def count(self, path_regex):
        r = re.compile(path_regex)
        return sum(1 for _, p in self.log if r.search(p))

    # --- logica di accesso -------------------------------------------------
    def _user(self, req):
        return self.tokens.get(req.headers.get("Girder-Token", ""))

    def _level(self, res, uid):
        if uid is not None and self.users[uid]["admin"]:
            return ADMIN
        lv = res["access"].get(uid) if uid else None
        if lv is None and res["public"]:
            return READ
        return lv

    def _folder_of(self, item):
        return self.folders[item["folderId"]]

    # --- gestore HTTP ------------------------------------------------------
    def handle(self, req):
        u = urlparse(req.url)
        path = u.path[len("/api/v1/"):]
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        self.log.append((req.method, path))
        if self.down:
            raise requests.ConnectionError("rete giu")
        for rx, st in self.forced:
            if rx.search(path):
                return st, {}, json.dumps({"message": "forzato", "type": "x"})
        uid = self._user(req)
        try:
            return self._route(req, path, q, uid)
        except KeyError:
            return 400, {}, json.dumps({"message": "Invalid ObjectId", "type": "validation"})

    def _deny(self):
        return 403, {}, json.dumps({"message": "Read access denied", "type": "access"})

    def _ok(self, obj, total=None):
        h = {"Girder-Total-Count": str(total)} if (total is not None and self.total_count) else {}
        return 200, h, json.dumps(obj)

    def _page(self, rows, q):
        off, lim = int(q.get("offset", 0)), int(q.get("limit", 50))
        return self._ok(rows[off:off + lim], len(rows))

    def _route(self, req, path, q, uid):
        m = req.method
        if path == "user/authentication":
            raw = base64.b64decode(req.headers["Authorization"].split()[1]).decode()
            login, _, pw = raw.partition(":")
            for u in self.users.values():
                if u["login"] == login and u["password"] == pw:
                    tok = self.token_for(u["_id"])
                    return self._ok({"user": {"_id": u["_id"], "login": login},
                                     "authToken": {"token": tok, "expires": "2027-01-01T00:00:00+00:00"}})
            return 401, {}, json.dumps({"message": "Login failed.", "type": "rest"})
        if path == "token/current":
            return self._ok({"_id": req.headers.get("Girder-Token"), "expires": "2027-01-01T00:00:00+00:00"})
        if path == "token/session" and m == "DELETE":
            self.revoke(req.headers.get("Girder-Token", ""))
            return self._ok({"message": "Session deleted."})
        if path == "user/me":
            u = self.users.get(uid) if uid else None
            return self._ok(None if u is None else {k: v for k, v in u.items() if k != "password"})
        if path == "user":
            return self._page([{k: v for k, v in u.items() if k != "password"} for u in self.users.values()], q)
        if path == "group":
            return self._page([{"_id": g["_id"], "name": g["name"]} for g in self.groups.values()], q)
        mm = re.fullmatch(r"group/(\w+)/member", path)
        if mm:
            g = self.groups[mm[1]]
            return self._page([{"_id": i, "login": self.users[i]["login"]} for i in g["members"]], q)
        if path == "collection":
            rows = [c for c in self.collections.values() if self._level(c, uid) is not None]
            return self._page(sorted(rows, key=lambda c: c["name"].lower()), q)
        if path == "folder":
            parent = (self.collections if q["parentType"] == "collection" else self.folders)[q["parentId"]]
            if self._level(parent, uid) is None:
                return self._deny()
            rows = [f for f in self.folders.values() if f["parentId"] == q["parentId"] and self._level(f, uid) is not None]
            return self._page(sorted(rows, key=lambda c: c["name"].lower()), q)
        if path == "item":
            f = self.folders[q["folderId"]]
            if self._level(f, uid) is None:
                return self._deny()
            rows = [i for i in self.items.values() if i["folderId"] == q["folderId"]]
            return self._page(sorted((self._pub(i) for i in rows), key=lambda c: c["name"].lower()), q)
        mm = re.fullmatch(r"item/(\w+)(/files)?", path)
        if mm:
            it = self.items[mm[1]]
            if self._level(self._folder_of(it), uid) is None:
                return self._deny()
            return self._ok(it["files"] if mm[2] else self._pub(it))
        mm = re.fullmatch(r"file/(\w+)(/download)?", path)
        if mm:
            owner = next(i for i in self.items.values() if any(f["_id"] == mm[1] for f in i["files"]))
            if self._level(self._folder_of(owner), uid) is None:
                return self._deny()
            if not mm[2]:  # girder_client.downloadFile legge prima il documento del file
                return self._ok(next(f for f in owner["files"] if f["_id"] == mm[1]))
            return 200, {"Content-Type": "application/octet-stream"}, self.blobs[mm[1]]
        mm = re.fullmatch(r"(folder|collection)/(\w+)/access", path)
        if mm:
            res = (self.folders if mm[1] == "folder" else self.collections)[mm[2]]
            lv = self._level(res, uid)
            if m == "GET":
                if lv is None or lv < ADMIN:
                    return self._deny()
                return self._ok({"users": [{"id": i, "login": self.users[i]["login"], "level": l,
                                            "email": self.users[i]["email"]} for i, l in res["access"].items()],
                                 "groups": []})
            if lv is None or lv < ADMIN:
                return self._deny()
            body = parse_qs(req.body if isinstance(req.body, str) else (req.body or b"").decode())
            if "access" in body:
                acc = json.loads(body["access"][0])
                res["access"] = {x["id"]: x["level"] for x in acc.get("users", [])}
            if "public" in body:
                res["public"] = body["public"][0] == "true"
            return self._ok({k: v for k, v in res.items() if k != "access"})
        return 404, {}, json.dumps({"message": "Invalid url", "type": "rest"})

    def _pub(self, it):
        return {k: v for k, v in it.items() if k != "files"}


@pytest.fixture
def girder():
    """Girder finto attivo su API (tutte le chiamate requests verso girder.test finiscono qui)."""
    fake = FakeGirder()
    with responses.RequestsMock(assert_all_requests_are_fired=False) as rsps:
        for meth in ("GET", "PUT", "POST", "DELETE"):
            rsps.add_callback(meth, re.compile(r"http://girder\.test/api/v1/.*"), callback=fake.handle)
        yield fake


@pytest.fixture
def due_utenti(girder):
    """alice: READ sulla propria cartella con un item; bob: READ sulla propria. Nessuno vede l'altra."""
    a, b = girder.add_user("alice"), girder.add_user("bob")
    ca = girder.add_collection("coll-alice", {a: ADMIN})
    cb = girder.add_collection("coll-bob", {b: ADMIN})
    fa = girder.add_folder("sub-ALICE7", ca, "collection", {a: ADMIN})
    fb = girder.add_folder("sub-BOB9", cb, "collection", {b: ADMIN})
    ia = girder.add_item(fa, ALICE_ITEM, b"AAAA", meta={"bids": {"modality": "T1w"}, "PatientName": PAZIENTE})
    ib = girder.add_item(fb, BOB_ITEM, b"BBBB")
    return types.SimpleNamespace(alice=a, bob=b, ca=ca, cb=cb, fa=fa, fb=fb, ia=ia, ib=ib)


def raggiungibili_con(radice, needle: str, max_oggetti=200_000) -> bool:
    """True se `needle` (str) e' presente in un oggetto raggiungibile da `radice` (attributi, dict, liste, stringhe).
    Salta tipi, moduli e funzioni, che non portano dati di sessione."""
    visti, pila, n = set(), [radice], 0
    while pila and n < max_oggetti:
        o = pila.pop()
        if id(o) in visti or isinstance(o, (type, types.ModuleType, types.FunctionType, types.BuiltinFunctionType)):
            continue
        visti.add(id(o))
        n += 1
        if isinstance(o, str):
            if needle in o:
                return True
        elif isinstance(o, (bytes, bytearray)):
            if needle.encode() in bytes(o):
                return True
        else:
            pila.extend(gc.get_referents(o))
    return False


def snapshot_stato(state) -> dict:
    """Stato condiviso del server trame, incluso quello non ancora inviato (il server di test non e' avviato)."""
    return {**getattr(state, "_pushed_state", {}), **getattr(state, "_pending_update", {}), **state.to_dict()}
