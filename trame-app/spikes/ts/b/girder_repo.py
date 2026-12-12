"""Prototipo del layer dati della shell (opzione B): girder_client, una istanza per sessione utente.

Spike TS: non importa nulla di trame. Il token vive solo in questo oggetto (processo server), mai nello stato condiviso.
"""
from __future__ import annotations

import json
import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

import girder_client


class GirderError(Exception): ...
class SessioneScaduta(GirderError): ...      # 401: la UI torna al login
class PermessoNegato(GirderError): ...       # 403
class NonTrovato(GirderError): ...           # 404 (Girder risponde 400/404 anche per ID senza permesso, vedi test)
class ReteNonRaggiungibile(GirderError): ...
class FileNonValido(GirderError): ...


@dataclass(frozen=True)
class Pagina:
    items: list
    offset: int
    limit: int
    ha_altri: bool
    totale: int | None = None  # header Girder-Total-Count, assente su alcune route


def login(api_url: str, user: str, password: str) -> tuple[str, str]:
    """Login con utente/password su un client usa e getta. Ritorna (token, scadenza). Password mai conservata."""
    gc = girder_client.GirderClient(apiUrl=api_url)
    try:
        gc.authenticate(user, password)
        tok = gc.get("token/current")
    except girder_client.AuthenticationError as e:
        raise PermessoNegato("credenziali") from e
    except girder_client.HttpError as e:
        raise _tr(e) from e
    return gc.token, tok.get("expires", "")


def _tr(e: girder_client.HttpError) -> GirderError:
    if e.status == 401:
        return SessioneScaduta("401")
    if e.status == 403:
        return PermessoNegato("403")
    if e.status in (400, 404):
        return NonTrovato(str(e.status))
    return GirderError(str(e.status))


class GirderRepo:
    def __init__(self, api_url: str, token: str, cache_root: Path | None = None, max_cache_bytes: int = 2 << 30):
        self._gc = girder_client.GirderClient(apiUrl=api_url)  # requests.Session propria: niente cookie condivisi
        self._gc.setToken(token)
        self._cache = Path(tempfile.mkdtemp(prefix="ts-sess-", dir=cache_root))  # una cartella per sessione
        self._max = max_cache_bytes

    # --- sessione -------------------------------------------------------
    def me(self) -> dict | None:
        """Utente del token; None se anonimo. 401 (token scaduto/revocato) -> SessioneScaduta."""
        u = self._call(self._gc.get, "user/me")
        if u is None:  # Girder risponde 200 null per token mancante: per noi equivale a sessione scaduta
            raise SessioneScaduta("token assente")
        return u

    def logout(self) -> None:
        try:
            self._gc.delete("token/session")
        except girder_client.HttpError:
            pass  # già revocato
        self.close()

    def close(self) -> None:
        shutil.rmtree(self._cache, ignore_errors=True)  # cache clinica cancellata alla chiusura
        self._gc.token = ""

    # --- navigazione ----------------------------------------------------
    def collections(self, limit=50, offset=0) -> Pagina:
        return self._page("collection", {}, limit, offset)

    def folders(self, parent_id: str, parent_type: str = "folder", limit=50, offset=0) -> Pagina:
        return self._page("folder", {"parentId": parent_id, "parentType": parent_type}, limit, offset)

    def items(self, folder_id: str, limit=50, offset=0) -> Pagina:
        return self._page("item", {"folderId": folder_id}, limit, offset)

    def item_files(self, item_id: str) -> list[dict]:
        return self._call(self._gc.get, f"item/{item_id}/files")

    def item(self, item_id: str) -> dict:
        return self._call(self._gc.getItem, item_id)

    # --- ricerca --------------------------------------------------------
    def search(self, q: str, types=("item", "folder"), mode="text", limit=50, offset=0) -> dict:
        return self._call(self._gc.get, "resource/search",
                          parameters=dict(q=q, mode=mode, types=json.dumps(list(types)), limit=limit, offset=offset))

    # --- metadati -------------------------------------------------------
    def set_metadata(self, item_id: str, meta: dict) -> dict:
        return self._call(self._gc.addMetadataToItem, item_id, meta)

    # --- download con cache per sessione --------------------------------
    def download_item_file(self, item_id: str) -> Path:
        it = self.item(item_id)
        files = self.item_files(item_id)
        if not files:
            raise NonTrovato("item senza file")
        f = files[0]
        dest = self._cache / item_id / (it["updated"].replace(":", "-") + "_" + f["_id"])  # nome per ID, mai nome paziente
        ext = ".nii.gz" if f["name"].endswith(".nii.gz") else Path(f["name"]).suffix  # solo l'estensione, serve a nibabel/ITK
        out = dest / f"data{ext}"
        if dest.exists():
            return out
        dest.mkdir(parents=True)
        self._call(self._gc.downloadFile, f["_id"], str(out))  # streaming su disco
        self._evict()
        return out

    def _evict(self) -> None:
        files = sorted((p for p in self._cache.rglob("data*")), key=lambda p: p.stat().st_mtime)
        while files and sum(p.stat().st_size for p in files) > self._max:
            shutil.rmtree(files.pop(0).parent, ignore_errors=True)

    # --- upload ---------------------------------------------------------
    def upload_nifti(self, folder_id: str, path: Path, name: str, meta: dict | None = None) -> str:
        import nibabel as nib
        try:
            nib.load(str(path))
        except Exception as e:  # noqa: BLE001
            raise FileNonValido(type(e).__name__) from None
        it = self._call(self._gc.createItem, folder_id, name, reuseExisting=False)  # mai sovrascrivere
        self._call(self._gc.uploadFileToItem, it["_id"], str(path))
        if meta:
            self._call(self._gc.addMetadataToItem, it["_id"], meta)
        return it["_id"]

    # --- interni --------------------------------------------------------
    def _page(self, resource: str, params: dict, limit: int, offset: int) -> Pagina:
        r = self._call(self._gc.sendRestRequest, "GET", resource, {**params, "limit": limit, "offset": offset, "sort": "lowerName"}, jsonResp=False)  # sort esplicito: paginazione stabile
        rows, tot = r.json(), r.headers.get("Girder-Total-Count")
        return Pagina(rows, offset, limit, (offset + len(rows) < int(tot)) if tot else len(rows) == limit, int(tot) if tot else None)

    def _call(self, fn, *a, **kw):
        try:
            return fn(*a, **kw)
        except girder_client.HttpError as e:
            raise _tr(e) from e
        except OSError as e:  # requests.ConnectionError deriva da OSError
            raise ReteNonRaggiungibile(type(e).__name__) from e
