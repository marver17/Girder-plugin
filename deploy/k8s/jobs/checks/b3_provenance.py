"""B3 (parte automatica): 20 file a caso dei derivati di una variante (seme fisso): dal file si risale a job, versione,
parametri e input; gli input esistono ancora con lo stesso sha512 e lo sha512 del derivato e' quello registrato. Il
rilancio a mano resta del ricercatore. Argomenti: variant=c2all n=20 (file da campionare, per varianti piccole). Stampa CSV con soli ID. Esce 1 se non sono n su n."""
import hashlib
import json
import os
import sys
import random

DATASET = "/collection/OpenNeuro/ds004199-a2"


def connect():
    import girder_bids
    import girder_client
    url = os.environ["GIRDER_API_URL"]
    token = girder_client.GirderClient(apiUrl=url).post(
        "api_key/token", data={"key": os.environ["GIRDER_API_KEY"].strip()})["authToken"]["token"]
    return girder_bids.connect(url, token=token)


def verdict(sampled, passed, n=20):
    """Servono n file campionati e tutti risalibili."""
    return sampled == n and passed == n


def main():
    h = connect()
    gc = h.gc
    args = dict(a.split("=", 1) for a in os.environ.get("SCRIPT_ARGS", "").split())
    variant, n = args.get("variant", "c2all"), int(args.get("n", 20))

    def child(parent, name):
        return next(iter(gc.listFolder(parent, parentFolderType="folder", name=name)))["_id"]

    def content(file_id):
        return b"".join(gc.downloadFileAsIterator(file_id))

    pipeline = child(child(h.dataset(DATASET).id, "derivatives"), f"mriqc-{variant}")
    records = []
    for item in gc.listItem(child(pipeline, "logs")):
        if item["name"].endswith("_provenance.json"):
            records.append(next(iter(gc.listFile(item["_id"])))["_id"])
    records.sort()
    rng = random.Random(20261227)
    chosen = rng.sample(records, min(n, len(records)))
    print(f"{len(records)} provenance files, {len(chosen)} sampled", flush=True)
    print("CSV,job,job_success,tool_version,params,sources,sources_ok,output_file,output_ok")
    passed = 0
    for file_id in chosen:
        record = json.loads(content(file_id))
        job = gc.get(f"job/{record['jobId']}")
        sources = record.get("sources") or []
        good = 0
        for source in sources:
            # la REST del file non espone sha512: si ricalcola sul contenuto
            good += hashlib.sha512(content(source["fileId"])).hexdigest() == source.get("sha512")
        output = rng.choice(record.get("outputs") or [{}])
        ok = False
        if output.get("itemId"):
            out_file = next(iter(gc.listFile(output["itemId"])))
            ok = hashlib.sha512(content(out_file["_id"])).hexdigest() == output.get("sha512")
        params = (record.get("effective") or {}).get("params") or {}
        success = job["status"] == 3
        passed += bool(success and record.get("toolVersion") and params and sources and good == len(sources) and ok)
        print(f"CSV,{record['jobId']},{int(success)},{record.get('toolVersion')},{len(params)},{len(sources)},{good},"
              f"{output.get('itemId')},{int(ok)}", flush=True)
    print(json.dumps({"test": "B3", "variant": variant, "sampled": len(chosen), "passed": passed}))
    sys.exit(0 if verdict(len(chosen), passed, n) else 1)


def selftest():
    assert verdict(20, 20) and verdict(10, 10, 10) and not verdict(20, 19) and not verdict(5, 5)
    print("selftest ok")


if __name__ == "__main__":
    selftest() if "--selftest" in sys.argv else main()
