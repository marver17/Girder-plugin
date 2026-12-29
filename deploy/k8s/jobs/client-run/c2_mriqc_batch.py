"""Batch di un tool sui primi SUBJECTS soggetti di ds004199 (ordine delle etichette), un job per soggetto, col client
girder_bids. Le copie per ogni prova (c5a, c5b, c2-tutti, c3 FreeSurfer) cambiano solo le costanti qui sotto; la
configurazione dei pod va nel registro. Prima prova: C5-A (MRIQC, 4 CPU e 16 GiB, fino a 15 pod)."""
import os
import time

import girder_bids
import girder_client
from girder_bids.jobs import Batch

DATASET = "/collection/OpenNeuro/ds004199-a2"
TOOL = "mriqc"
PARAMS = {"modality": "T1w", "nprocs": 4, "omp_nthreads": 4, "mem_gb": 12, "timeout": 5400}
VARIANT = "c2"  # cartella di derivati a parte per ogni prova: non tocca quella delle altre
SUBJECTS = 20   # None: tutti


def connect():
    url = os.environ["GIRDER_API_URL"]
    # la chiave nel corpo, non nella query (come girder_bids.connect da f543378)
    token = girder_client.GirderClient(apiUrl=url).post(
        "api_key/token", data={"key": os.environ["GIRDER_API_KEY"].strip()})["authToken"]["token"]
    return girder_bids.connect(url, token=token)


def first(targets, n):
    # i bersagli dei primi n soggetti in ordine di etichetta: ripetibile fra un lancio e l'altro
    labels = sorted({t["subject_label"] for t in targets})[:n]  # n None: tutti
    return [t for t in targets if t["subject_label"] in labels]


def main():
    n, variant = SUBJECTS, VARIANT
    h = connect()
    root = h.dataset(DATASET)
    params = getattr(h, TOOL).check_params(dict(PARAMS))
    # come launch_batch del client, ma solo sui primi n soggetti (il client lancia sempre tutta la radice)
    listing = h.gc.get("bids_hive/batch/targets", parameters={"folderId": root.id, "toolId": TOOL})
    targets = first(listing["targets"], n)
    body = {"rootFolderId": root.id,
            "targets": [{"folderId": t["folder_id"], "subjectLabel": t["subject_label"],
                         "sessionLabel": t["session_label"], "path": t["path"]} for t in targets],
            "params": {**params, "variant": variant} if variant else params,
            "force": False, "skipCompleted": False}
    t0 = time.time()
    batch = Batch(h, TOOL, h.gc.post(f"bids_hive/batch/run/{TOOL}", json=body), "", root.doc)
    print(f"batch {batch.id}: {len(batch.runs)} jobs queued, {len(batch.skipped)} skipped "
          f"in {time.time() - t0:.2f} s", flush=True)
    batch.wait(verbose=True)
    print(f"batch finished after {time.time() - t0:.0f} s", flush=True)


def selftest():
    t = [{"subject_label": s} for s in ("00003", "00001", "00002", "00001")]
    assert [x["subject_label"] for x in first(t, 2)] == ["00001", "00002", "00001"]
    assert len(first(t, None)) == 4
    print("selftest ok")


if __name__ == "__main__":
    import sys
    selftest() if "--selftest" in sys.argv else main()
