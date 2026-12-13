"""Integrazione a due utenti sulla stessa istanza della shell (obbligatorio da piano T1).

Scelta dichiarata: niente vero server trame avviato (troppo pesante e non serve per provare lo stato).
Si costruisce l'app reale `create_app(server, api_url=..., cache_root=...)` su un server trame vero ma
non avviato, e si pilotano gli stessi `ShellHandlers` che i trigger chiamano, con due sid.
Contratto di `diadema_trame.shell.app`:
  - `create_app(server=None, *, api_url, cache_root=None, max_cache_bytes=...) -> ShellApp`;
    ShellApp ha `.server`, `.handlers` (ShellHandlers) e `.registry` (SessionRegistry), costante di classe
    `CLIENT_ONLY` (tuple dei nomi di stato per-utente).
  - tutte le variabili di stato per-utente (sid, who, err, rows, total, crumbs, detail, hits, q) sono dichiarate
    con `state.client_only(...)`, cioe' compaiono in `trame__client_only`.
  - i trigger ritornano i dati al solo chiamante; lo stato condiviso del server non contiene mai dati utente,
    ne' sid, ne' token. Ne' il modulo ne' i suoi import toccano trame_slicer, vtk o slicer.
"""
import asyncio
import json
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import ALICE_ITEM, API, BOB_ITEM, PAZIENTE, raggiungibili_con, snapshot_stato

pytest.importorskip("trame", reason="serve l'extra `shell` (trame>=3, trame-vuetify)")
from trame.app import get_server  # noqa: E402

from diadema_trame.shell.app import create_app  # noqa: E402

SRC = str(Path(__file__).resolve().parents[1] / "src")


@pytest.fixture
def app(girder, due_utenti, tmp_path):
    server = get_server("shell-test", client_type="vue3")
    return create_app(server, api_url=API, cache_root=tmp_path / "cache")


def test_stato_per_utente_dichiarato_client_only(app):
    snap = snapshot_stato(app.server.state)
    assert {"sid", "who", "err", "rows", "total", "crumbs", "detail", "hits", "q"} <= set(app.CLIENT_ONLY)
    assert set(app.CLIENT_ONLY) <= set(snap["trame__client_only"])


def test_due_utenti_nessuna_fuga_nello_stato_condiviso(app, due_utenti, girder):
    d, h = due_utenti, app.handlers
    a = h.login("alice", "pw-sintetica")["ok"]["sid"]
    b = h.login("bob", "pw-sintetica")["ok"]["sid"]
    assert a != b

    # ciascuno naviga i propri dati, in ordine intercalato
    ra = h.ls(a, "folder", d.fa, 1, 10)["ok"]
    rb = h.ls(b, "folder", d.fb, 1, 10)["ok"]
    da, db = h.detail(a, d.ia), h.detail(b, d.ib)
    assert [r["name"] for r in ra["rows"]] == [ALICE_ITEM] and [r["name"] for r in rb["rows"]] == [BOB_ITEM]
    assert BOB_ITEM not in json.dumps(ra) + json.dumps(da) and ALICE_ITEM not in json.dumps(rb) + json.dumps(db)
    assert [c["name"] for c in h.ls(a, "root", "", 1, 10)["ok"]["rows"]] == ["coll-alice"]
    assert [c["name"] for c in h.ls(b, "root", "", 1, 10)["ok"]["rows"]] == ["coll-bob"]

    # bob non arriva ai dati di alice, nemmeno con il sid di alice sbagliato o il suo ID cartella
    assert h.ls(b, "folder", d.fa, 1, 10) == {"err": "PermessoNegato"}
    assert h.detail(b, d.ia) == {"err": "PermessoNegato"}

    # stato condiviso del server: nessun dato, sid o token di nessuno dei due
    condiviso = json.dumps(snapshot_stato(app.server.state), default=str)
    for segreto in (ALICE_ITEM, BOB_ITEM, "ALICE7", "BOB9", PAZIENTE, "coll-alice", "coll-bob", a, b, "pw-sintetica", *girder.tokens):
        assert segreto not in condiviso, segreto

    # i handler non trattengono risultati: dopo le chiamate nessun dato di alice e' raggiungibile da handlers/registro
    for segreto in (ALICE_ITEM, BOB_ITEM, PAZIENTE, "coll-alice", "pw-sintetica"):
        assert not raggiungibili_con(app.handlers, segreto), segreto


