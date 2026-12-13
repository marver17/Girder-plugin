"""Contratto di `diadema_trame.data.repo.GirderRepo` (T1) contro il Girder finto di conftest.

GirderRepo(api_url, token, cache: FileCache): attributi `_gc` (GirderClient) e `_cache` (FileCache), come nello spike; un `girder_client.GirderClient` proprio, token impostato con
setToken. Nessun filtro di permessi nell'app: decide Girder, l'app traduce gli errori.
Errori: 401 -> SessioneScaduta; 403 -> PermessoNegato; 400/404 -> NonTrovato; OSError di rete ->
ReteNonRaggiungibile; altro -> GirderError. Mai dati parziali con l'eccezione.
API:
  me() -> dict; user/me null (token revocato = anonimo, 200) -> SessioneScaduta.
  collections(limit=50, offset=0) / folders(parent_id, parent_type="folder", ...) / items(folder_id, ...) -> Pagina
      con sort esplicito; totale da Girder-Total-Count (None se manca; allora ha_altri = len(righe) == limit).
      Le righe item hanno `meta` gia' filtrato con filtra_metadati.
  item_detail(item_id) -> dict {id, name, size, updated, bids (BidsInfo), meta (filtrato), files:[{id,name,size}]}
  search_bids(parent_id, parent_type, *, subject=None, session=None, modality=None) -> list[dict]
      {item_id, name, bids}; Girder resource/search non cerca nei metadati: per l'alfa si scende da
      collection/cartella e si filtra sui nomi sub-/ses-/modalita' (item e cartelle antenate). Soggetto e
      sessione accettati con o senza prefisso ("01" o "sub-01"). Niente permesso -> PermessoNegato.
  download_item_file(item_id) -> Path nella cache (chiave: ID del file Girder), nessun nuovo GET se in cache.
  users(limit, offset) -> Pagina di {id, login, firstName, lastName} (mai email); groups(...) -> Pagina di
      {id, name}; group_members(group_id) -> Pagina di {id, login}.
  get_access(kind, id) -> dict ACL Girder; set_access(kind, id, access: dict, public: bool|None = None);
      kind in {"folder","collection"}, altrimenti NonTrovato (il kind arriva dal client: ValueError sfuggirebbe a `_run`, che cattura solo GirderError). La modifica la decide Girder (403 -> PermessoNegato).
  logout(): DELETE token/session (errori ignorati) e cache cancellata; close(): solo cache cancellata.
"""
import pytest

from conftest import API, ADMIN, PAZIENTE, READ
from diadema_trame.data.cache import FileCache
from diadema_trame.data.errors import NonTrovato, PermessoNegato, ReteNonRaggiungibile, SessioneScaduta, GirderError
from diadema_trame.data.models import BidsInfo, Pagina
from diadema_trame.data.repo import GirderRepo


def repo_di(girder, uid, tmp_path, nome="s", max_bytes=1000):
    return GirderRepo(API, girder.token_for(uid), FileCache(tmp_path / nome, max_bytes=max_bytes))


@pytest.fixture
def dati(girder, due_utenti, tmp_path):
    return girder, due_utenti, repo_di(girder, due_utenti.alice, tmp_path), repo_di(girder, due_utenti.bob, tmp_path, "b")


# --- 1. ACL: decide Girder -------------------------------------------------
def test_403_diventa_permesso_negato_senza_dati(dati):
    _, d, _, bob = dati
    with pytest.raises(PermessoNegato):
        bob.items(d.fa)
    with pytest.raises(PermessoNegato):
        bob.folders(d.ca, "collection")
    with pytest.raises(PermessoNegato):
        bob.item_detail(d.ia)
    with pytest.raises(PermessoNegato):
        bob.download_item_file(d.ia)


def test_l_app_non_filtra_i_permessi_da_sola(dati):
    """Il Girder finto concede a bob il READ: l'app deve mostrare tutto, senza ulteriori restrizioni."""
    g, d, alice, bob = dati
    g.collections[d.ca]["access"][d.bob] = READ
    g.folders[d.fa]["access"][d.bob] = READ
    assert [c["name"] for c in bob.collections().items] == ["coll-alice", "coll-bob"]
    assert len(bob.items(d.fa).items) == 1


def test_collections_solo_quelle_visibili(dati):
    _, _, alice, bob = dati
    assert [c["name"] for c in alice.collections().items] == ["coll-alice"]
    assert [c["name"] for c in bob.collections().items] == ["coll-bob"]


def test_id_inesistente_non_trovato(dati):
    _, _, alice, _ = dati
    with pytest.raises(NonTrovato):
        alice.item_detail("deadbeef")


