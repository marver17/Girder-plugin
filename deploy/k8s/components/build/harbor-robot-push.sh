#!/usr/bin/env bash
# DA LANCIARE A MANO (usa la password di admin di Harbor): robot "push" sul progetto neurogirder, valido 30 giorni,
# e docker login con le sue credenziali (restano nella configurazione di Docker; `docker logout` le toglie).
# Con --secret: robot "push-job" valido 7 giorni, le cui credenziali vanno nel Secret harbor-push di
# neurogirder-build (per i Job di job.sh; serve KUBECONFIG). Nessun docker login.
# Uso: harbor-robot-push.sh <overlay> [--secret]   (legge .harbor-admin e certs/ca.crt dell'overlay; nessun segreto stampato)
set -euo pipefail
cd "$(dirname "$0")/../../overlays/${1:?uso: $0 <overlay>}"
H=harbor.neurogirder.internal
nome=push giorni=30
case ${2:-} in ""|--secret) ;; *) echo "opzione sconosciuta: $2 (solo --secret)" >&2; exit 2 ;; esac
if [ "${2:-}" = --secret ]; then
    : "${KUBECONFIG:?indicare il kubeconfig del cluster}"
    nome=push-job giorni=7
    kubectl get namespace neurogirder-build -o name >/dev/null  # prima di creare il robot
fi
# la password entra in curl da stdin (-K -), non dalla riga di comando
out=$(printf 'user = "admin:%s"\n' "$(cat .harbor-admin)" | curl -sS --fail-with-body --cacert certs/ca.crt -K - \
    -H 'Content-Type: application/json' -X POST "https://$H/api/v2.0/robots" -d '{"name":"'"$nome"'",
    "duration":'"$giorni"',"level":"project","permissions":[{"kind":"project","namespace":"neurogirder","access":[
    {"resource":"repository","action":"pull"},{"resource":"repository","action":"push"}]}]}') ||
    { echo "robot non creato (esiste gia'? cancellarlo da Harbor, progetto neurogirder, Robot Accounts): $out" >&2; exit 1; }
if [ "$nome" = push ]; then
    user=$(python3 -c 'import json,sys;print(json.load(sys.stdin)["name"])' <<<"$out")
    python3 -c 'import json,sys;print(json.load(sys.stdin)["secret"])' <<<"$out" | docker login "$H" -u "$user" --password-stdin
else
    # il segreto passa solo da stdin; create (non apply) per non copiarlo nelle annotazioni
    python3 -c 'import base64,json,sys
r=json.load(sys.stdin)
print(json.dumps({"auths":{"harbor-core:80":{"auth":base64.b64encode((r["name"]+":"+r["secret"]).encode()).decode()}}}))' <<<"$out" |
        { kubectl -n neurogirder-build delete secret harbor-push --ignore-not-found >&2
          kubectl -n neurogirder-build create secret generic harbor-push --from-file=config.json=/dev/stdin; }
fi