def test_logout_di_alice_non_tocca_bob(app, due_utenti):
    d, h = due_utenti, app.handlers
    a = h.login("alice", "pw-sintetica")["ok"]["sid"]
    b = h.login("bob", "pw-sintetica")["ok"]["sid"]
    h.logout(a)
    assert h.ls(a, "root", "", 1, 10) == {"err": "SessioneScaduta", "relogin": True}
    assert h.ls(b, "root", "", 1, 10)["ok"]["total"] == 1


def test_la_shell_non_importa_slicer_ne_vtk():
    codice = ("import sys, diadema_trame.shell.app, diadema_trame.data.repo;"
              "print(sorted(m for m in sys.modules if m.split('.')[0] in ('vtk','vtkmodules','trame_slicer','slicer','trame_vtk')))")
    r = subprocess.run([sys.executable, "-c", codice], capture_output=True, text=True, env={"PYTHONPATH": SRC, "PATH": ""})
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == "[]"


def test_il_layer_dati_non_importa_trame():
    codice = ("import sys, diadema_trame.data.repo, diadema_trame.data.sessions, diadema_trame.data.cache;"
              "print(sorted(m for m in sys.modules if m.split('.')[0] in ('trame','trame_server','trame_client')))")
    r = subprocess.run([sys.executable, "-c", codice], capture_output=True, text=True, env={"PYTHONPATH": SRC, "PATH": ""})
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == "[]"


def test_stato_condiviso_solo_costanti_di_interfaccia(app):
    chiavi = {k for k in snapshot_stato(app.server.state) if not k.startswith("trame__")}
    assert chiavi - set(app.CLIENT_ONLY) == {"page_size"}


def test_trigger_due_utenti_e_sid_inventato(app, due_utenti):
    d = due_utenti

    async def scenario():
        a = (await app.login("alice", "pw-sintetica"))["ok"]["sid"]
        b = (await app.login("bob", "pw-sintetica"))["ok"]["sid"]
        ra = await app.rpc("ls", a, "folder", d.fa, 1, 10)
        rb = await app.rpc("ls", b, "folder", d.fb, 1, 10)
        assert [r["name"] for r in ra["ok"]["rows"]] == [ALICE_ITEM] and [r["name"] for r in rb["ok"]["rows"]] == [BOB_ITEM]
        assert (await app.rpc("ls", b, "folder", d.fa, 1, 10))["err"] == "PermessoNegato"
        assert (await app.download(a, d.ia))["ok"] == b"AAAA"
        assert (await app.download(b, d.ia))["err"] == "PermessoNegato"
        for r in (await app.rpc("ls", "inventato", "root", "", 1, 10), await app.download("inventato", d.ia)):
            assert r["err"] == "SessioneScaduta" and r["relogin"] is True
    asyncio.run(scenario())


def test_pulizia_periodica_sopravvive_agli_errori_e_si_ferma_all_uscita(app, due_utenti, monkeypatch):
    from diadema_trame.shell import app as modulo
    monkeypatch.setattr(modulo.ShellApp, "INTERVALLO_S", 0.01)
    chiamate = []

    def rotto(_):
        chiamate.append(1)
        raise RuntimeError("boom")
    monkeypatch.setattr(app.registry, "close_idle", rotto)

    async def scenario():
        sid = app.handlers.login("alice", "pw-sintetica")["ok"]["sid"]
        app.server.controller.on_server_ready()
        task = app._pulizia
        await asyncio.sleep(0.1)
        assert not task.done() and len(chiamate) >= 2        # un errore non uccide il ciclo
        monkeypatch.undo()
        app.server.controller.on_server_exited()
        await asyncio.sleep(0.01)
        assert task.cancelled() and sid not in app.registry  # uscita: task annullato, sessioni chiuse
    asyncio.run(scenario())
