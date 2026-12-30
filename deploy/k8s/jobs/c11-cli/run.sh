#!/usr/bin/env bash
# Uso: run.sh <contesto kubectl> [--dry-run]. Lancia le corse CLI di C11 (vedi README.md).
# RUNS: corse per soggetto (default 3, per compare_n.py).
# NODES (obbligatorio): nodi su cui lanciare, separati da virgole (etichetta kubernetes.io/hostname).
# VARIANT: cartella dei derivati della piattaforma (default mriqc-c2all).
# MRIQC_IMAGE: immagine per digest; per default repository dello ScaledJob e digest di un suo pod rimasto.
set -euo pipefail
context=${1:?usage: run.sh <context> [--dry-run]}
dry=()
case ${2:-} in "") ;; --dry-run) dry=(--dry-run=server) ;; *) echo "unknown option: $2" >&2; exit 2 ;; esac
completions=$((10 * ${RUNS:-3}))
here=$(cd "$(dirname "$0")" && pwd)
repo=$(git -C "$here" rev-parse --show-toplevel)
k=(kubectl --context "$context" -n neurogirder)
NODES=${NODES:?set NODES to a comma-separated list of node names (kubernetes.io/hostname)}

deploy() { "${k[@]}" get deployment girder -o jsonpath="$1"; }
girder=$(deploy '{.spec.template.spec.containers[0].image}')
pull=$(deploy '{.spec.template.spec.imagePullSecrets[0].name}')
ca=$(deploy '{.spec.template.spec.volumes[?(@.name=="ca")].configMap.name}')
hosts=$(deploy '{.spec.template.spec.hostAliases}')
mriqc=${MRIQC_IMAGE:-$("${k[@]}" get pods -l app=mriqc-pull -o jsonpath='{.items[0].status.containerStatuses[0].imageID}')}
[[ $girder && $pull && $ca && $mriqc == *@sha256:* ]] || { echo "cannot read images or Deployment" >&2; exit 1; }
echo "mriqc image: $mriqc"

"${k[@]}" get configmap client-run-girder-bids -o name >/dev/null 2>&1 ||
  "${k[@]}" create configmap client-run-girder-bids --from-file="$repo/girder-bids-client/girder_bids" "${dry[@]}"
"${k[@]}" create configmap c11-cli --from-file="$here/c11_girder.py" --from-file="$here/c11_run.py" \
  --dry-run=client -o yaml | "${k[@]}" apply "${dry[@]}" -f -
sed -e "s|__GIRDER__|$girder|g" -e "s|__MRIQC__|$mriqc|" -e "s|__PULL_SECRET__|$pull|" -e "s|__CA__|$ca|" \
    -e "s|__HOST_ALIASES__|${hosts:-[]}|" -e "s|__NODES__|$NODES|" -e "s|__COMPLETIONS__|$completions|" -e "s|__VARIANT__|${VARIANT:-mriqc-c2all}|" "$here/job.yaml" | "${k[@]}" apply "${dry[@]}" -f -
