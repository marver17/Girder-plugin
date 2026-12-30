"""C11, parte Girder (immagine di Girder + girder_bids). Con SUBJECT=<indice 1..N> scarica in /data/input l'input
di MRIQC di quel soggetto come fa il worker (stessi nomi, sidecar e metadati ereditati); senza SUBJECT stampa su
stdout (tar.gz in base64) gli IQM, la configurazione, il log e la provenienza di `derivatives/$VARIANT` (default mriqc-c2all) dei primi
N soggetti. In nomi e contenuti le etichette sono sostituite da sNN."""
import base64
import io
import json
import os
import re
import sys
import tarfile
from pathlib import Path

DATASET = "/collection/OpenNeuro/ds004199-a2"
VARIANT = os.environ.get("VARIANT") or "mriqc-c2all"
N = 10


def mask(text, label=None, index=None):
    """sub-<etichetta> -> sub-sNN (quella del soggetto) o sub-XXX (ogni altra)."""
    if label:
        text = re.sub(rf"(?<![A-Za-z0-9]){re.escape(label)}(?![A-Za-z0-9])", f"s{index:02d}", text)
    return re.sub(r"(sub|ses)-(?!s\d\d(?![A-Za-z0-9]))[A-Za-z0-9]+", r"\1-XXX", text)


def connect():
    import girder_bids
    import girder_client
    url = os.environ["GIRDER_API_URL"]
    # la chiave nel corpo, non nella query
    token = girder_client.GirderClient(apiUrl=url).post(
        "api_key/token", data={"key": os.environ["GIRDER_API_KEY"].strip()})["authToken"]["token"]
    return girder_bids.connect(url, token=token)


def targets(h):
    # come first() degli script client-run: i primi N soggetti in ordine di etichetta
    root = h.dataset(DATASET)
    listing = h.gc.get("bids_hive/batch/targets", parameters={"folderId": root.id, "toolId": "mriqc"})
    labels = sorted({t["subject_label"] for t in listing["targets"]})[:N]
    chosen = [[t for t in listing["targets"] if t["subject_label"] == label] for label in labels]
    assert all(len(c) == 1 and not c[0]["session_label"] for c in chosen), "expected one unit per subject"
    return root, [c[0] for c in chosen]


def child(gc, folder, name):
    return next(iter(gc.listFolder(folder, parentFolderType="folder", name=name)), None)


def files(gc, folder):
    return sorted(((f["name"], f) for item in gc.listItem(folder) for f in gc.listFile(item["_id"])),
                  key=lambda p: p[0])


def download(index):
    h = connect()
    gc = h.gc
    root, chosen = targets(h)
    target = chosen[index - 1]
    pl = target["subject_label"].removeprefix("sub-")
    inp = Path("/data/input")
    anat = inp / f"sub-{pl}" / "anat"
    anat.mkdir(parents=True)
    subject = target["folder_id"]
    data = child(gc, subject, "anat")["_id"]
    images = [(n, f) for n, f in files(gc, data) if re.search(r"_T1w\.nii(\.gz)?$", n)]
    assert len(images) == 1, f"{len(images)} T1w images"
    name, f = images[0]
    stem = re.sub(r"\.nii(\.gz)?$", "", name)
    assert re.fullmatch(rf"sub-{pl}(_[a-z]+-[A-Za-z0-9]+)*_T1w", stem), "unexpected name"
    nii = anat / f"{stem}.nii.gz"
    gc.downloadFile(f["_id"], str(nii))
    assert nii.read_bytes()[:2] == b"\x1f\x8b", "not gzipped"
    # sidecar e file ereditati, come _bids_metadata del server: cartella dei dati, soggetto, radice
    got = []
    for where, path in ((data, anat), (subject, anat.parent), (root.id, inp)):
        for n, meta in files(gc, where):
            own = where == data and n == f"{stem}.json"
            inherited = re.fullmatch(r"(?:sub-%s_)?(?:[a-z]+-[A-Za-z0-9]+_)*T1w\.json" % pl, n) or n == "T1w.json"
            if own or inherited or (path == inp and n == "dataset_description.json"):
                gc.downloadFile(meta["_id"], str(path / n))
                got.append(str((path / n).relative_to(inp)))
    if not (inp / "dataset_description.json").exists():
        (inp / "dataset_description.json").write_text(
            json.dumps({"Name": "DIADEMA MRI QC", "BIDSVersion": "1.6.0", "DatasetType": "raw"}))
    Path("/data/label").write_text(pl)
    # IQM della piattaforma: stanno nel parquet (si legge con pandas, nel contenitore MRIQC, fuori da /data/input)
    derived = child(gc, child(gc, child(gc, root.id, "derivatives")["_id"], VARIANT)["_id"], f"sub-{pl}")["_id"]
    parquet = [f for n, f in files(gc, child(gc, derived, "anat")["_id"]) if n == f"{stem}+iqms.parquet"]
    assert len(parquet) == 1, "platform parquet not found"
    gc.downloadFile(parquet[0]["_id"], "/data/platform.parquet")
    print(f"subject {index}: item {f['itemId']}, {nii.stat().st_size} bytes, metadata:",
          [mask(g, pl, index) for g in got])