def test_errore_di_rete_e_5xx(dati):
    g, d, alice, _ = dati
    g.force(r"^item$", 500)
    with pytest.raises(GirderError) as e:
        alice.items(d.fa)
    assert not isinstance(e.value, (PermessoNegato, SessioneScaduta))
    g.forced.clear(); g.down = True
    with pytest.raises(ReteNonRaggiungibile):
        alice.items(d.fa)


# --- 2. sessione scaduta ---------------------------------------------------
def test_me_ok(dati):
    assert dati[2].me()["login"] == "alice"


def test_token_revocato_e_anonimo_me_diventa_sessione_scaduta(dati):
    g, _, alice, _ = dati
    g.revoke(alice._gc.token)
    with pytest.raises(SessioneScaduta):
        alice.me()


def test_401_diventa_sessione_scaduta(dati):
    g, d, alice, _ = dati
    g.force(r"^item$", 401)
    with pytest.raises(SessioneScaduta):
        alice.items(d.fa)


# --- navigazione e paginazione ---------------------------------------------
def test_paginazione_con_totale(girder, due_utenti, tmp_path):
    d = due_utenti
    for i in range(25):
        girder.add_item(d.fa, f"sub-ALICE7_ses-01_run-{i:02d}_FLAIR.nii.gz")
    r = repo_di(girder, d.alice, tmp_path)
    p1, p2, p3 = r.items(d.fa, limit=10), r.items(d.fa, limit=10, offset=10), r.items(d.fa, limit=10, offset=20)
    assert isinstance(p1, Pagina) and p1.totale == 26
    assert [len(p.items) for p in (p1, p2, p3)] == [10, 10, 6]
    assert [p.ha_altri for p in (p1, p2, p3)] == [True, True, False]
    assert len({i["_id"] for p in (p1, p2, p3) for i in p.items}) == 26


def test_paginazione_senza_total_count(girder, due_utenti, tmp_path):
    girder.total_count = False
    d = due_utenti
    for i in range(3):
        girder.add_item(d.fa, f"x{i}.nii.gz")
    r = repo_di(girder, d.alice, tmp_path)
    p = r.items(d.fa, limit=2)
    assert p.totale is None and p.ha_altri is True
    assert r.items(d.fa, limit=10).ha_altri is False


def test_items_con_metadati_filtrati(dati):
    _, d, alice, _ = dati
    riga = alice.items(d.fa).items[0]
    assert riga["meta"] == {"bids": {"modality": "T1w"}}


# --- 5. metadati filtrati nel dettaglio ------------------------------------
def test_item_detail_filtra_metadati_e_riconosce_bids(dati):
    _, d, alice, _ = dati
    det = alice.item_detail(d.ia)
    assert det["id"] == d.ia and det["bids"] == BidsInfo("ALICE7", "01", "T1w")
    assert det["meta"] == {"bids": {"modality": "T1w"}}
    assert PAZIENTE not in repr(det)
    assert [f["name"] for f in det["files"]] == [det["name"]]


# --- 4. ricerca BIDS --------------------------------------------------------
@pytest.fixture
def albero(girder, due_utenti, tmp_path):
    d = due_utenti
    for nome in ("sub-01_ses-01_T1w.nii.gz", "sub-01_ses-01_FLAIR.nii.gz", "sub-01_ses-02_T1w.nii.gz",
                 "sub-02_ses-01_T1w.nii.gz", "note.txt"):
        girder.add_item(d.fa, nome)
    sub = girder.add_folder("anat", d.fa, "folder", {d.alice: ADMIN})
    girder.add_item(sub, "sub-03_ses-01_T1w.nii.gz")
    girder.add_item(d.fb, "sub-01_ses-01_T1w.nii.gz")  # di bob: alice non deve vederlo
    return repo_di(girder, d.alice, tmp_path), d


def nomi(hits):
    return sorted(h["name"] for h in hits)


def test_search_per_soggetto(albero):
    r, d = albero
    assert nomi(r.search_bids(d.ca, "collection", subject="01")) == ["sub-01_ses-01_FLAIR.nii.gz", "sub-01_ses-01_T1w.nii.gz", "sub-01_ses-02_T1w.nii.gz"]
    assert nomi(r.search_bids(d.ca, "collection", subject="sub-01")) == nomi(r.search_bids(d.ca, "collection", subject="01"))


def test_search_per_sessione_e_modalita(albero):
    r, d = albero
    assert nomi(r.search_bids(d.ca, "collection", subject="01", session="02")) == ["sub-01_ses-02_T1w.nii.gz"]
    assert nomi(r.search_bids(d.ca, "collection", modality="FLAIR")) == ["sub-01_ses-01_FLAIR.nii.gz"]
    assert len(r.search_bids(d.ca, "collection", session="01", modality="T1w")) == 4  # 01, 02, 03 piu' sub-ALICE7_ses-01_T1w (ia, nella stessa cartella)


