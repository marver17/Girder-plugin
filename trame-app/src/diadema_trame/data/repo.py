"""Layer dati: unico punto che parla con Girder (girder_client). Un GirderRepo per sessione utente.

Girder decide i permessi: qui si traducono solo gli errori. Nei log solo ID, mai nomi.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import girder_client

from .cache import FileCache
from .errors import GirderError, NonTrovato, PermessoNegato, ReteNonRaggiungibile, RicercaTroppoAmpia, SessioneScaduta
from .models import BidsInfo, Pagina, filtra_metadati, riconosci_bids


def _tr(e: girder_client.HttpError) -> GirderError:
    if e.status == 401:
        return SessioneScaduta("401")
    if e.status == 403:
        return PermessoNegato("403")
    if e.status in (400, 404):
        return NonTrovato(str(e.status))
    return GirderError(str(e.status))


def _senza_prefisso(v: str | None, prefisso: str) -> str | None:
    return v[len(prefisso):] if v and v.startswith(prefisso) else v


class GirderRepo:
    def __init__(self, api_url: str, token: str, cache: FileCache):
        # shortcut: nessun timeout sulle richieste (girder_client non lo espone), una chiamata puo' restare appesa;
        #   da impostare con un HTTPAdapter sulla sessione quando serve.
        self._gc = girder_client.GirderClient(apiUrl=api_url)  # sessione requests propria
        self._gc.setToken(token)
        self._cache = cache

    # --- sessione -------------------------------------------------------
    def me(self) -> dict:
        u = self._call(self._gc.get, "user/me")
        if u is None:  # token revocato: Girder risponde 200 null (anonimo)
            raise SessioneScaduta("anonimo")
        return u

    def logout(self) -> None:
        try:
            self._gc.delete("token/session")
        except (girder_client.HttpError, OSError):
            pass  # gia' revocato o rete assente: la cache va cancellata comunque
        self.close()

    def close(self) -> None:
        self._cache.clear()
        self._gc.token = ""

    # --- navigazione ----------------------------------------------------
    def collections(self, limit=50, offset=0) -> Pagina:
        return self._page("collection", {}, limit, offset)

    def folders(self, parent_id: str, parent_type: str = "folder", limit=50, offset=0) -> Pagina:
        return self._page("folder", {"parentId": parent_id, "parentType": parent_type}, limit, offset)

    def items(self, folder_id: str, limit=50, offset=0) -> Pagina:
        p = self._page("item", {"folderId": folder_id}, limit, offset)
        rows = [{**r, "meta": filtra_metadati(r.get("meta"))} for r in p.items]
        return Pagina(rows, p.offset, p.limit, p.ha_altri, p.totale)

    def item_detail(self, item_id: str) -> dict:
        it = self._call(self._gc.get, f"item/{item_id}")
        files = self._call(self._gc.get, f"item/{item_id}/files")
        return dict(id=it["_id"], name=it["name"], size=it.get("size", 0), updated=it.get("updated"),
                    bids=riconosci_bids(it["name"]), meta=filtra_metadati(it.get("meta")),
                    files=[dict(id=f["_id"], name=f["name"], size=f.get("size", 0)) for f in files])

    # --- ricerca --------------------------------------------------------
    def search_bids(self, parent_id: str, parent_type: str, *, subject=None, session=None, modality=None,
                    max_nodi: int = 5000) -> list[dict]:
        # shortcut: discesa sequenziale con tetto sui nodi (cartelle e item), da sostituire con un indice
        #   (resource/search sui metadati o plugin) quando 5000 nodi non bastano.
        nodi = 0
        subject, session = _senza_prefisso(subject, "sub-"), _senza_prefisso(session, "ses-")
        hits: list[dict] = []

        def scendi(pid, ptype, ereditato: BidsInfo):
            nonlocal nodi
            nodi += 1
            if nodi > max_nodi:
                raise RicercaTroppoAmpia("ricerca troppo ampia")
            if ptype == "folder":
                for it in self._tutte(self.items, pid):
                    nodi += 1
                    if nodi > max_nodi:
                        raise RicercaTroppoAmpia("ricerca troppo ampia")
                    own = riconosci_bids(it["name"])
                    if own == BidsInfo():
                        continue  # non e' un nome BIDS
                    b = BidsInfo(own.subject or ereditato.subject, own.session or ereditato.session,
                                 own.modality or ereditato.modality)
                    if all(w is None or w == g for w, g in ((subject, b.subject), (session, b.session), (modality, b.modality))):
                        hits.append(dict(item_id=it["_id"], name=it["name"], bids=b))
            for f in self._tutte(self.folders, pid, ptype):
                n = riconosci_bids(f["name"])
                scendi(f["_id"], "folder", BidsInfo(n.subject or ereditato.subject, n.session or ereditato.session,
                                                    n.modality or ereditato.modality))

        scendi(parent_id, parent_type, BidsInfo())
        return hits

    def _tutte(self, fn, *a):
        off, out = 0, []
        while True:
            p = fn(*a, limit=100, offset=off)
            out += p.items
            if not p.ha_altri:
                return out
            off += p.limit

    # --- download con cache ----------------------------------------------
    def download_item_file(self, item_id: str) -> Path:
        files = self._call(self._gc.get, f"item/{item_id}/files")  # controlla anche il permesso, a cache piena
        if not files:
            raise NonTrovato("item senza file")
        f = files[0]
        suffix = ".nii.gz" if f["name"].endswith(".nii.gz") else Path(f["name"]).suffix
        if not re.fullmatch(r"(\.[A-Za-z0-9]{1,8}){1,2}", suffix):
            suffix = ""  # mai frammenti del nome originale nel percorso
        return self._cache.put(f["_id"], suffix, lambda p: self._call(self._gc.downloadFile, f["_id"], str(p)))

    # --- account: utenti, gruppi, ACL -----------------------------------
    def users(self, limit=50, offset=0) -> Pagina:
        p = self._page("user", {}, limit, offset, "login")
        return _mappa(p, lambda u: dict(id=u["_id"], login=u["login"], firstName=u.get("firstName"), lastName=u.get("lastName")))

    def groups(self, limit=50, offset=0) -> Pagina:
        return _mappa(self._page("group", {}, limit, offset, "name"), lambda g: dict(id=g["_id"], name=g["name"]))

    def group_members(self, group_id: str, limit=50, offset=0) -> Pagina:
        p = self._page(f"group/{group_id}/member", {}, limit, offset, "login")
        return _mappa(p, lambda u: dict(id=u["_id"], login=u["login"]))

    def get_access(self, kind: str, rid: str) -> dict:
        return self._call(self._gc.get, f"{_kind(kind)}/{rid}/access")

    def set_access(self, kind: str, rid: str, access: dict, public: bool | None = None) -> dict:
        data = {"access": json.dumps(access)}
        if public is not None:
            data["public"] = "true" if public else "false"
        return self._call(self._gc.put, f"{_kind(kind)}/{rid}/access", data=data)

    # --- interni --------------------------------------------------------
    def _page(self, resource: str, params: dict, limit: int, offset: int, sort="lowerName") -> Pagina:
        r = self._call(self._gc.sendRestRequest, "GET", resource,
                       {**params, "limit": limit, "offset": offset, "sort": sort}, jsonResp=False)  # sort esplicito: paginazione stabile
        rows, tot = r.json(), r.headers.get("Girder-Total-Count")
        return Pagina(rows, offset, limit, (offset + len(rows) < int(tot)) if tot else len(rows) == limit,
                      int(tot) if tot else None)

    def _call(self, fn, *a, **kw):
        try:
            return fn(*a, **kw)
        except girder_client.HttpError as e:
            raise _tr(e) from e
        except OSError as e:  # requests.ConnectionError deriva da OSError
            raise ReteNonRaggiungibile(type(e).__name__) from e


def _kind(kind: str) -> str:
    if kind not in ("folder", "collection"):
        raise NonTrovato(kind)  # il kind arriva dal client
    return kind


def _mappa(p: Pagina, f) -> Pagina:
    return Pagina([f(x) for x in p.items], p.offset, p.limit, p.ha_altri, p.totale)
