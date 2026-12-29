"""D2 e D3 su ds004199-a2: stato della validazione automatica; indice di bids_import contro participants.tsv
(scaricato da Girder), colonne e conteggi per categoria. Stampa solo numeri, codici e nomi di colonna. Esce 1 se la validazione non e' "completed" o
l'indice non coincide con participants.tsv."""
import collections
import csv
import json
import os
import sys
import time

DATASET = "/collection/OpenNeuro/ds004199-a2"


def connect():
    import girder_bids
    import girder_client
    url = os.environ["GIRDER_API_URL"]
    token = girder_client.GirderClient(apiUrl=url).post(
        "api_key/token", data={"key": os.environ["GIRDER_API_KEY"].strip()})["authToken"]["token"]
    return girder_bids.connect(url, token=token)


def verdict(validation, folders, rows, indexed, columns, indexed_columns, different):
    return (validation == "completed" and folders == rows == indexed and columns == indexed_columns
            and not different)


def main():
    h = connect()
    gc = h.gc
    root = h.dataset(DATASET)
    state = gc.get(f"bids_import/dataset/{root.id}/validation")
    print(json.dumps({"test": "D2", "state": {k: v for k, v in state.items() if k not in ("log", "userId")}}), flush=True)

    t0 = time.time()
    index = gc.post(f"bids_import/dataset/{root.id}/index")
    elapsed = round(time.time() - t0, 2)
    item = next(iter(gc.listItem(root.id, name="participants.tsv")))
    f = next(iter(gc.listFile(item["_id"])))
    text = b"".join(gc.downloadFileAsIterator(f["_id"])).decode("utf-8-sig")
    rows = list(csv.reader(text.splitlines(), delimiter="\t", quoting=csv.QUOTE_NONE))
    header, body = rows[0], [r for r in rows[1:] if any(r)]
    subjects = sum(1 for s in gc.listFolder(root.id, parentFolderType="folder") if s["name"].startswith("sub-"))
    part = index["participants"]
    different = []
    for i, col in enumerate(part["columns"]):
        if col["name"] != header[i]:
            different.append(f"name:{header[i]}")
        elif col.get("kind") == "categorical":
            expected = collections.Counter(r[i].strip() for r in body if r[i].strip() not in ("", "n/a"))
            if col.get("counts") != dict(expected):
                different.append(f"counts:{header[i]}")
    print(json.dumps({"test": "D3", "subject_folders": subjects, "rows": len(body), "indexed_count": part["count"],
                      "columns": len(header), "indexed_columns": len(part["columns"]), "different": different,
                      "kinds": collections.Counter(c.get("kind") for c in part["columns"]), "index_s": elapsed}))
    ok = verdict(state.get("status"), subjects, len(body), part["count"], len(header), len(part["columns"]), different)
    sys.exit(0 if ok else 1)


def selftest():
    assert verdict("completed", 2, 2, 2, 3, 3, [])
    assert not verdict("error", 2, 2, 2, 3, 3, []) and not verdict("completed", 2, 2, 1, 3, 3, [])
    assert not verdict("completed", 2, 2, 2, 3, 3, ["counts:sex"])
    print("selftest ok")


if __name__ == "__main__":
    selftest() if "--selftest" in sys.argv else main()
