"""Contratto di `diadema_trame.data.sessions.SessionRegistry` (T1).

SessionRegistry(api_url, cache_root: Path, max_cache_bytes=2<<30): registro `sid -> GirderRepo`.
- login(user, password) -> sid: autentica con /user/authentication su un client usa e getta; password mai
  conservata (ne' nel registro ne' nei repo); credenziali errate (401) -> PermessoNegato, nessuna sessione.
  `sid` = secrets.token_urlsafe(>=24 byte), nuovo a ogni login (niente session fixation); il token Girder non e'
  mai restituito ne' uguale al sid, e non compare in repr()/str() del registro.
- get(sid) -> GirderRepo; sid sconosciuto/vuoto -> SessioneScaduta.
- Una istanza GirderRepo (quindi GirderClient e cartella di cache `cache_root/<qualcosa>`) per sid.
- logout(sid): revoca il token su Girder, rimuove la sessione, cancella la cache. close(sid): come logout
  senza revoca (chiusura del client browser). Entrambi idempotenti (sid ignoto = nessun errore).
- len(registry) e `sid in registry`.
"""
import pytest

from conftest import API, raggiungibili_con
from diadema_trame.data.errors import PermessoNegato, SessioneScaduta
from diadema_trame.data.sessions import SessionRegistry


@pytest.fixture
def reg(girder, due_utenti, tmp_path):
    return SessionRegistry(API, tmp_path / "cache", max_cache_bytes=1000)


def test_login_crea_sid_casuale_distinto_dal_token(girder, reg):
    sid = reg.login("alice", "pw-sintetica")
    assert isinstance(sid, str) and len(sid) >= 32 and sid in reg and len(reg) == 1
    tok = reg.get(sid)._gc.token
    assert tok and tok != sid and tok in girder.tokens
    assert tok not in repr(reg) and tok not in str(reg)
    assert reg.login("alice", "pw-sintetica") != sid  # nuovo sid a ogni login


def test_password_errata_nessuna_sessione(reg):
    with pytest.raises(PermessoNegato):
        reg.login("alice", "sbagliata")
    assert len(reg) == 0


def test_password_non_conservata(reg):
    reg.login("alice", "pw-sintetica")
    assert not raggiungibili_con(reg, "pw-sintetica")


def test_sid_sconosciuto_e_scaduto(reg):
    for sid in ("", "inventato", None):
        with pytest.raises(SessioneScaduta):
            reg.get(sid)


def test_un_client_e_una_cache_per_sid(reg, due_utenti):
    a, b = reg.login("alice", "pw-sintetica"), reg.login("bob", "pw-sintetica")
    ra, rb = reg.get(a), reg.get(b)
    assert ra is not rb and ra._gc is not rb._gc and ra._gc.token != rb._gc.token
    assert ra._cache.root != rb._cache.root
    assert reg.get(a) is ra


def test_logout_revoca_rimuove_e_cancella_cache(girder, reg, due_utenti):
    sid = reg.login("alice", "pw-sintetica")
    repo = reg.get(sid)
    repo.download_item_file(due_utenti.ia)
    tok, root = repo._gc.token, repo._cache.root
    assert root.exists()
    reg.logout(sid)
    assert sid not in reg and tok not in girder.tokens and not root.exists()
    with pytest.raises(SessioneScaduta):
        reg.get(sid)
    reg.logout(sid)  # idempotente


def test_close_cancella_cache_senza_revocare_e_non_tocca_gli_altri(girder, reg, due_utenti):
    a, b = reg.login("alice", "pw-sintetica"), reg.login("bob", "pw-sintetica")
    ra, rb = reg.get(a), reg.get(b)
    ra.download_item_file(due_utenti.ia); rb.download_item_file(due_utenti.ib)
    tok = ra._gc.token
    reg.close(a)
    assert a not in reg and tok in girder.tokens and not ra._cache.root.exists()
    assert rb._cache.root.exists() and b in reg
    reg.close("ignoto")


# --- revisione: sessioni orfane, rete, permessi ------------------------------
def test_chiude_sessioni_inattive(girder, due_utenti, tmp_path):
    t = [0.0]
    reg = SessionRegistry(API, tmp_path / "cache", max_cache_bytes=1000, clock=lambda: t[0])
    a, b = reg.login("alice", "pw-sintetica"), reg.login("bob", "pw-sintetica")
    ra = reg.get(a)
    tok, root = ra._gc.token, ra._cache.root
    t[0] = 100
    reg.get(b)                       # get aggiorna last_seen: b resta vivo
    assert reg.close_idle(60) == 1
    assert a not in reg and b in reg and tok not in girder.tokens and not root.exists()


def test_close_idle_un_logout_fallito_non_ferma_gli_altri(girder, due_utenti, tmp_path):
    t = [0.0]
    reg = SessionRegistry(API, tmp_path / "cache", max_cache_bytes=1000, clock=lambda: t[0])
    a, b = reg.login("alice", "pw-sintetica"), reg.login("bob", "pw-sintetica")
    reg.get(a).logout = lambda: (_ for _ in ()).throw(RuntimeError("boom"))
    t[0] = 100
    reg.close_idle(60)
    assert a not in reg and b not in reg


def test_avvio_rimuove_cache_di_processi_precedenti(tmp_path):
    vecchia = tmp_path / "cache" / "sess-0123abcd"
    vecchia.mkdir(parents=True)
    (vecchia / "f.nii").write_bytes(b"x")
    # cache_root puo' essere una cartella qualsiasi: cio' che non e' una sessione non si tocca
    altro = tmp_path / "cache" / "dati-utente.txt"
    altro.write_text("da non cancellare")
    SessionRegistry(API, tmp_path / "cache")
    assert not vecchia.exists() and altro.exists()


def test_login_girder_non_raggiungibile(girder, reg):
    from diadema_trame.data.errors import ReteNonRaggiungibile
    girder.down = True
    with pytest.raises(ReteNonRaggiungibile):
        reg.login("alice", "pw-sintetica")


def test_cartelle_cache_solo_proprietario(girder, reg, tmp_path):
    sid = reg.login("alice", "pw-sintetica")
    assert (tmp_path / "cache").stat().st_mode & 0o777 == 0o700
    assert reg.get(sid)._cache.root.stat().st_mode & 0o777 == 0o700
