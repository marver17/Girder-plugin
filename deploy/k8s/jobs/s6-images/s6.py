"""S6, parte Harbor: per le immagini in uso (IMAGES), scansione Trivy se gia' presente (sola lettura: non avvia
scansioni e non scarica nulla), CVE critiche, e variabili con nome da segreto in ENV e cronologia di build.
Stampa nomi di immagini, di variabili e id delle CVE: mai i valori. Esce 1 senza credenziali, senza immagini
di Harbor o se una non si legge; "review" non cambia l'esito."""
import json
import os
import re
import sys
from urllib.parse import quote

import requests

SECRET_NAME = re.compile(r"\b([A-Z0-9_]*(?:SECRET|TOKEN|PASSWORD|PASSWD|API_?KEY|PRIVATE_KEY)[A-Z0-9_]*)[= ]"
                         r"[\"']?([^\s\"']{4,})")


def secret_names(lines):
    """Nomi (mai i valori) di variabili con un valore scritto; esclusi riferimenti ${...} e percorsi."""
    return sorted({m[1] for line in lines for m in SECRET_NAME.finditer(line)
                   if not m[2].startswith(("$", "/")) and not m[1].endswith(("_FILE", "_PATH"))})


def main():
    images = os.environ["IMAGES"].split()
    host = os.environ["HARBOR_HOST"]
    s = requests.Session()
    s.auth = (os.environ.get("HARBOR_USER", ""), os.environ.get("HARBOR_TOKEN", ""))
    if not all(s.auth):
        print(json.dumps({"test": "S6", "case": "Harbor", "result": "skipped",
                          "why": "no harbor-user/harbor-token in the Secret neurogirder-sectest"}))
        sys.exit(1)
    failed = checked = 0
    for image in images:
        if not image.startswith(f"{host}/"):
            continue
        checked += 1
        path = image[len(host) + 1:]
        if "@" in path:
            path, ref = path.split("@", 1)
            path = path.split(":")[0]
        elif ":" in path:
            path, ref = path.rsplit(":", 1)
        else:
            ref = "latest"
        project, repo = path.split("/", 1)
        base = (f"https://{host}/api/v2.0/projects/{project}/repositories/{quote(quote(repo, safe=''), safe='')}"
                f"/artifacts/{ref}")
        r = s.get(base, params={"with_scan_overview": "true"}, timeout=60)
        out = {"test": "S6", "image": path, "ref": ref[:19]}
        if r.status_code != 200:
            print(json.dumps({**out, "result": "FAIL", "why": f"Harbor HTTP {r.status_code}"}))
            failed += 1
            continue
        art = r.json()
        history = s.get(f"{base}/additions/build_history", timeout=60)
        lines = [h.get("created_by", "") for h in history.json()] if history.ok else []
        lines += ((art.get("extra_attrs") or {}).get("config") or {}).get("Env") or []
        out["secret_named_variables"] = secret_names(lines)
        out["history_read"] = history.ok
        overview = next(iter((art.get("scan_overview") or {}).values()), None)
        if not overview:
            out["scan"] = "none: no Trivy scan in Harbor"
        else:
            out["scan"] = overview.get("scan_status")
            out["severity"] = (overview.get("summary") or {}).get("summary")
            vulns = s.get(f"{base}/additions/vulnerabilities", timeout=120)
            if vulns.ok:
                report = next(iter(vulns.json().values()), {})
                out["critical"] = sorted({v["id"] for v in report.get("vulnerabilities") or []
                                          if v.get("severity") == "Critical"})
        out["result"] = "review" if out["secret_named_variables"] or not overview or out.get("critical") else "pass"
        print(json.dumps(out), flush=True)
    sys.exit(1 if failed or not checked else 0)


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        got = secret_names(["ENV API_KEY=abcd1234", "RUN x --build-arg TOKEN=${T}", "PASSWORD_FILE=/run/x",
                            "ENV PATH=/usr/bin"])
        assert got == ["API_KEY"], got
        print("selftest ok")
    else:
        try:
            main()
        except Exception as e:
            raise SystemExit(f"S6 failed: {type(e).__name__}")
