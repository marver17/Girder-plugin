"""Contratto di `diadema_trame.data.cache.FileCache` (T1, solo stdlib).

- FileCache(root: Path, max_bytes: int); `root` e' creata se manca ed e' propria della sessione.
- `put(file_id, suffix, scrivi) -> Path`: se il file e' in cache lo ritorna senza chiamare `scrivi`;
  altrimenti chiama `scrivi(path)` che deve scrivere il file, poi applica il limite.
- `get(file_id) -> Path | None`: ritorna il file se presente e lo segna come usato di recente (LRU).
- Il file si chiama `<file_id><suffix>` (es. `.nii.gz`): mai il nome originale, mai sottocartelle col nome.
- Limite in byte: dopo ogni put si eliminano i meno usati finche' totale <= max_bytes; il file appena
  scritto non viene eliminato.
- `total_bytes()`; `clear()` cancella la cartella `root` intera (chiusura sessione).
"""
from pathlib import Path

from diadema_trame.data.cache import FileCache


def scrivi(n, byte=b"x"):
    def f(p: Path):
        p.write_bytes(byte * n)
    return f


def test_nome_per_id_con_suffisso(tmp_path):
    c = FileCache(tmp_path / "s1", max_bytes=100)
    p = c.put("5f0a1b", ".nii.gz", scrivi(4))
    assert p.name == "5f0a1b.nii.gz" and p.parent == c.root and p.read_bytes() == b"xxxx"


def test_hit_non_riscrive(tmp_path):
    c = FileCache(tmp_path / "s1", max_bytes=100)
    chiamate = []
    c.put("a", ".nii", lambda p: (chiamate.append(1), p.write_bytes(b"1")))
    c.put("a", ".nii", lambda p: (chiamate.append(1), p.write_bytes(b"2")))
    assert len(chiamate) == 1 and c.get("a").read_bytes() == b"1"


def test_get_assente(tmp_path):
    assert FileCache(tmp_path / "s", max_bytes=10).get("zz") is None


def test_limite_in_byte_evizione_lru(tmp_path):
    c = FileCache(tmp_path / "s", max_bytes=8)
    c.put("a", ".nii", scrivi(4)); c.put("b", ".nii", scrivi(4))
    assert c.get("a")                     # a usato di recente, b e' il meno usato
    c.put("c", ".nii", scrivi(4))
    assert c.get("b") is None and c.get("a") and c.get("c")
    assert c.total_bytes() <= 8


def test_limite_mai_superato_con_molti_file(tmp_path):
    c = FileCache(tmp_path / "s", max_bytes=10)
    for i in range(20):
        c.put(f"f{i}", ".nii", scrivi(3))
        assert c.total_bytes() <= 10
    assert c.get("f19") is not None


def test_clear_cancella_la_cartella(tmp_path):
    c = FileCache(tmp_path / "s", max_bytes=10)
    c.put("a", ".nii", scrivi(1))
    c.clear()
    assert not (tmp_path / "s").exists()
