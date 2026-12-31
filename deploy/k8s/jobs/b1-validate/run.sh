#!/usr/bin/env bash
# Uso: run.sh <contesto kubectl> [--dry-run]. Lancia le prove B1/B2 (vedi README.md).
# Ambiente facoltativo: VARIANTS (default "c2all c5b"; altri tool: "<tool>:<variante>"), JOB (nome del Job, se quello
# di una prova precedente e' ancora nel cluster).
set -euo pipefail
context=${1:?usage: run.sh <context> [--dry-run]}
dry=()
case ${2:-} in "") ;; --dry-run) dry=(--dry-run=server) ;; *) echo "unknown option: $2" >&2; exit 2 ;; esac
here=$(cd "$(dirname "$0")" && pwd)
repo=$(git -C "$here" rev-parse --show-toplevel)
k=(kubectl --context "$context" -n neurogirder)

deploy() { "${k[@]}" get deployment "$1" -o jsonpath="$2"; }
image=$(deploy girder '{.spec.template.spec.containers[0].image}')
validator=$(deploy bids-validator-worker '{.spec.template.spec.containers[0].image}')
pull=$(deploy girder '{.spec.template.spec.imagePullSecrets[0].name}')
ca=$(deploy girder '{.spec.template.spec.volumes[?(@.name=="ca")].configMap.name}')
hosts=$(deploy girder '{.spec.template.spec.hostAliases}')
[[ $image && $validator && $pull && $ca ]] || { echo "cannot read the Deployments" >&2; exit 1; }

# il ConfigMap di girder_bids e' condiviso con client-run: si crea solo se manca
"${k[@]}" get configmap client-run-girder-bids -o name >/dev/null 2>&1 ||
  "${k[@]}" create configmap client-run-girder-bids --from-file="$repo/girder-bids-client/girder_bids" "${dry[@]}"
"${k[@]}" create configmap b1-validate --from-file="$here/download.py" --from-file="$here/validate.py" \
  --dry-run=client -o yaml | "${k[@]}" apply "${dry[@]}" -f -
sed -e "s|__IMAGE__|$image|g" -e "s|__VALIDATOR__|$validator|" -e "s|__PULL_SECRET__|$pull|" -e "s|__CA__|$ca|" \
    -e "s|__HOST_ALIASES__|${hosts:-[]}|" -e "s|__VARIANTS__|${VARIANTS:-c2all c5b}|" -e "s|^  name: b1-validate$|  name: ${JOB:-b1-validate}|" "$here/job.yaml" | "${k[@]}" apply "${dry[@]}" -f -
