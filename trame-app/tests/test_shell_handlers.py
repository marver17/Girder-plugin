"""Contratto di `diadema_trame.shell.handlers.ShellHandlers` (T1): logica della shell senza trame.

ShellHandlers(registry: SessionRegistry). Metodi sincroni (l'adattatore trame li esegue con to_thread),
ognuno ritorna un dict serializzabile: {"ok": <dati>} oppure {"err": <NomeClasseErrore>[, "relogin": True]};
mai dati insieme a un errore. Nessuno stato per-utente sull'istanza: tutto sta nel registro (sid -> sessione).
  login(user, password) -> {"ok": {"sid", "user": {"login", "name"?}}}; credenziali errate -> {"err": "PermessoNegato"}.
  ls(sid, ptype, pid, page, size) -> {"ok": {"rows": [...], "total": n}}. ptype "root" (collection), "collection"
      (cartelle), "folder" (sottocartelle poi item). Riga: {"id","name","kind": "collection|folder|item","size"?}.
      page parte da 1.
  detail(sid, item_id) -> {"ok": {"id","name","size","bids": {subject,session,modality},"meta" filtrato,"files"}}.
  search(sid, parent_id, parent_type, subject, session, modality) -> {"ok": {"hits": [{item_id,name,bids}]}}.
  logout(sid) / close(sid) -> {"ok": True}, idempotenti.
Prima di ogni operazione con sid: me() (token anonimo = scaduto). SessioneScaduta o sid sconosciuto ->
{"err": "SessioneScaduta", "relogin": True} e la sessione viene chiusa (rimossa, cache cancellata).
403 -> {"err": "PermessoNegato"} senza "ok". Log: solo ID, mai nomi di file, soggetti, pazienti, token, password.
"""
import logging

import pytest

from conftest import ALICE_ITEM, API, BOB_ITEM, PAZIENTE
from diadema_trame.data.sessions import SessionRegistry
from diadema_trame.shell.handlers import ShellHandlers


@pytest.fixture
def sh(girder, due_utenti, tmp_path):
    reg = SessionRegistry(API, tmp_path / "cache", max_cache_bytes=1000)
    return ShellHandlers(reg), reg, due_utenti, girder


def entra(h, user):
    r = h.login(user, "pw-sintetica")
    return r["ok"]["sid"]


def test_login_e_errore_credenziali(sh):
    h, reg, d, g = sh
    r = h.login("alice", "pw-sintetica")
    assert r["ok"]["user"]["login"] == "alice" and r["ok"]["sid"] in reg
    assert "token" not in str(r).lower() and not any(t in str(r) for t in g.tokens)
    assert h.login("alice", "no") == {"err": "PermessoNegato"} and len(reg) == 1


def test_navigazione_root_collection_folder(sh):
    h, _, d, g = sh
    sid = entra(h, "alice")
    root = h.ls(sid, "root", "", 1, 10)["ok"]
    assert [(r["name"], r["kind"]) for r in root["rows"]] == [("coll-alice", "collection")] and root["total"] == 1
    cartelle = h.ls(sid, "collection", d.ca, 1, 10)["ok"]["rows"]
    assert [(r["id"], r["kind"]) for r in cartelle] == [(d.fa, "folder")]
    g.add_folder("anat", d.fa, "folder", {d.alice: 2})
    righe = h.ls(sid, "folder", d.fa, 1, 10)["ok"]
    assert [r["kind"] for r in righe["rows"]] == ["folder", "item"] and righe["total"] == 2


def test_dettaglio_con_metadati_filtrati(sh):
    h, _, d, _ = sh
    sid = entra(h, "alice")
    det = h.detail(sid, d.ia)["ok"]
    assert det["meta"] == {"bids": {"modality": "T1w"}} and det["bids"]["subject"] == "ALICE7"
    assert PAZIENTE not in str(det)


