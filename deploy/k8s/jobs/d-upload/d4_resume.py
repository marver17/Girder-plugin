"""D4: upload di 5 soggetti di ds004199-a2 interrotto a meta' (SIGKILL del client) e ripreso. Destinazione: una
cartella privata "test-d4" del ricercatore, cancellata alla fine. Solo ID e conteggi. Rifiuta di partire se "test-d4" (o lo staging "d4-resume") esiste gia';
esce 1 se l'interruzione non e' avvenuta a meta' o la ripresa lascia doppioni o differenze."""
import json
import multiprocessing
import os
import signal
import sys
import time
from pathlib import Path

DATASET = "/collection/OpenNeuro/ds004199-a2"
LOCAL = Path("/tmp/d4-local")


def connect():
    import girder_bids
    import girder_client
    url = os.environ["GIRDER_API_URL"]
    token = girder_client.GirderClient(apiUrl=url).post(
        "api_key/token", data={"key": os.environ["GIRDER_API_KEY"].strip()})["authToken"]["token"]
    return girder_bids.connect(url, token=token)


def files(gc, folder, prefix=""):
    """[(percorso, dimensione)] di tutti i file sotto la cartella."""
    out = []
    for item in gc.listItem(folder):
        out += [(prefix + f["name"], f["size"]) for f in gc.listFile(item["_id"])]
    for sub in gc.listFolder(folder, parentFolderType="folder"):
        out += files(gc, sub["_id"], f"{prefix}{sub['name']}/")
    return out


def mirror(gc, folder, dest):
    """Scarica la cartella file per file (un item con NIfTI e sidecar diventerebbe una sottocartella)."""
    dest.mkdir(parents=True, exist_ok=True)
    for item in gc.listItem(folder):
        for f in gc.listFile(item["_id"]):
            gc.downloadFile(f["_id"], str(dest / f["name"]))
    for sub in gc.listFolder(folder, parentFolderType="folder"):
        mirror(gc, sub["_id"], dest / sub["name"])


def fetch(gc, folder, dest, subjects=5):
    """Scarica i file di primo livello e i primi `subjects` soggetti."""
    dest.mkdir(parents=True, exist_ok=True)
    chosen = sorted((s for s in gc.listFolder(folder, parentFolderType="folder") if s["name"].startswith("sub-")),
                    key=lambda s: s["name"])[:subjects]
    for item in gc.listItem(folder):
        for f in gc.listFile(item["_id"]):
            gc.downloadFile(f["_id"], str(dest / f["name"]))
    for s in chosen:
        mirror(gc, s["_id"], dest / s["name"])


def upload(destination, stop_after):
    """Carica e si uccide da solo (SIGKILL) dopo `stop_after` file: interruzione a meta' ripetibile."""
    h = connect()
    send, done = h.gc.uploadFileToFolder, []

    def counted(*args, **kwargs):
        if len(done) >= stop_after:
            os.kill(os.getpid(), signal.SIGKILL)
        done.append(send(*args, **kwargs))
        return done[-1]

    h.gc.uploadFileToFolder = counted
    h.upload(LOCAL, destination, name="d4-resume", validate=False, verbose=False)


def staging_of(gc, me):
    root = next(iter(gc.listFolder(me, parentFolderType="user", name="BIDS staging")), None)
    return root and next(iter(gc.listFolder(root["_id"], parentFolderType="folder", name="d4-resume")), None)


def verdict(local, staged, exitcode, duplicates, identical):
    return exitcode == -signal.SIGKILL and 0 < staged < local and duplicates == 0 and identical


def selftest():
    assert verdict(10, 4, -9, 0, True)
    assert not verdict(10, 10, -9, 0, True) and not verdict(10, 4, 0, 0, True)
    assert not verdict(10, 4, -9, 1, True) and not verdict(10, 4, -9, 0, False)
    print("selftest ok")


def main():
    h = connect()
    gc = h.gc
    fetch(gc, h.dataset(DATASET).id, LOCAL)
    wanted = sorted((p.relative_to(LOCAL).as_posix(), p.stat().st_size) for p in LOCAL.rglob("*") if p.is_file())
    me = gc.get("user/me")["_id"]
    # le cartelle di prova si cancellano alla fine: se ci sono gia' non e' detto che siano di questo test
    if next(iter(gc.listFolder(me, parentFolderType="user", name="test-d4")), None) or staging_of(gc, me):
        raise SystemExit("test-d4 or BIDS staging/d4-resume already exists: delete it by hand, then run again")
    dest = gc.createFolder(me, "test-d4", parentType="user", public=False)["_id"]
    try:
        first = multiprocessing.Process(target=upload, args=(dest, len(wanted) // 2))
        first.start()
        first.join()
        staging = staging_of(gc, me)
        sent = files(gc, staging["_id"])
        t0 = time.time()
        published = h.upload(LOCAL, dest, name="d4-resume", validate=False, verbose=False)
        got = sorted(files(gc, published.id))
        duplicates = len(got) - len({p for p, _ in got})
        ok = verdict(len(wanted), len(sent), first.exitcode, duplicates, got == wanted)
        print(json.dumps({"test": "D4", "local_files": len(wanted), "staged_at_kill": len(sent),
                          "client_exit": first.exitcode, "resume_s": round(time.time() - t0, 1),
                          "final_files": len(got), "duplicates": duplicates,
                          "identical_names_and_sizes": got == wanted, "ok": ok}))
    finally:
        if left := staging_of(gc, me):  # resta solo se la ripresa non ha pubblicato
            gc.delete(f"folder/{left['_id']}")
        gc.delete(f"folder/{dest}")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    selftest() if "--selftest" in sys.argv else main()
