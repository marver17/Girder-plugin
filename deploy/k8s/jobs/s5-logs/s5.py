"""S5: conta nei log di tutti i pod del namespace etichette sub-/ses-, percorsi, token, segreti noti e tag DICOM.

Stampa solo nomi di pod/container e conteggi, MAI righe o valori. FAIL: token o segreti. "review": etichette,
percorsi e nomi di tag (da attribuire a mano al pod: ammessi nel log del job su Girder, non nei log dei pod).
Vede solo i pod ancora esistenti (e la corsa precedente dei container riavviati).
Test in-process corrispondenti: test_pull_jobs.py::test_job_document_exposes_no_token_to_reader,
hive-worker/tests/test_secret_log.py.
"""
import json
import os
import re
import sys

import requests

NS = "neurogirder"
SA = "/var/run/secrets/kubernetes.io/serviceaccount"
PATTERNS = {
    "sub_ses_labels": r"(?<![A-Za-z0-9])(?:sub|ses)-[A-Za-z0-9]+",
    "data_paths": r"/(?:assetstore|workspace|data|work|input|output|derivatives)/[^\s\"']+",
    "dicom_tags": r"InstitutionName|PatientName|PatientID|PatientBirthDate|AccessionNumber",
    # token Girder: 64 alfanumerici misti (gli sha256 esadecimali minuscoli sono esclusi)
    "token_like": r"(?<![A-Za-z0-9])(?=[A-Za-z0-9]{0,63}[A-Z])(?=[A-Za-z0-9]{0,63}[g-z])[A-Za-z0-9]{64}"
                  r"(?![A-Za-z0-9])",
    "token_in_url": r"[?&](?:token|apiKey|key)=(?!\[redacted\])[^&\s\"']{8,}",  # il valore oscurato da log_redact non conta
    "auth_header": r"(?:Girder-Token|Authorization|X-Diadema-Worker-Secret)[\"']?\s*[:=]\s*(?:Bearer )?[\"']?"
                   r"[A-Za-z0-9_-]{16,}",
}
FAIL = ("token_like", "token_in_url", "auth_header", "known_secrets")
COMPILED = {k: re.compile(v) for k, v in PATTERNS.items()}


def count(lines, known):
    total = dict.fromkeys((*PATTERNS, "known_secrets"), 0)
    for line in lines:
        for name, pattern in COMPILED.items():
            total[name] += len(pattern.findall(line))
        total["known_secrets"] += sum(line.count(s) for s in known)
    return {k: v for k, v in total.items() if v}


def known_secrets():
    """API key e secret del probe dal Secret di prova. I secret dei worker veri Girder non li restituisce (#94)."""
    found = [os.environ.get(n, "").strip() for n in
             ("ADMIN_API_KEY", "OWNER_API_KEY", "READER_API_KEY", "STRANGER_API_KEY", "PROBE_SECRET",
              # i worker dei componenti del deploy: GET system/setting non restituisce piu' i secret.
              # shortcut: i worker registrati a mano (secret generato dal server) non si cercano
              "BIDS_VALIDATOR_WORKER_SECRET", "DIADEMA_WORKER_SECRET", "FREESURFER_WORKER_SECRET",
              "LSTAI_WORKER_SECRET")]
    return [s for s in found if len(s) >= 16]


def main():
    known = known_secrets()
    kube = requests.Session()
    kube.trust_env = False  # REQUESTS_CA_BUNDLE (CA di Girder) non deve coprire la CA dell'API server
    kube.verify = f"{SA}/ca.crt"
    with open(f"{SA}/token") as f:
        kube.headers["Authorization"] = f"Bearer {f.read()}"
    base = f"https://kubernetes.default.svc/api/v1/namespaces/{NS}/pods"
    pods = kube.get(base, timeout=30)
    pods.raise_for_status()
    failed = review = unread = scanned = 0
    for pod in pods.json()["items"]:
        name, st = pod["metadata"]["name"], pod.get("status") or {}
        if name.startswith("sectest-s5"):
            continue
        for c in st.get("initContainerStatuses", []) + st.get("containerStatuses", []):
            for previous in (False, True) if c.get("restartCount") else (False,):
                r = kube.get(f"{base}/{name}/log", stream=True, timeout=120,
                             params={"container": c["name"], "previous": str(previous).lower()})
                if r.status_code != 200:
                    unread += 1
                    continue
                hits = count((x.decode("utf-8", "replace") for x in r.iter_lines()), known)
                scanned += 1
                bad = any(k in hits for k in FAIL)
                failed += bad
                review += bool(hits) and not bad
                if hits:
                    print(json.dumps({"test": "S5", "pod": name, "container": c["name"], "previous": previous,
                                      "counts": hits, "result": "FAIL" if bad else "review"}), flush=True)
    print(json.dumps({"test": "S5", "summary": True, "logs": scanned, "unreadable": unread,
                      "known_secrets_searched": len(known), "failed": failed, "review": review}))
    sys.exit(1 if failed or not scanned else 0)


def selftest():
    token = "Ab1z" * 16
    hits = count([f"GET /x?token={token} sub-01/ses-a1 /assetstore/ab/cd", "a" * 64 + " InstitutionName",
                  "Girder-Token: " + token], [token])
    assert hits == {"sub_ses_labels": 2, "data_paths": 1, "dicom_tags": 1, "token_like": 2, "token_in_url": 1,
                    "auth_header": 1, "known_secrets": 2}, hits
    print("selftest ok")


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        selftest()
    else:
        try:
            main()
        except Exception as e:  # niente traceback: potrebbe riportare contenuti delle risposte
            raise SystemExit(f"S5 failed: {type(e).__name__}")