def test_ricerca_bids(sh):
    h, _, d, g = sh
    g.add_item(d.fa, "sub-ALICE7_ses-02_FLAIR.nii.gz")
    sid = entra(h, "alice")
    hits = h.search(sid, d.ca, "collection", "ALICE7", "02", None)["ok"]["hits"]
    assert [x["name"] for x in hits] == ["sub-ALICE7_ses-02_FLAIR.nii.gz"]


# --- 1. permessi ------------------------------------------------------------
def test_403_nessun_dato(sh):
    h, _, d, _ = sh
    sid = entra(h, "bob")
    for r in (h.ls(sid, "folder", d.fa, 1, 10), h.ls(sid, "collection", d.ca, 1, 10), h.detail(sid, d.ia),
              h.search(sid, d.ca, "collection", None, None, None)):
        assert r == {"err": "PermessoNegato"}
    assert h.ls(sid, "root", "", 1, 10)["ok"]["total"] == 1   # sessione ancora valida: nessun relogin


# --- 2. sessione scaduta ---------------------------------------------------------
def test_token_anonimo_riporta_al_login_e_cancella_sessione(sh):
    h, reg, d, g = sh
    sid = entra(h, "alice")
    repo = reg.get(sid)
    repo.download_item_file(d.ia)
    root = repo._cache.root
    g.revoke(repo._gc.token)                      # Girder: 200 anonimo, non 401
    r = h.ls(sid, "root", "", 1, 10)
    assert r == {"err": "SessioneScaduta", "relogin": True}
    assert sid not in reg and not root.exists()


def test_401_riporta_al_login(sh):
    h, reg, d, g = sh
    sid = entra(h, "alice")
    g.force(r"^folder$", 401)
    assert h.ls(sid, "collection", d.ca, 1, 10) == {"err": "SessioneScaduta", "relogin": True}
    assert sid not in reg


@pytest.mark.parametrize("sid", ["", "inventato"])
def test_sid_sconosciuto(sh, sid):
    h = sh[0]
    assert h.ls(sid, "root", "", 1, 10) == {"err": "SessioneScaduta", "relogin": True}
    assert h.detail(sid, "x") == {"err": "SessioneScaduta", "relogin": True}


def test_logout_e_close_idempotenti(sh):
    h, reg, d, g = sh
    s1, s2 = entra(h, "alice"), entra(h, "bob")
    assert h.logout(s1) == {"ok": True} and s1 not in reg
    assert h.close(s2) == {"ok": True} and s2 not in reg
    assert h.logout(s1) == {"ok": True}


# --- 7. log ------------------------------------------------------------------------
def test_nessun_nome_nei_log(sh, caplog):
    h, reg, d, g = sh
    caplog.set_level(logging.DEBUG)
    sid = entra(h, "alice")
    h.ls(sid, "root", "", 1, 10); h.ls(sid, "collection", d.ca, 1, 10); h.ls(sid, "folder", d.fa, 1, 10)
    h.detail(sid, d.ia); h.search(sid, d.ca, "collection", "ALICE7", None, "T1w")
    reg.get(sid).download_item_file(d.ia)
    bob = entra(h, "bob")
    h.ls(bob, "folder", d.fa, 1, 10)                    # 403
    g.revoke(reg.get(sid)._gc.token); h.ls(sid, "root", "", 1, 10)   # sessione scaduta
    h.logout(bob)
    testo = "\n".join(r.getMessage() + " " + str(r.args) + " " + (str(r.exc_info) if r.exc_info else "") for r in caplog.records)
    for segreto in ("ALICE7", "BOB9", PAZIENTE, "pw-sintetica", "coll-alice", ALICE_ITEM, BOB_ITEM, "alice", "bob", *g.tokens, "sub-"):
        assert segreto not in testo, segreto


def test_download_passa_dal_handler(sh):
    h, reg, d, g = sh
    sid = entra(h, "alice")
    r = h.download(sid, d.ia)
    assert open(r["ok"], "rb").read() == b"AAAA" and "sub-" not in r["ok"]
    assert h.download(sid, d.ib) == {"err": "PermessoNegato"}
    g.revoke(reg.get(sid)._gc.token)
    assert h.download(sid, d.ia) == {"err": "SessioneScaduta", "relogin": True} and sid not in reg
    assert h.download("inventato", d.ia) == {"err": "SessioneScaduta", "relogin": True}


