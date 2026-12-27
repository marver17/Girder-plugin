#!/usr/bin/env bash
# Uso: run.sh <contesto kubectl> [--dry-run]
# Parametri facoltativi (ambiente): DATASET, DATASET_NAME, DESTINATION.
set -euo pipefail
context=${1:?usage: run.sh <context> [--dry-run]}
dry=()
case ${2:-} in "") ;; --dry-run) dry=(--dry-run=server) ;; *) echo "unknown option: $2" >&2; exit 2 ;; esac
here=$(cd "$(dirname "$0")" && pwd)
k=(kubectl --context "$context" -n neurogirder)

DATASET=${DATASET:-ds004199}
DATASET_NAME=${DATASET_NAME:-}
DESTINATION=${DESTINATION:-/collection/OpenNeuro}
[[ $DATASET =~ ^ds[0-9]{6}$ && $DATASET_NAME =~ ^[A-Za-z0-9._-]*$ && $DESTINATION =~ ^[A-Za-z0-9._\ /-]+$ ]] ||
  { echo "invalid parameter" >&2; exit 1; }

girder() { "${k[@]}" get deployment girder -o jsonpath="$1"; }
image=$(girder '{.spec.template.spec.containers[0].image}')
pull=$(girder '{.spec.template.spec.imagePullSecrets[0].name}')
ca=$(girder '{.spec.template.spec.volumes[?(@.name=="ca")].configMap.name}')
hosts=$(girder '{.spec.template.spec.hostAliases}')
[[ $image && $pull && $ca ]] || { echo "cannot read the girder Deployment" >&2; exit 1; }

# girder_client e' gia' nell'immagine; dell'import si riusano selezione dei file ed elenco S3
"${k[@]}" create configmap d1-verify-script --from-file="$here/d1_verify.py" \
  --from-file="$here/../openneuro-import/openneuro_import.py" --dry-run=client -o yaml |
  "${k[@]}" apply "${dry[@]}" -f -
kubectl kustomize "$here" |
  sed -e "s|__IMAGE__|$image|g" -e "s|__PULL_SECRET__|$pull|" -e "s|__CA__|$ca|" \
      -e "s|__HOST_ALIASES__|${hosts:-[]}|" -e "s|__DATASET__|$DATASET|" \
      -e "s|__DATASET_NAME__|$DATASET_NAME|" -e "s|__DESTINATION__|$DESTINATION|" |
  "${k[@]}" apply "${dry[@]}" -f -
