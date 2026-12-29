"""B4: un lancio su una cartella soggetto dentro derivatives/ deve essere rifiutato. dryRun: non accoda nulla nemmeno
se fosse accettato. Stampa solo lo stato HTTP. Esce 1 se non e' 400."""
import json
import os
import sys

DATASET = "/collection/OpenNeuro/ds004199-a2"


def connect():
    import girder_bids
    import girder_client
    url = os.environ["GIRDER_API_URL"]
    token = girder_client.GirderClient(apiUrl=url).post(
        "api_key/token", data={"key": os.environ["GIRDER_API_KEY"].strip()})["authToken"]["token"]
    return girder_bids.connect(url, token=token)


def verdict(result):
    return result == 400


def main():
    h = connect()
    gc = h.gc


    def first(parent, **kwargs):
        return next(iter(gc.listFolder(parent, parentFolderType="folder", **kwargs)))["_id"]


    pipeline = first(first(h.dataset(DATASET).id, name="derivatives"), name="mriqc-c2all")
    subject = next(f for f in gc.listFolder(pipeline, parentFolderType="folder") if f["name"].startswith("sub-"))
    try:
        gc.post(f"bids_hive/session/{subject['_id']}/run/mriqc", parameters={"dryRun": True})
        result = "accepted"
    except Exception as e:
        result = getattr(e, "status", type(e).__name__)
    print(json.dumps({"test": "B4", "run_on_derivatives": result, "ok": verdict(result)}))
    sys.exit(0 if verdict(result) else 1)


def selftest():
    assert verdict(400) and not verdict("accepted") and not verdict(500)
    print("selftest ok")


if __name__ == "__main__":
    selftest() if "--selftest" in sys.argv else main()
