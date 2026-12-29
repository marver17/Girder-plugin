"""C1b (MRIQC, configurazione dei pod di C2): la T1w di C1 con 4 CPU e 16 GiB, rilanciata (force).
Parametri come C2 (c2_mriqc_batch.py): nprocs=4, omp_nthreads=4, mem_gb=12, timeout=5400."""
import os
import time

import girder_bids
import girder_client

SESSION = "/collection/OpenNeuro/ds004199-a2/sub-00001"  # soggetto senza sessioni: e' l'unita'


def connect():
    url = os.environ["GIRDER_API_URL"]
    # la chiave nel corpo, non nella query (come girder_bids.connect da f543378)
    token = girder_client.GirderClient(apiUrl=url).post(
        "api_key/token", data={"key": os.environ["GIRDER_API_KEY"].strip()})["authToken"]["token"]
    return girder_bids.connect(url, token=token)


h = connect()
t0 = time.time()
run = h.mriqc.run(h.session(SESSION), modality="T1w", force=True, mem_gb=12, nprocs=4, omp_nthreads=4, timeout=5400)
print(f"launched {run!r} in {time.time() - t0:.2f} s", flush=True)
run.wait(verbose=True)
print(f"finished: {run.status()} after {time.time() - t0:.0f} s", flush=True)
