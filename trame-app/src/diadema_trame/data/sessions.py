"""Registro delle sessioni: sid casuale -> GirderRepo. Unico posto in cui vive il token Girder."""
from __future__ import annotations

import secrets
import shutil
import threading
import time
from pathlib import Path

import girder_client

from .cache import FileCache
from .errors import PermessoNegato, ReteNonRaggiungibile, SessioneScaduta
from .repo import GirderRepo, _tr


class SessionRegistry:
    def __init__(self, api_url: str, cache_root: Path, max_cache_bytes: int = 2 << 30, clock=time.monotonic):
        self._api, self._root, self._max, self._clock = api_url, Path(cache_root), max_cache_bytes, clock
        self._repos: dict[str, GirderRepo] = {}
        self._seen: dict[str, float] = {}
        # si cancellano solo le cartelle di sessione (sess-*), mai cache_root: puo' essere una cartella dell'utente.
        # shortcut: un solo processo per cache_root; le sess-* trovate all'avvio sono orfane di un processo precedente.
        self._root.mkdir(mode=0o700, parents=True, exist_ok=True)
        for d in self._root.glob("sess-*"):
            shutil.rmtree(d, ignore_errors=True)
        self._lock = threading.Lock()

    def login(self, user: str, password: str) -> str:
        gc = girder_client.GirderClient(apiUrl=self._api)  # usa e getta: la password non resta da nessuna parte
        try:
            gc.authenticate(user, password)
        except girder_client.AuthenticationError as e:
            raise PermessoNegato("credenziali") from None
        except girder_client.HttpError as e:
            raise _tr(e) from None
        except OSError as e:
            raise ReteNonRaggiungibile(type(e).__name__) from None
        sid = secrets.token_urlsafe(32)
        cache = FileCache(self._root / f"sess-{secrets.token_hex(16)}", self._max)
        with self._lock:
            self._repos[sid] = GirderRepo(self._api, gc.token, cache)
            self._seen[sid] = self._clock()
        return sid

    def get(self, sid: str) -> GirderRepo:
        with self._lock:
            repo = self._repos.get(sid) if sid else None
            if repo:
                self._seen[sid] = self._clock()
        if repo is None:
            raise SessioneScaduta("sid")
        return repo

    def logout(self, sid: str) -> None:
        with self._lock:
            repo = self._repos.pop(sid, None)
            self._seen.pop(sid, None)
        if repo:
            repo.logout()

    def close(self, sid: str) -> None:
        with self._lock:
            repo = self._repos.pop(sid, None)
            self._seen.pop(sid, None)
        if repo:
            repo.close()

    def close_idle(self, max_secondi: float) -> int:
        """Fa logout delle sessioni non usate da oltre max_secondi (ricarica del browser = sid perso)."""
        with self._lock:
            ora = self._clock()
            vecchi = [s for s, t in self._seen.items() if ora - t > max_secondi]
        for s in vecchi:
            try:
                self.logout(s)
            except Exception:  # noqa: BLE001 - un logout fallito non deve fermare gli altri
                self.close(s)
        return len(vecchi)

    def __len__(self) -> int:
        return len(self._repos)

    def __contains__(self, sid) -> bool:
        return sid in self._repos
