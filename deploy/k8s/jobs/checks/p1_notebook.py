"""P1: connetti, lancia, aspetta, scarica i derivati, tutto col client e senza web (le righe fra i due segni sono
quelle che scriverebbe il ricercatore). Secondo soggetto di ds004199-a2, variante p1.
Esce 1 se il job non e' "completed" o non ha scaricato file."""
import json
import os
import sys
import time
from pathlib import Path


def verdict(status, files):
    return status == "completed" and files > 0


def main():
    import girder_bids
    import girder_client

    url = os.environ["GIRDER_API_URL"]
    token = girder_client.GirderClient(apiUrl=url).post(
        "api_key/token", data={"key": os.environ["GIRDER_API_KEY"].strip()})["authToken"]["token"]
    t0 = time.time()
    # --- ricercatore
    h = girder_bids.connect(url, token=token)
    dataset = h.dataset("/collection/OpenNeuro/ds004199-a2")
    run = h.mriqc.run(dataset.units()[1], modality="T1w", nprocs=4, omp_nthreads=4, mem_gb=12, variant=f"p1x{int(t0)}")
    run.wait(poll=10)
    files = run.download("/tmp/p1")
    # ---
    status = run.status()
    print(json.dumps({"test": "P1", "job": run.job_id, "status": status, "seconds": round(time.time() - t0),
                      "files": len(files), "bytes": sum(Path(f).stat().st_size for f in files), "client_lines": 5}))
    sys.exit(0 if verdict(status, len(files)) else 1)


def selftest():
    assert verdict("completed", 3) and not verdict("error", 3) and not verdict("completed", 0)
    print("selftest ok")


if __name__ == "__main__":
    selftest() if "--selftest" in sys.argv else main()
