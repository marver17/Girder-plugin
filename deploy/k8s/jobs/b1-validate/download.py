"""B1/B2: controlla i dataset_description.json e scarica in /data le derivatives di ds004199
(VARIANTS: `<variante>` di MRIQC, cartella derivatives/mriqc-<variante>, oppure `<tool>:<variante>`) col client girder_bids. Stampa solo id, numeri e nomi di primo livello (mai sub-/ses-)."""
import collections
import json
import os
import re
import sys
import time
from pathlib import Path

DATASET = "/collection/OpenNeuro/ds004199-a2"
MAX_BYTES = 14_000_000_000  # sotto il sizeLimit dell'emptyDir (16Gi)


def mask(text):
    return re.sub(r"(sub|ses)-[A-Za-z0-9]+", r"\1-XXX", str(text))


def split(entry):
    tool, _, variant = entry.rpartition(":")
    return tool or "mriqc", variant


def connect():
    import girder_bids
    import girder_client
    url = os.environ["GIRDER_API_URL"]
    # la chiave nel corpo, non nella query
    token = girder_client.GirderClient(apiUrl=url).post(
        "api_key/token", data={"key": os.environ["GIRDER_API_KEY"].strip()})["authToken"]["token"]
    return girder_bids.connect(url, token=token)


def child(gc, folder, name):
    return next(iter(gc.listFolder(folder, parentFolderType="folder", name=name)), None)


def size(gc, folder):
    total = files = 0
    for item in gc.listItem(folder):
        total, files = total + item["size"], files + 1
    for sub in gc.listFolder(folder, parentFolderType="folder"):
        b, n = size(gc, sub["_id"])
        total, files = total + b, files + n
    return total, files


def description(gc, folder):
    item = next(iter(gc.listItem(folder, name="dataset_description.json")), None)
    if not item:
        return None
    f = next(iter(gc.listFile(item["_id"])))
    path = Path(os.environ["HOME"]) / f["_id"]
    gc.downloadFile(f["_id"], str(path))
    return json.loads(path.read_text())


def main():
    h = connect()
    gc = h.gc
    root = h.dataset(DATASET)
    derivatives = child(gc, root.id, "derivatives")
    print(f"dataset {root.id}; root description:", json.dumps(
        {k: v for k, v in description(gc, root.id).items() if k in ("Name", "BIDSVersion", "DatasetType")}))
    print("derivatives:", [f["name"] for f in gc.listFolder(derivatives["_id"], parentFolderType="folder")])
    todo, expected = [], 0
    for entry in os.environ["VARIANTS"].split():
        tool, variant = split(entry)
        folder = child(gc, derivatives["_id"], f"{tool}-{variant}")
        if not folder:
            print(f"{tool}-{variant}: not found, skipped")
            continue
        b, n = size(gc, folder["_id"])
        expected += b
        print(f"{tool}-{variant}: folder {folder['_id']}, parentId {folder['parentId']}, {n} items, {b} bytes")
        print(f"{tool}-{variant} dataset_description.json:", mask(json.dumps(description(gc, folder["_id"]))))
        todo.append((tool, variant))
    if expected > MAX_BYTES:
        raise SystemExit(f"{expected} bytes: more than {MAX_BYTES}, not downloaded")
    for tool, variant in todo:
        t0 = time.time()
        done = root.download_derivatives(tool, f"/data/{tool}-{variant}", variant=variant)
        seconds = time.time() - t0
        total = sum(p.stat().st_size for p in done)
        # B2: la versione nella descrizione contro quella registrata job per job
        versions = collections.Counter(str(json.loads(p.read_text()).get("toolVersion"))
                                       for p in Path(f"/data/{tool}-{variant}/logs").glob("*_provenance.json"))
        print(f"{tool}-{variant} provenance toolVersion:", dict(versions))
        print(f"{tool}-{variant}: downloaded {len(done)} files, {total} bytes in {seconds:.0f} s "
              f"({total / seconds / 1e6:.1f} MB/s)", flush=True)


def selftest():
    assert mask("/sub-00001/ses-a1/x_sub-02") == "/sub-XXX/ses-XXX/x_sub-XXX"
    assert split("c2all") == ("mriqc", "c2all") and split("fs-synthseg:a3syn") == ("fs-synthseg", "a3syn")
    print("selftest ok")


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        selftest()
    else:
        try:
            main()
        except Exception as e:  # il traceback potrebbe contenere percorsi con etichette
            raise SystemExit(f"{type(e).__name__}: {mask(e)}")
