"""C4 (dopo C2, variante c2all): sui primi 3 soggetti di ds004199-a2 (a) stesso lancio: saltati; (b) parametri diversi
in una variante nuova: eseguiti a parte; (c) il nome di quella variante con altri parametri: rifiutato. Solo ID.
Esce 1 se un esito non e' quello atteso."""
import json
import os
import sys
import time

DATASET = "/collection/OpenNeuro/ds004199-a2"
PARAMS = {"modality": "T1w", "nprocs": 4, "omp_nthreads": 4, "mem_gb": 12, "timeout": 5400}


def connect():
    import girder_bids
    import girder_client
    url = os.environ["GIRDER_API_URL"]
    token = girder_client.GirderClient(apiUrl=url).post(
        "api_key/token", data={"key": os.environ["GIRDER_API_KEY"].strip()})["authToken"]["token"]
    return girder_bids.connect(url, token=token)


def verdict(same, new, summary, clash, n=3):
    """(a) tutti saltati; (b) tutti accodati e completati; (c) rifiutati per i parametri (non `results_exist`)."""
    refused = "http" in clash or (clash["queued"] == 0 and clash["not_queued"] == ["skipped/None"])
    return (same == {"queued": 0, "not_queued": ["skipped/None"]} and new.get("queued") == n
            and summary == {"completed": n, "total": n} and refused)


def main():
    h = connect()
    root = h.dataset(DATASET)
    listing = h.gc.get("bids_hive/batch/targets", parameters={"folderId": root.id, "toolId": "mriqc"})["targets"]
    targets = [{"folderId": t["folder_id"], "subjectLabel": t["subject_label"], "sessionLabel": t["session_label"],
                "path": t["path"]} for t in sorted(listing, key=lambda t: t["subject_label"])[:3]]

    def launch(params, skip=True):
        body = {"rootFolderId": root.id, "targets": targets, "params": params, "force": False, "skipCompleted": skip}
        try:
            out = h.gc.post("bids_hive/batch/run/mriqc", json=body)
        except Exception as e:  # il messaggio puo' contenere percorsi: solo lo stato HTTP
            return {"http": getattr(e, "status", type(e).__name__)}, None
        return {"queued": sum(1 for t in out["targets"] if t.get("jobId")),
                "not_queued": sorted({f"{t['dispatch']}/{t.get('code')}" for t in out["targets"] if not t.get("jobId")})}, out

    variant = f"c4x{int(time.time())}"
    same, _ = launch({**PARAMS, "variant": "c2all"})
    print(json.dumps({"test": "C4", "step": "rerun_same", **same}), flush=True)
    summary = None
    new, out = launch({**PARAMS, "fd_thres": 0.4, "variant": variant})
    print(json.dumps({"test": "C4", "step": "new_variant", "variant": variant, **new}), flush=True)
    if out:
        while not (state := h.gc.get(f"bids_hive/batch/{out['batch_id']}/status")).get("done"):
            time.sleep(15)
        summary = state["summary"]
        print(json.dumps({"test": "C4", "step": "new_variant_done", "summary": summary}), flush=True)
    clash, _ = launch({**PARAMS, "fd_thres": 0.3, "variant": variant}, skip=False)
    print(json.dumps({"test": "C4", "step": "same_name_other_params", **clash}), flush=True)
    ok = verdict(same, new, summary, clash)
    print(json.dumps({"test": "C4", "ok": ok}), flush=True)
    sys.exit(0 if ok else 1)


def selftest():
    skipped = {"queued": 0, "not_queued": ["skipped/None"]}
    done = {"completed": 3, "total": 3}
    assert verdict(skipped, {"queued": 3}, done, skipped) and verdict(skipped, {"queued": 3}, done, {"http": 400})
    assert not verdict(skipped, {"queued": 3}, {"error": 1, "total": 3}, skipped)
    assert not verdict(skipped, {"queued": 3}, done, {"queued": 3, "not_queued": []})
    print("selftest ok")


if __name__ == "__main__":
    selftest() if "--selftest" in sys.argv else main()
