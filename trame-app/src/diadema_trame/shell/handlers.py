"""Logica della shell senza trame: ogni metodo ritorna {"ok": dati} oppure {"err": Classe[, "relogin": True]}.

Nessuno stato per-utente qui: tutto sta nel SessionRegistry. Nei log niente nomi, solo ID.
"""
from __future__ import annotations

from dataclasses import asdict

from ..data.errors import GirderError, LivelloProprioRidotto, NonTrovato, SessioneScaduta
from ..data.sessions import SessionRegistry

_KIND = {"root": "collection", "collection": "folder"}


class ShellHandlers:
    def __init__(self, registry: SessionRegistry):
        self._reg = registry

    def _run(self, sid, fn):
        try:
            repo = self._reg.get(sid)
            repo.me()  # token anonimo = scaduto
            return {"ok": fn(repo)}
        except SessioneScaduta:
            self._reg.close(sid)
            return {"err": "SessioneScaduta", "relogin": True}
        except GirderError as e:
            return {"err": type(e).__name__}

    def login(self, user, password):
        try:
            sid = self._reg.login(user, password)
        except GirderError as e:
            return {"err": type(e).__name__}
        r = self._run(sid, lambda repo: repo.me())
        if "err" in r:
            return r
        u = r["ok"]
        who = {"login": u["login"]}
        nome = f"{u.get('firstName', '')} {u.get('lastName', '')}".strip()
        if nome:
            who["name"] = nome
        return {"ok": {"sid": sid, "user": who}}

    def ls(self, sid, ptype, pid, page, size):
        off = (max(page, 1) - 1) * size

        def f(repo):
            if ptype == "root":
                p = repo.collections(size, off)
                return _righe(p.items, "collection", p.totale, off)
            if ptype == "collection":
                p = repo.folders(pid, "collection", size, off)
                return _righe(p.items, "folder", p.totale, off)
            if ptype != "folder":
                raise NonTrovato(ptype)
            # cartelle prima, poi item, paginati come un'unica lista
            # shortcut: assume Girder-Total-Count sulle cartelle, da rivedere se Girder lo omette.
            nf = repo.folders(pid, "folder", 1, 0).totale or 0
            rows = []
            if off < nf:
                rows = [_riga(x, "folder") for x in repo.folders(pid, "folder", size, off).items]
            ip = repo.items(pid, max(size - len(rows), 1), max(off - nf, 0))
            if len(rows) < size:
                rows += [_riga(x, "item") for x in ip.items]
            return {"rows": rows, "total": nf + (ip.totale if ip.totale is not None else max(off - nf, 0) + len(ip.items))}

        return self._run(sid, f)

    def detail(self, sid, item_id):
        def f(repo):
            d = repo.item_detail(item_id)
            return {**d, "bids": asdict(d["bids"])}
        return self._run(sid, f)

    def search(self, sid, parent_id, parent_type, subject, session, modality):
        def f(repo):
            hits = repo.search_bids(parent_id, parent_type, subject=subject or None, session=session or None,
                                    modality=modality or None)
            return {"hits": [{**h, "bids": asdict(h["bids"])} for h in hits]}
        return self._run(sid, f)

    def download(self, sid, item_id):
        return self._run(sid, lambda repo: str(repo.download_item_file(item_id)))

    def groups(self, sid):
        def f(repo):
            gs = repo.groups().items
            return {"groups": [{**g, "members": [m["login"] for m in repo.group_members(g["id"]).items]} for g in gs]}
        return self._run(sid, f)

    def access(self, sid, kind, rid):
        """Permessi di collection/cartella; solo id, login/nome e livello (mai email)."""
        def f(repo):
            a = repo.get_access(kind, rid)
            return {"users": [{"id": u["id"], "login": u.get("login"), "level": u["level"]} for u in a.get("users", [])],
                    "groups": [{"id": x["id"], "name": x.get("name"), "level": x["level"]} for x in a.get("groups", [])]}
        return self._run(sid, f)

    def set_access(self, sid, kind, rid, user_id, level):
        """Cambia il livello (0 lettura, 1 scrittura, 2 admin) di un utente; il resto dell'ACL resta com'e'. Decide Girder."""
        if type(level) is not int or level not in (0, 1, 2):
            return {"err": "ValoreNonValido"}

        def f(repo):
            # shortcut: lettura-modifica-scrittura senza lock; due admin in contemporanea possono
            # sovrascriversi a vicenda, da rivedere se serve (Girder non offre un PATCH per singola voce).
            a = repo.get_access(kind, rid)
            if user_id not in {u["id"] for u in a.get("users", [])}:
                raise NonTrovato("utente")
            if level < 2 and user_id == repo.me()["_id"]:
                raise LivelloProprioRidotto("auto-declassamento")
            users = [{"id": u["id"], "level": level if u["id"] == user_id else u["level"], "flags": u.get("flags", [])}
                     for u in a.get("users", [])]
            groups = [{"id": x["id"], "level": x["level"], "flags": x.get("flags", [])} for x in a.get("groups", [])]
            repo.set_access(kind, rid, {"users": users, "groups": groups})
            return True
        return self._run(sid, f)

    def logout(self, sid):
        self._reg.logout(sid)
        return {"ok": True}

    def close(self, sid):
        self._reg.close(sid)
        return {"ok": True}


def _riga(x, kind):
    r = {"id": x["_id"], "name": x["name"], "kind": kind}
    if kind == "item" and "size" in x:
        r["size"] = x["size"]
    return r


def _righe(rows, kind, totale, off):
    out = [_riga(x, kind) for x in rows]
    return {"rows": out, "total": totale if totale is not None else off + len(out)}
