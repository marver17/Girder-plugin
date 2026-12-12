"""Spike TS, prove su B (girder_client). Variabili: GIRDER_API, TS_ALICE_*, TS_BOB_*, TS_IDS (json)."""
import json, os, tempfile, time
from pathlib import Path

import numpy as np, nibabel as nib, psutil

import girder_repo as g

API = os.environ.get("GIRDER_API", "http://girder-dev:8080/api/v1")
ids = json.load(open(os.environ["TS_IDS"]))
R = {}
def ok(k, v, note=""):
    R[k] = (v, note); print(("OK  " if v else "FAIL"), k, note, flush=True)

rss = lambda: psutil.Process().memory_info().rss / 2**20
rss0 = rss()

# 1. login
ta, ea = g.login(API, os.environ["TS_ALICE_LOGIN"], os.environ["TS_ALICE_PASSWORD"])
tb, _ = g.login(API, os.environ["TS_BOB_LOGIN"], os.environ["TS_BOB_PASSWORD"])
ok("1a login utente/password", bool(ta) and ta != tb, f"scadenza={ea[:10]}")
try: g.login(API, os.environ["TS_ALICE_LOGIN"], "sbagliata"); ok("1a' password errata rifiutata", False)
except g.PermessoNegato: ok("1a' password errata rifiutata", True)
with tempfile.TemporaryDirectory() as root:
    A = g.GirderRepo(API, ta, Path(root)); Bo = g.GirderRepo(API, tb, Path(root))
    ok("1b login con token esistente (me)", A.me()["login"] == "ts-spike-alice")
    try: g.GirderRepo(API, "tokeninesistente").me(); ok("1c token inesistente -> SessioneScaduta", False)
    except g.SessioneScaduta: ok("1c token inesistente -> SessioneScaduta", True)
    # scadenza: provata a mano con core.cookie_lifetime=0.0001 giorni (/user/me -> 200 null dopo la scadenza, gestito come 1c)
    t3, _ = g.login(API, os.environ["TS_ALICE_LOGIN"], os.environ["TS_ALICE_PASSWORD"]); r3 = g.GirderRepo(API, t3, Path(root)); r3.me()
    r3.logout()
    try: g.GirderRepo(API, t3, Path(root)).me(); ok("1e logout revoca il token", False)
    except g.SessioneScaduta: ok("1e logout revoca il token", True)
    ok("1f logout non tocca le altre sessioni", A.me()["login"] == "ts-spike-alice")

    # 2. navigazione + paginazione
    cs = A.collections(); c = [x for x in cs.items if x["name"] == "ts-spike-coll"]
    ok("2a alice vede la collection", len(c) == 1)
    fs = A.folders(ids["coll"], "collection"); ok("2b alice: cartelle sub-01, sub-02", sorted(f["name"] for f in fs.items) == ["sub-01", "sub-02"])
    p1 = A.items(ids["anat_sub02"], limit=10); p2 = A.items(ids["anat_sub02"], limit=10, offset=10); p3 = A.items(ids["anat_sub02"], limit=100, offset=20)
    n = [len(p.items) for p in (p1, p2, p3)]
    ok("2c0 totale da Girder-Total-Count", p1.totale == len(A.items(ids["anat_sub02"], limit=500).items), str(p1.totale))
    ok("2c paginazione 10/10/resto, nessun duplicato", n[:2] == [10, 10] and n[2] >= 5 and p1.ha_altri and p2.ha_altri and not p3.ha_altri and len({i["_id"] for p in (p1,p2,p3) for i in p.items}) == sum(n),
       f"{n}; id unici={len({i['_id'] for p in (p1,p2,p3) for i in p.items})}")
    it0 = next(i for i in p1.items if i["name"].startswith("sub-02_")); files = A.item_files(it0["_id"]); ok("2d item -> file", len(files) == 1 and files[0]["name"].endswith(".nii.gz"))

    # 3. ricerca e metadati
    s = A.search("sub-02", types=("item",), mode="prefix"); ok("3a resource/search prefisso sul nome", len(s["item"]) >= 25, f"{len(s['item'])} item")
    s = A.search("marker", types=("item",)); ok("3b resource/search NON trova valori di metadato (limite noto)", len(s["item"]) == 0, f"{len(s['item'])} item")
    it = A.item(it0["_id"]); ok("3c lettura metadati item", it["meta"]["bids"]["modality"] == "T1w")
    A.set_metadata(it["_id"], {"ts_note": "x"}); ok("3d scrittura metadati", A.item(it["_id"])["meta"]["ts_note"] == "x")

    src = Path(root) / "up.nii.gz"; nib.save(nib.Nifti1Image(np.ones((6, 6, 6), "float32"), np.eye(4)), src)
    # 5. isolamento utenti
    sb = Bo.folders(ids["coll"], "collection"); ok("5a bob vede solo sub-02", [f["name"] for f in sb.items] == ["sub-02"])
    try: Bo.items(ids["anat_sub01"]); ok("5b bob su cartella negata -> errore", False)
    except g.GirderError as e: ok("5b bob su cartella negata -> errore", True, type(e).__name__)
    try: Bo.item(A.items(ids["anat_sub01"]).items[0]["_id"]); ok("5c bob su item negato -> errore", False)
    except g.GirderError as e: ok("5c bob su item negato -> errore", True, type(e).__name__)
    sb = Bo.search("ts-secret", types=("item", "folder")); sb2 = Bo.search("sub-01", types=("item", "folder"), mode="prefix")
    ok("5d ricerca di bob non rivela sub-01", not sb2["item"] and all(f["name"] != "sub-01" for f in sb2["folder"]))
    try: Bo.upload_nifti(ids["anat_sub02"], Path(root) / "up.nii.gz", "x.nii.gz"); ok("5e upload bob (solo READ) -> rifiutato", False)
    except g.GirderError as e: ok("5e upload bob (solo READ) -> rifiutato", True, type(e).__name__)

    # 4. upload + download con cache
    src = Path(root) / "up.nii.gz"; nib.save(nib.Nifti1Image(np.ones((6, 6, 6), "float32"), np.eye(4)), src)
    before = len(A.items(ids["anat_sub02"], limit=100).items)
    nid = A.upload_nifti(ids["anat_sub02"], src, "ts-spike-upload_T1w.nii.gz", {"provenance": {"source": "spike"}})
    after = len(A.items(ids["anat_sub02"], limit=100).items)
    ok("4a upload NIfTI come nuovo item", after == before + 1)
    nid2 = A.upload_nifti(ids["anat_sub02"], src, "ts-spike-upload_T1w.nii.gz")
    ok("4b stesso nome -> nuovo item, nessuna sovrascrittura", nid2 != nid)
    bad = Path(root) / "bad.nii.gz"; bad.write_bytes(b"non un nifti")
    try: A.upload_nifti(ids["anat_sub02"], bad, "bad.nii.gz"); ok("4c file non NIfTI rifiutato", False)
    except g.FileNonValido: ok("4c file non NIfTI rifiutato", True)
    t0 = time.time(); d1 = A.download_item_file(nid); t1 = time.time() - t0
    t0 = time.time(); d2 = A.download_item_file(nid); t2 = time.time() - t0
    ok("4d download + cache hit", d1 == d2 and nib.load(str(d1)).shape == (6, 6, 6), f"miss {t1*1000:.0f} ms, hit {t2*1000:.0f} ms")
    ok("4e file in cache nominato per ID, non per nome", "ts-spike" not in str(d1))
    ok("5f cache separata per sessione", not (A._cache == Bo._cache) and not list(Bo._cache.rglob("data")))
    try: Bo.download_item_file(A.items(ids["anat_sub01"]).items[0]["_id"]); ok("5g bob non scarica da sub-01", False)
    except g.GirderError: ok("5g bob non scarica da sub-01", True)
    Bo.download_item_file(nid); ok("5h bob (READ su sub-02) scarica nella PROPRIA cache", len(list(Bo._cache.rglob("data*"))) == 1 and A._cache != Bo._cache)
    A.close(); ok("4f close() cancella la cache", not A._cache.exists())

    # memoria per sessione
    import tracemalloc; tracemalloc.start(); base = rss(); tm0 = tracemalloc.get_traced_memory()[0]; sess = []
    for _ in range(200):
        t, _ = g.login(API, os.environ["TS_BOB_LOGIN"], os.environ["TS_BOB_PASSWORD"]); r = g.GirderRepo(API, t, Path(root)); r.collections(); sess.append(r)
    per = (rss() - base) / 200; print(f"MEM python heap per sessione {(tracemalloc.get_traced_memory()[0]-tm0)/200/1024:.1f} KiB")
    for r in sess: r.logout()
    print(f"MEM RSS processo vuoto {rss0:.0f} MiB; per sessione ~{per:.2f} MiB (200 sessioni)")
    # pulizia upload di prova
    Rb = g.GirderRepo(API, ta, Path(root)); Rb.close()
print(json.dumps({k: v[0] for k, v in R.items()}).count("false"), "FAIL")
