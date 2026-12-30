"""C1 (MRIQC): una T1w di ds004199, lanciata col client girder_bids e seguita fino alla fine.
Parametri come la prova C1 su minikube (esiti: vedi il paper, Table 1 e materiale supplementare): mem_gb=6, nprocs=1, timeout=5400."""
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
run = h.mriqc.run(h.session(SESSION), modality="T1w", mem_gb=6, nprocs=1, timeout=5400)
print(f"launched {run!r} in {time.time() - t0:.2f} s", flush=True)
run.wait(verbose=True)
print(f"finished: {run.status()} after {time.time() - t0:.0f} s", flush=True)
