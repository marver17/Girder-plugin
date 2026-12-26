"""Scarica un dataset OpenNeuro (S3 pubblico, anonimo) e lo carica in Girder come dataset BIDS.

Per default tutto il dataset (salvo i file nascosti, che l'upload comunque ignora); SUBJECTS e DATATYPES lo
riducono. Nei log solo conteggi e ID Girder: mai percorsi, etichette dei soggetti o la API key.
`python3 openneuro_import.py --selftest` prova i filtri senza rete.
"""
import os
import re
import socket
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path

BUCKET = "https://s3.amazonaws.com/openneuro.org"
_NS = "{http://s3.amazonaws.com/doc/2006-03-01/}"
# sta nell'emptyDir di job.yaml (6Gi); ds004199 intero sono 4,15 GB
# shortcut: un dataset piu' grande si rifiuta; per averlo serve il caricamento a lotti (un soggetto alla volta)
MAX_BYTES = 6_000_000_000


def retry(action, attempts=5):
    for n in range(attempts):
        try:
            return action()
        except OSError:  # URLError compreso: il DNS del cluster puo' mancare un colpo
            if n == attempts - 1:
                raise
            time.sleep(2 ** n * 5)


def list_objects(dataset):
    """[(percorso nel dataset, dimensione, mtime)] dal ListObjectsV2 senza firma."""
    out, token = [], None
    while True:
        query = {"list-type": "2", "prefix": f"{dataset}/"}
        if token:
            query["continuation-token"] = token
        url = f"{BUCKET}?{urllib.parse.urlencode(query)}"
        root = ET.fromstring(retry(lambda: urllib.request.urlopen(url, timeout=60).read()))
        for o in root.iter(f"{_NS}Contents"):
            modified = datetime.fromisoformat(o.findtext(f"{_NS}LastModified").replace("Z", "+00:00"))
            out.append((o.findtext(f"{_NS}Key")[len(dataset) + 1:], int(o.findtext(f"{_NS}Size")),
                        modified.timestamp()))
        token = root.findtext(f"{_NS}NextContinuationToken")
        if not token:
            return out


def select(objects, count=0, datatypes=()):
    """(file, soggetti). `count` > 0: i primi soggetti in ordine; `datatypes`: solo quelle cartelle dei
    soggetti. I file fuori da sub-*/ e quelli direttamente in sub-*/ (o ses-*/) restano sempre."""
    valid = []
    for obj in objects:
        parts = obj[0].split("/")
        # chiavi non fidate: mai fuori dalla cartella. Nascosti esclusi, salvo .bidsignore
        if not any(p == "" or (p.startswith(".") and p != ".bidsignore") for p in parts):
            valid.append((obj, parts))
    subjects = sorted({p[0] for _, p in valid if len(p) > 1 and p[0].startswith("sub-")})
    if count:
        subjects = subjects[:count]
    keep = set(subjects)
    files = []
    for obj, parts in valid:
        if len(parts) > 1 and parts[0].startswith("sub-"):
            if parts[0] not in keep:
                continue
            folders = [p for p in parts[1:-1] if not p.startswith("ses-")]
            if datatypes and folders and folders[0] not in datatypes:
                continue
        files.append(obj)
    return files, subjects


def filter_participants(text, subjects):
    """participants.tsv con le sole righe dei soggetti scaricati (il BOM, se c'e', resta com'e')."""
    lines = text.splitlines(keepends=True)
    column = lines[0].lstrip("\ufeff").rstrip("\r\n").split("\t").index("participant_id")
    return "".join(lines[:1] + [x for x in lines[1:] if x.rstrip("\r\n").split("\t")[column] in subjects])


def download(dataset, files, root):
    for n, (relative, size, mtime) in enumerate(files, 1):
        target = root / relative
        if not (target.is_file() and target.stat().st_size == size):  # riavvio del container: non si riscarica
            target.parent.mkdir(parents=True, exist_ok=True)
            part = root / ".part"  # nascosto: l'upload lo ignora
            url = f"{BUCKET}/{dataset}/{urllib.parse.quote(relative)}"
            retry(lambda: urllib.request.urlretrieve(url, part))
            if part.stat().st_size != size:
                raise OSError("Downloaded size differs from the bucket listing")
            part.replace(target)
        os.utime(target, (mtime, mtime))  # cosi' un nuovo tentativo non ricarica i file gia' nello staging
        if n % 25 == 0 or n == len(files):
            print(f"downloaded {n}/{len(files)}", flush=True)