def platform():
    h = connect()
    gc = h.gc
    root, chosen = targets(h)
    pipeline = child(gc, child(gc, root.id, "derivatives")["_id"], VARIANT)["_id"]
    logs = files(gc, child(gc, pipeline, "logs")["_id"])
    out = io.BytesIO()

    def add(tar, name, data):
        info = tarfile.TarInfo(name)
        info.size = len(data)
        tar.addfile(info, io.BytesIO(data))

    with tarfile.open(fileobj=out, mode="w:gz") as tar:
        for index, target in enumerate(chosen, 1):
            pl = target["subject_label"].removeprefix("sub-")
            anat = child(gc, child(gc, pipeline, f"sub-{pl}")["_id"], "anat")["_id"]
            wanted = [(n, f) for n, f in files(gc, anat) if n.endswith(".json")]
            wanted += [(n, f) for n, f in logs if n.startswith(f"sub-{pl}_")]
            for n, f in wanted:
                text = mask(b"".join(gc.downloadFileAsIterator(f["_id"])).decode("utf-8", "replace"), pl, index)
                add(tar, f"s{index:02d}/{mask(n, pl, index)}", text.encode())
                # il job della provenienza: tempi e log completo (comando, versione)
                if n.endswith("provenance.json"):
                    for job_id in set(re.findall(r'"[A-Za-z]*[Jj]ob[A-Za-z]*"\s*:\s*"([0-9a-f]{24})"', text)):
                        job = gc.get(f"job/{job_id}")
                        keep = {k: job.get(k) for k in ("_id", "status", "created", "updated", "timestamps", "log")}
                        add(tar, f"s{index:02d}/job.json", mask(json.dumps(keep), pl, index).encode())
    print("-----BEGIN C11-----")
    text = base64.b64encode(out.getvalue()).decode()
    for i in range(0, len(text), 4000):
        print(text[i:i + 4000])
    print("-----END C11-----")


def selftest():
    assert mask("sub-00012_T1w /sub-00003 id 00012 x00012", "00012", 4) == "sub-s04_T1w /sub-XXX id s04 x00012"
    assert mask("sub-s04/ses-a1") == "sub-s04/ses-XXX"
    print("selftest ok")


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        selftest()
    else:
        try:
            download(int(os.environ["SUBJECT"])) if os.environ.get("SUBJECT") else platform()
        except Exception as e:  # il traceback potrebbe contenere percorsi con etichette
            raise SystemExit(f"{type(e).__name__} (line {e.__traceback__.tb_next.tb_lineno if e.__traceback__.tb_next else 0}): "
                             f"{mask(str(e))}")