# --- 8. account: gruppi e permessi --------------------------------------------------
def test_gruppi_con_membri_senza_email(sh):
    h, _, d, g = sh
    g.add_group("radiologi", [d.alice])
    sid = entra(h, "alice")
    r = h.groups(sid)["ok"]["groups"]
    assert r == [{"id": r[0]["id"], "name": "radiologi", "members": ["alice"]}]
    assert "example.invalid" not in str(r)
    assert h.groups("inventato") == {"err": "SessioneScaduta", "relogin": True}


def test_permessi_lettura_senza_email_e_403(sh):
    h, _, d, _ = sh
    acl = h.access(entra(h, "alice"), "folder", d.fa)["ok"]
    assert acl["users"] == [{"id": d.alice, "login": "alice", "level": 2}] and "example.invalid" not in str(acl)
    assert h.access(entra(h, "bob"), "folder", d.fa) == {"err": "PermessoNegato"}


def test_modifica_permesso_solo_se_girder_lo_consente(sh):
    h, _, d, g = sh
    sid = entra(h, "alice")
    assert h.set_access(sid, "folder", d.fa, d.alice, 2) == {"ok": True}      # invariato: l'ACL resta
    g.folders[d.fa]["access"][d.bob] = 0
    assert h.set_access(sid, "folder", d.fa, d.bob, 1) == {"ok": True} and g.folders[d.fa]["access"][d.bob] == 1
    assert h.set_access(entra(h, "bob"), "folder", d.fa, d.bob, 2) == {"err": "PermessoNegato"}
    assert g.folders[d.fa]["access"][d.bob] == 1
    assert h.set_access(sid, "folder", d.fa, d.bob, 9) == {"err": "ValoreNonValido"}


# --- 9. revisione set_access ---------------------------------------------------------
@pytest.mark.parametrize("level", [True, False, 1.0, "1", None, 3, -1])
def test_set_access_livello_solo_int_0_1_2(sh, level):
    h, _, d, g = sh
    assert h.set_access(entra(h, "alice"), "folder", d.fa, d.alice, level) == {"err": "ValoreNonValido"}


def test_set_access_utente_assente_e_kind_non_valido(sh):
    h, _, d, _ = sh
    sid = entra(h, "alice")
    assert h.set_access(sid, "folder", d.fa, "f" * 24, 1) == {"err": "NonTrovato"}
    assert h.access(sid, "item", d.ia) == {"err": "NonTrovato"}


def test_set_access_non_abbassa_il_proprio_livello(sh):
    h, _, d, g = sh
    r = h.set_access(entra(h, "alice"), "folder", d.fa, d.alice, 1)
    assert r == {"err": "LivelloProprioRidotto"} and g.folders[d.fa]["access"][d.alice] == 2


def test_set_access_conserva_flags(sh, monkeypatch):
    h, reg, d, _ = sh
    sid = entra(h, "alice")
    repo = reg.get(sid)
    monkeypatch.setattr(repo, "get_access", lambda k, i: {
        "users": [{"id": d.alice, "level": 2, "flags": ["f1"]}, {"id": d.bob, "level": 0, "flags": ["f2"]}],
        "groups": [{"id": "g1", "level": 0, "flags": ["f3"]}, {"id": "g2", "level": 1}]})
    visto = {}
    monkeypatch.setattr(repo, "set_access", lambda k, i, acl, public=None: visto.update(acl))
    assert h.set_access(sid, "folder", d.fa, d.bob, 1) == {"ok": True}
    assert visto == {"users": [{"id": d.alice, "level": 2, "flags": ["f1"]}, {"id": d.bob, "level": 1, "flags": ["f2"]}],
                     "groups": [{"id": "g1", "level": 0, "flags": ["f3"]}, {"id": "g2", "level": 1, "flags": []}]}