def test_search_scende_nelle_sottocartelle_e_restituisce_id(albero):
    r, d = albero
    hit = r.search_bids(d.ca, "collection", subject="03")
    assert len(hit) == 1 and hit[0]["bids"] == BidsInfo("03", "01", "T1w") and hit[0]["item_id"]


def test_search_nessun_risultato_e_nomi_non_bids_esclusi(albero):
    r, d = albero
    assert r.search_bids(d.ca, "collection", subject="99") == []
    assert "note.txt" not in nomi(r.search_bids(d.ca, "collection"))


def test_search_non_esce_dai_permessi(albero):
    r, d = albero
    with pytest.raises(PermessoNegato):
        r.search_bids(d.cb, "collection", subject="01")


# --- download con cache ----------------------------------------------------
def test_download_cache_per_id_e_hit(dati):
    g, d, alice, _ = dati
    p = alice.download_item_file(d.ia)
    fid = g.items[d.ia]["files"][0]["_id"]
    assert p.read_bytes() == b"AAAA" and p.name.startswith(fid)
    assert "ALICE7" not in str(p) and "sub-" not in str(p)
    assert p.name.endswith(".nii.gz")
    n = g.count(r"/download$")
    assert alice.download_item_file(d.ia) == p and g.count(r"/download$") == n  # hit: nessuna nuova richiesta



def test_download_rispetta_il_limite_in_byte(girder, due_utenti, tmp_path):
    d = due_utenti
    ids = [girder.add_item(d.fa, f"f{i}.nii.gz", b"z" * 400) for i in range(4)]
    r = repo_di(girder, d.alice, tmp_path, max_bytes=1000)
    for i in ids:
        r.download_item_file(i)
    assert r._cache.total_bytes() <= 1000


def test_download_negato_non_lascia_file(dati):
    _, d, _, bob = dati
    with pytest.raises(PermessoNegato):
        bob.download_item_file(d.ia)
    assert bob._cache.total_bytes() == 0


def test_close_e_logout_cancellano_la_cache(dati, tmp_path):
    g, d, alice, bob = dati
    alice.download_item_file(d.ia); bob.download_item_file(d.ib)
    tok = alice._gc.token
    alice.logout()
    assert not (tmp_path / "s").exists() and tok not in g.tokens           # revocato su Girder
    bob.close()
    assert not (tmp_path / "b").exists() and g.tokens                         # close non revoca


# --- account: utenti, gruppi, ACL --------------------------------------------
def test_users_groups_senza_email(dati):
    g, d, alice, _ = dati
    g.add_group("radiologi", [d.alice])
    us = alice.users().items
    assert {u["login"] for u in us} == {"alice", "bob"} and all("email" not in u and "password" not in u for u in us)
    gr = alice.groups().items
    assert [x["name"] for x in gr] == ["radiologi"]
    assert [m["login"] for m in alice.group_members(gr[0]["id"]).items] == ["alice"]


def test_acl_lettura_e_modifica_se_girder_lo_permette(dati):
    g, d, alice, bob = dati
    acl = alice.get_access("folder", d.fa)
    assert [u["login"] for u in acl["users"]] == ["alice"]
    alice.set_access("folder", d.fa, {"users": [{"id": d.alice, "level": ADMIN}, {"id": d.bob, "level": READ}], "groups": []}, public=False)
    assert g.folders[d.fa]["access"][d.bob] == READ
    assert len(bob.items(d.fa).items) == 1


def test_acl_collection_e_public(dati):
    g, d, alice, _ = dati
    alice.set_access("collection", d.ca, {"users": [{"id": d.alice, "level": ADMIN}], "groups": []}, public=True)
    assert g.collections[d.ca]["public"] is True


def test_acl_modifica_negata_propaga_permesso_negato(dati):
    g, d, _, bob = dati
    g.folders[d.fa]["access"][d.bob] = READ          # bob ha solo READ
    with pytest.raises(PermessoNegato):
        bob.set_access("folder", d.fa, {"users": [{"id": d.bob, "level": ADMIN}], "groups": []})
    with pytest.raises(PermessoNegato):
        bob.get_access("folder", d.fa)
    assert g.folders[d.fa]["access"][d.bob] == READ


def test_acl_kind_non_valido(dati):
    from diadema_trame.data.errors import NonTrovato
    with pytest.raises(NonTrovato):
        dati[2].get_access("item", dati[1].ia)


def test_search_con_tetto_sui_nodi(albero):
    from diadema_trame.data.errors import RicercaTroppoAmpia
    r, d = albero
    with pytest.raises(RicercaTroppoAmpia):
        r.search_bids(d.ca, "collection", subject="01", max_nodi=2)
