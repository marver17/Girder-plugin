#!/bin/bash
# Installa (o aggiorna) il Harbor opzionale. Il Secret TLS `tls` del namespace harbor viene dai certificati
# dell'overlay; password dell'admin in overlays/<overlay>/.harbor-admin (generata, ignorata da git).
# Uso: HARBOR_ALLOW=<CIDR,...> components/harbor/install.sh <contesto kubectl> <overlay> [--local-storage] [--traefik]
# HARBOR_CHART=<file.tgz> usa un chart locale.
# overlays/<overlay>/harbor-values.yaml, se c'e', si aggiunge ai values (StorageClass, dimensioni).
set -euo pipefail
cd "$(dirname "$0")/../.."
ctx=${1:?contesto kubectl} d=overlays/${2:?overlay}
extra=()
k() { kubectl --context "$ctx" "$@"; }
[ -f "$d/.harbor-admin" ] || (umask 077; openssl rand -hex 16 > "$d/.harbor-admin")
(umask 077; echo "harborAdminPassword: $(cat "$d/.harbor-admin")" > "$d/.harbor-admin.yaml")
# segreti del chart al posto dei predefiniti pubblici ("changeit", "not-a-secure-key", ...). Generati una volta:
# la password del database resta quella della prima installazione
if [ ! -f "$d/.harbor-secrets.yaml" ]; then
    rnd() { openssl rand -hex "${1:-24}"; }
    (umask 077; cat > "$d/.harbor-secrets.yaml" <<END
secretKey: $(rnd 8)
core: {secret: $(rnd 8), xsrfKey: $(rnd 16)}
jobservice: {secret: $(rnd 8)}
registry: {secret: $(rnd 8), credentials: {password: $(rnd)}}
database: {internal: {password: $(rnd)}}
END
    )
fi
for opt in "${@:3}"; do case $opt in --local-storage|--traefik) ;; *) echo "opzione sconosciuta: $opt" >&2; exit 1 ;; esac; done
[ -z "${HARBOR_CHART:-}" ] || [ -f "$HARBOR_CHART" ] || { echo "HARBOR_CHART non trovato (usa un percorso assoluto): $HARBOR_CHART" >&2; exit 1; }
: "${HARBOR_ALLOW:?CIDR ammessi su Harbor, separati da virgola: nodi del cluster e macchine che fanno push}"
k create ns harbor --dry-run=client -o yaml | k apply -f -
k -n harbor create secret tls tls --cert="$d/certs/tls.crt" --key="$d/certs/tls.key" --dry-run=client -o yaml | k apply -f -
k apply -n harbor -f components/harbor/networkpolicy.yaml
for opt in "${@:3}"; do
    case $opt in
        --local-storage)
            k apply -f components/harbor/pv.yaml
            extra+=(-f components/harbor/values-local-storage.yaml) ;;
        --traefik)
            k apply -n harbor -f components/harbor/networkpolicy-traefik.yaml
            printf 'apiVersion: traefik.io/v1alpha1\nkind: Middleware\nmetadata: {name: allowlist}\nspec: {ipAllowList: {sourceRange: [%s]}}\n' \
                "$HARBOR_ALLOW" | k apply -n harbor -f -
            extra+=(-f components/harbor/values-traefik.yaml) ;;
        *) echo "opzione sconosciuta: $opt" >&2; exit 1 ;;
    esac
done
[ ! -f "$d/harbor-values.yaml" ] || extra+=(-f "$d/harbor-values.yaml")
# HARBOR_CHART: chart 1.20.0 gia' scaricato (tgz), per non usare il repository remoto
[ -n "${HARBOR_CHART:-}" ] || helm repo add harbor https://helm.goharbor.io >/dev/null 2>&1 || true
helm --kube-context "$ctx" upgrade --install harbor "${HARBOR_CHART:-harbor/harbor}" --version 1.20.0 -n harbor \
    -f components/harbor/values.yaml "${extra[@]}" -f "$d/.harbor-admin.yaml" -f "$d/.harbor-secrets.yaml" \
    --set-string "expose.ingress.annotations.nginx\.ingress\.kubernetes\.io/whitelist-source-range=${HARBOR_ALLOW//,/\\,}" --wait --timeout 10m >/dev/null