def connect():
    import girder_bids
    import girder_client

    url = os.environ["GIRDER_API_URL"]
    # la chiave va nel corpo, non nella query (come farebbe authenticate(apiKey=)): non finisce nei log HTTP
    token = girder_client.GirderClient(apiUrl=url).post(
        "api_key/token", data={"key": os.environ["GIRDER_API_KEY"].strip()})["authToken"]["token"]
    return girder_bids.connect(url, token=token)


def main():
    # urlretrieve non ha timeout: senza, una connessione S3 bloccata ferma il Job fino alla scadenza
    socket.setdefaulttimeout(60)
    dataset = os.environ.get("DATASET") or "ds004199"
    count = int(os.environ.get("SUBJECTS") or 0)
    datatypes = tuple(filter(None, os.environ.get("DATATYPES", "").split(",")))
    if not re.fullmatch(r"ds\d{6}", dataset) or count < 0:
        raise SystemExit("Invalid DATASET or SUBJECTS")
    name = os.environ.get("DATASET_NAME") or (f"{dataset}-{count}" if count else dataset)
    hive = connect()  # prima del download: una chiave errata si vede subito
    files, subjects = select(list_objects(dataset), count, datatypes)
    total = sum(f[1] for f in files)
    print(f"{len(subjects)} subjects, {len(files)} files, {total} bytes", flush=True)
    if not subjects:
        raise SystemExit("No subject folders found in the bucket")
    if total > MAX_BYTES:
        raise SystemExit("Selection too large for the emptyDir: reduce it with SUBJECTS or DATATYPES")
    root = Path(os.environ.get("WORKDIR", "/data")) / dataset
    root.mkdir(parents=True, exist_ok=True)
    download(dataset, files, root)
    tsv = root / "participants.tsv"
    if count and tsv.is_file():
        stamp = tsv.stat().st_mtime
        tsv.write_bytes(filter_participants(tsv.read_bytes().decode("utf-8"), set(subjects)).encode("utf-8"))
        os.utime(tsv, (stamp, stamp))
    print("uploading", flush=True)
    published = hive.upload(root, os.environ.get("DESTINATION") or "/collection/OpenNeuro", name=name,
                            verbose=False)
    job = published.validation
    print(f"published folder {published.id}, {len(published.warnings)} structure warnings, "
          f"validation {'job ' + job.job_id if job else 'not started'}")


def selftest():
    keys = [(p, 1, 0.0) for p in (
        "README", ".bidsignore", ".gitattributes", ".datalad/config", "participants.tsv", "derivatives/x/y",
        "sub-01/anat/..", "sub-01/anat/a.nii.gz", "sub-02/ses-1/func/b.nii.gz", "sub-02/ses-1/anat/c.nii.gz",
        "sub-02/sub-02_sessions.tsv", "sub-03/dwi/d.bval", "/etc/x", "../x")]

    def names(*args):
        return [f[0] for f in select(keys, *args)[0]]

    hidden = {".gitattributes", ".datalad/config", "sub-01/anat/..", "/etc/x", "../x"}
    assert names() == [k[0] for k in keys if k[0] not in hidden]
    assert select(keys, 2)[1] == ["sub-01", "sub-02"] and "sub-03/dwi/d.bval" not in names(2)
    assert names(0, ("anat",)) == ["README", ".bidsignore", "participants.tsv", "derivatives/x/y",
                                   "sub-01/anat/a.nii.gz", "sub-02/ses-1/anat/c.nii.gz",
                                   "sub-02/sub-02_sessions.tsv"]
    tsv = "\ufeffparticipant_id\tage\r\nsub-01\t1\r\nsub-02\t2\r\n"
    assert filter_participants(tsv, {"sub-02"}) == "\ufeffparticipant_id\tage\r\nsub-02\t2\r\n"
    print("selftest ok")


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        selftest()
    else:
        try:
            main()
        except Exception as error:  # niente traceback: URL e messaggi possono contenere nomi di file
            detail = f": {error}" if type(error).__module__.startswith("girder_bids") else ""
            code = getattr(error, "code", None) or getattr(error, "status", None)
            sys.exit(f"failed: {type(error).__name__}{f' (HTTP {code})' if code else ''}{detail}")
