"""Cache su disco per sessione: file chiamati per ID Girder, limite in byte, eviction LRU."""
from __future__ import annotations

import shutil
import threading
from collections import OrderedDict
from pathlib import Path
from typing import Callable


class FileCache:
    def __init__(self, root: Path, max_bytes: int):
        self.root = Path(root)
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.max_bytes = max_bytes
        self._lru: OrderedDict[str, Path] = OrderedDict()  # il meno usato per primo
        self._lock = threading.Lock()

    def get(self, file_id: str) -> Path | None:
        with self._lock:
            return self._get(file_id)

    def _get(self, file_id):
        p = self._lru.get(file_id)
        if p is None or not p.exists():
            return None
        self._lru.move_to_end(file_id)
        return p

    def put(self, file_id: str, suffix: str, scrivi: Callable[[Path], None]) -> Path:
        with self._lock:
            p = self._get(file_id)
            if p:
                return p
            p = self.root / f"{file_id}{suffix}"
            try:
                scrivi(p)
            except BaseException:
                p.unlink(missing_ok=True)  # niente file parziali
                raise
            self._lru[file_id] = p
            while len(self._lru) > 1 and self._total() > self.max_bytes:
                self._lru.popitem(last=False)[1].unlink(missing_ok=True)
            return p

    def _total(self) -> int:
        return sum(p.stat().st_size for p in self._lru.values() if p.exists())

    def total_bytes(self) -> int:
        with self._lock:
            return self._total()

    def clear(self) -> None:
        with self._lock:
            self._lru.clear()
            shutil.rmtree(self.root, ignore_errors=True)
