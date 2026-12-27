#!/usr/bin/env python3
"""Verifica d'integrita' di un dataset caricato: elenco S3 di OpenNeuro contro l'albero Girder. Sola lettura.

Confronta percorsi e dimensioni di tutti i file, poi riscarica SAMPLE file scelti con seme fisso e ne
confronta l'MD5 con l'ETag (solo se non multipart: senza "-"). Nei log solo conteggi e ID Girder.
`python3 d1_verify.py --selftest` prova il confronto senza rete.
"""
import hashlib
import os
import random
import re
import socket
import sys
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

import openneuro_import as oi


def list_etags(dataset):
    """{percorso: (dimensione, etag)} degli stessi file che l'import seleziona."""
    out, token = [], None
    while True:
        query = {"list-type": "2", "prefix": f"{dataset}/"}
        if token:
            query["continuation-token"] = token
        url = f"{oi.BUCKET}?{urllib.parse.urlencode(query)}"
        root = ET.fromstring(oi.retry(lambda: urllib.request.urlopen(url, timeout=60).read()))
        for o in root.iter(f"{oi._NS}Contents"):
            out.append((o.findtext(f"{oi._NS}Key")[len(dataset) + 1:], int(o.findtext(f"{oi._NS}Size")),
                        o.findtext(f"{oi._NS}ETag").strip('"')))
        token = root.findtext(f"{oi._NS}NextContinuationToken")
        if not token:
            return {path: (size, etag) for path, size, etag in oi.select(out)[0]}


def girder_tree(gc, folder_id, prefix=""):
    """(percorso, dimensione, id del file) di tutti i file sotto la cartella."""
    for folder in gc.listFolder(folder_id):
        yield from girder_tree(gc, folder["_id"], f"{prefix}{folder['name']}/")
    for item in gc.listItem(folder_id):
        for f in gc.listFile(item["_id"]):
            yield f"{prefix}{f['name']}", f["size"], f["_id"]


def compare(s3, files):
    """(mancanti, in piu' [id], dimensioni diverse [id], {percorso: id} presenti in entrambi)."""
    found, extra, wrong = {}, [], []
    for path, size, file_id in files:
        if path not in s3 or path in found:  # un doppione dello stesso percorso e' "in piu'"
            extra.append(file_id)
            continue
        found[path] = file_id
        if size != s3[path][0]:
            wrong.append(file_id)
    return len(set(s3) - set(found)), extra, wrong, found


def main():
    import girder_client

    socket.setdefaulttimeout(60)
    dataset = os.environ.get("DATASET") or "ds004199"
    name = os.environ.get("DATASET_NAME") or dataset
    if not re.fullmatch(r"ds\d{6}", dataset):
        raise SystemExit("Invalid DATASET")
    seed, sample = int(os.environ.get("SEED") or 20261226), int(os.environ.get("SAMPLE") or 20)
    gc = girder_client.GirderClient(apiUrl=os.environ["GIRDER_API_URL"])
    # chiave nel corpo, come nel Job di import
    gc.setToken(gc.post("api_key/token", data={"key": os.environ["GIRDER_API_KEY"].strip()})["authToken"]["token"])
    destination = os.environ.get("DESTINATION") or "/collection/OpenNeuro"
    folder = gc.get("resource/lookup", parameters={"path": f"{destination}/{name}"})["_id"]
    s3 = list_etags(dataset)
    missing, extra, wrong, found = compare(s3, girder_tree(gc, folder))
    print(f"folder {folder}: s3 {len(s3)} files / {sum(v[0] for v in s3.values())} bytes, "
          f"girder matched {len(found)}, missing {missing}, extra {len(extra)}, size mismatch {len(wrong)}")
    print("multipart objects in the listing:", sum("-" in v[1] for v in s3.values()))
    for label, ids in (("extra", extra), ("size mismatch", wrong)):
        if ids:
            print(f"{label} file ids: {' '.join(ids[:20])}")
    md5_ok = size_only = 0
    bad = []
    for path in random.Random(seed).sample(sorted(found), min(sample, len(found))):
        digest, size = hashlib.md5(), 0
        response = gc.sendRestRequest("get", f"file/{found[path]}/download", stream=True, jsonResp=False)
        for chunk in response.iter_content(1 << 20):
            digest.update(chunk)
            size += len(chunk)
        expected, etag = s3[path]
        if size != expected or ("-" not in etag and digest.hexdigest() != etag):
            bad.append(found[path])
        elif "-" in etag:
            size_only += 1
        else:
            md5_ok += 1
    print(f"sample seed {seed}: md5 verified {md5_ok}, multipart (size only) {size_only}, failed {len(bad)}")
    if bad:
        print(f"failed file ids: {' '.join(bad)}")
    if missing or extra or wrong or bad:
        raise SystemExit("INTEGRITY FAILED")
    print("INTEGRITY OK")


def selftest():
    s3 = {"a": (1, "x"), "d/b": (2, "y-2"), "c": (3, "z")}
    assert compare(s3, [("a", 1, "1"), ("d/b", 5, "2"), ("e", 1, "3"), ("a", 1, "4")]) == (
        1, ["3", "4"], ["2"], {"a": "1", "d/b": "2"})
    print("selftest ok")


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        selftest()
    else:
        try:
            main()
        except Exception as error:  # niente traceback: URL e messaggi possono contenere nomi di file
            code = getattr(error, "code", None) or getattr(error, "status", None)
            sys.exit(f"failed: {type(error).__name__}{f' (HTTP {code})' if code else ''}")
