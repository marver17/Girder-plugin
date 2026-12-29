"""D5: quattro difetti seminati in una copia di 5 soggetti di ds004199-a2, in uno staging mai pubblicato: senza
dataset_description (controllo di struttura), poi nome errato, gzip troncato e JSON rotto (bids-validator). Lo
staging si cancella alla fine. Le etichette sub- sono mascherate.
Rifiuta di partire se "test-d5" esiste gia'; esce 1 se non trova 4 difetti su 4."""
import json
import os
import re
import sys
import time
from pathlib import Path

DATASET = "/collection/OpenNeuro/ds004199-a2"
LOCAL = Path("/tmp/d5-local")


def mask(text):
    return re.sub(r"(sub|ses)-[A-Za-z0-9]+", r"\1-XXX", str(text))


def connect():
    import girder_bids
    import girder_client
    url = os.environ["GIRDER_API_URL"]
    token = girder_client.GirderClient(apiUrl=url).post(
        "api_key/token", data={"key": os.environ["GIRDER_API_KEY"].strip()})["authToken"]["token"]
    return girder_bids.connect(url, token=token)


def seed(root):
    """Semina nome errato, gzip troncato e JSON rotto in tre soggetti diversi. Ritorna i tre percorsi relativi."""
    subjects = sorted(p for p in root.glob("sub-*") if p.is_dir())
    named = sorted(subjects[0].glob("anat/*T1w.nii.gz"))[0]
    wrong = named.with_name(named.name.replace("_T1w", "_T1wrong"))
    named.rename(wrong)
    cut = sorted(subjects[1].glob("anat/*.nii.gz"))[0]
    cut.write_bytes(cut.read_bytes()[: cut.stat().st_size // 2])
    broken = sorted(subjects[2].glob("anat/*.json"))[0]
    broken.write_text('{"RepetitionTime": ')
    return {"bad_name": wrong, "truncated_gzip": cut, "broken_json": broken}


def mirror(gc, folder, dest):
    """Scarica la cartella file per file (un item con NIfTI e sidecar diventerebbe una sottocartella)."""
    dest.mkdir(parents=True, exist_ok=True)
    for item in gc.listItem(folder):
        for f in gc.listFile(item["_id"]):
            gc.downloadFile(f["_id"], str(dest / f["name"]))
    for sub in gc.listFolder(folder, parentFolderType="folder"):
        mirror(gc, sub["_id"], dest / sub["name"])


def verdict(without_description, status, found):
    """4 difetti: la descrizione mancante (controllo di struttura) e i tre file nel rapporto del validatore."""
    return ("MISSING_DATASET_DESCRIPTION" in without_description and status == "completed"
            and len(found) == 3 and all(found.values()))


def selftest():
    missing, found = ["MISSING_DATASET_DESCRIPTION"], dict.fromkeys("abc", True)
    assert verdict(missing, "completed", found)
    assert not verdict([], "completed", found) and not verdict(missing, "error", found)
    assert not verdict(missing, "completed", {**found, "a": False}) and not verdict(missing, "completed", {})
    print("selftest ok")


def main():
    h = connect()
    gc = h.gc
    root = h.dataset(DATASET)
    LOCAL.mkdir()
    for item in gc.listItem(root.id):
        for f in gc.listFile(item["_id"]):
            gc.downloadFile(f["_id"], str(LOCAL / f["name"]))
    for s in sorted((s for s in gc.listFolder(root.id, parentFolderType="folder") if s["name"].startswith("sub-")),
                    key=lambda s: s["name"])[:5]:
        mirror(gc, s["_id"], LOCAL / s["name"])
    seeded = {k: v.relative_to(LOCAL).as_posix() for k, v in seed(LOCAL).items()}
    me = gc.get("user/me")["_id"]
    if next(iter(gc.listFolder(me, parentFolderType="user", name="test-d5")), None):
        raise SystemExit("test-d5 already exists: check it and delete it by hand, then run again")
    dest = gc.createFolder(me, "test-d5", parentType="user", public=False)["_id"]
    staging, found = None, {}
    try:
        staging = gc.post("bids_import/staging", parameters={
            "name": "d5-defects", "destinationType": "folder", "destinationId": dest})["_id"]
        folders = {(): staging}

        def folder(parts):
            if parts not in folders:
                folders[parts] = gc.loadOrCreateFolder(parts[-1], folder(parts[:-1]), "folder")["_id"]
            return folders[parts]

        description = LOCAL / "dataset_description.json"
        for path in sorted(p for p in LOCAL.rglob("*") if p.is_file() and p != description):
            relative = path.relative_to(LOCAL)
            gc.uploadFileToFolder(folder(relative.parts[:-1]), str(path), filename=relative.name)
        codes = [w["code"] for w in gc.get(f"bids_import/staging/{staging}/check")["warnings"]]
        without = sorted(set(codes))
        print(json.dumps({"test": "D5", "without_description": without}), flush=True)
        gc.uploadFileToFolder(staging, str(description))
        warnings = gc.get(f"bids_import/staging/{staging}/check")["warnings"]
        for w in warnings:
            print("structure", w["code"], mask(w.get("path", "")))
        job = gc.post(f"bids_import/dataset/{staging}/validate")["job_id"]
        t0 = time.time()
        while gc.get(f"job/{job}")["status"] not in (3, 4, 5):
            time.sleep(10)
        state = gc.get(f"bids_import/dataset/{staging}/validation")
        derivatives = next(iter(gc.listFolder(staging, parentFolderType="folder", name="derivatives")), None)
        print(json.dumps({"test": "D5", "validation_status": state.get("status"), "seconds": round(time.time() - t0),
                          "summary": {k: v for k, v in (state.get("results") or {}).items()}}), flush=True)
        if derivatives:
            out = Path("/tmp/d5-report")
            gc.downloadFolderRecursive(derivatives["_id"], str(out))
            report = "\n".join(p.read_text(errors="replace") for p in out.rglob("*") if p.is_file())
            found = {name: rel.split("/")[-1] in report for name, rel in seeded.items()}
            print(json.dumps({"test": "D5", "seeded_file_in_report": found}))
            for p in out.rglob("*.json"):
                try:
                    issues = json.loads(p.read_text())["issues"]["issues"]
                except (KeyError, TypeError, ValueError):
                    continue
                for name, rel in seeded.items():
                    codes = sorted({i.get("code") for i in issues if rel.split("/")[-1] in (i.get("location") or "")})
                    print(json.dumps({"test": "D5", "defect": name, "codes": codes}))
    finally:
        if staging:
            gc.delete(f"folder/{staging}")
        gc.delete(f"folder/{dest}")
    ok = verdict(without, state.get("status"), found)
    print(json.dumps({"test": "D5", "ok": ok}))
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    try:
        selftest() if "--selftest" in sys.argv else main()
    except Exception as e:  # messaggi e traceback possono contenere percorsi con etichette
        raise SystemExit(f"{type(e).__name__}: {mask(e)}")
