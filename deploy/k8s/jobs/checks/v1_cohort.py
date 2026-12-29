"""V1 (parte automatica, dopo C2): la ricerca per coorte conta le stesse immagini dei file del dataset, per suffisso e
per stato di MRIQC, e l'export CSV ha le stesse righe con soggetti presenti in participants.tsv. Solo conteggi. Esce 1 se i conteggi non tornano."""
import collections
import csv
import io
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


def verdict(expected, totals, export_rows, unknown):
    """La coorte conta gli stessi file per suffisso; l'export ha le righe delle T1w, tutte di soggetti noti."""
    return (bool(expected.get("T1w")) and all(totals.get(s) == n for s, n in expected.items())
            and export_rows == expected["T1w"] and unknown == 0)


def main():
    h = connect()
    gc = h.gc
    root = h.dataset(DATASET)

    # conteggio indipendente dalla coorte: i NIfTI nelle cartelle di datatype dei soggetti
    expected = collections.Counter()
    for subject in gc.listFolder(root.id, parentFolderType="folder"):
        if not subject["name"].startswith("sub-"):
            continue
        for datatype in gc.listFolder(subject["_id"], parentFolderType="folder"):
            for item in gc.listItem(datatype["_id"]):
                if item["name"].endswith(".nii.gz"):
                    expected[item["name"][:-7].rsplit("_", 1)[-1]] += 1

    out = {"test": "V1", "files_by_suffix": expected}
    for suffix in expected:
        t0 = time.time()
        found = gc.get("bids_hive/cohort", parameters={"rootId": root.id, "suffix": suffix, "limit": 1})
        out[suffix] = {"cohort_total": found["total"], "seconds": round(time.time() - t0, 2)}
    t1 = gc.get("bids_hive/cohort", parameters={"rootId": root.id, "suffix": "T1w", "limit": 500})
    out["T1w"]["status_mriqc"] = collections.Counter(r["status_mriqc"] for r in t1["rows"])
    out["T1w"]["rows_with_iqm"] = sum(any(k.startswith("mriqc_") and v is not None for k, v in r.items())
                                      for r in t1["rows"])
    text = gc.get("bids_hive/cohort/export", parameters={"rootId": root.id, "suffix": "T1w"},
                  jsonResp=False).text
    rows = list(csv.DictReader(io.StringIO(text)))
    item = next(iter(gc.listItem(root.id, name="participants.tsv")))
    f = next(iter(gc.listFile(item["_id"])))
    tsv = b"".join(gc.downloadFileAsIterator(f["_id"])).decode("utf-8-sig")
    known = {r["participant_id"] for r in csv.DictReader(io.StringIO(tsv), delimiter="\t")}
    out["export"] = {"rows": len(rows), "subjects_not_in_participants": sum(r["sub"] not in known for r in rows)}
    print(json.dumps(out))
    ok = verdict(expected, {s: out[s]["cohort_total"] for s in expected}, len(rows),
                 out["export"]["subjects_not_in_participants"])
    sys.exit(0 if ok else 1)


def selftest():
    assert verdict({"T1w": 2}, {"T1w": 2}, 2, 0)
    assert not verdict({"T1w": 2}, {"T1w": 1}, 2, 0) and not verdict({"T1w": 2}, {"T1w": 2}, 2, 1)
    assert not verdict({}, {}, 0, 0)
    print("selftest ok")


if __name__ == "__main__":
    selftest() if "--selftest" in sys.argv else main()
