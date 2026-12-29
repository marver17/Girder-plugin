#!/usr/bin/env bash
# Uso: run.sh <contesto kubectl> <script.py> [--dry-run]
# Esegue <script.py> (client girder_bids, come il ricercatore del Secret openneuro-uploader) in un Job nel cluster.
# Il Job si chiama come lo script (c1_mriqc.py -> client-c1-mriqc). Ambiente facoltativo: DEADLINE (s, 7200).
set -euo pipefail
context=${1:?usage: run.sh <context> <script.py> [--dry-run]}
script=${2:?usage: run.sh <context> <script.py> [--dry-run]}
dry=()
case ${3:-} in "") ;; --dry-run) dry=(--dry-run=server) ;; *) echo "unknown option: $3" >&2; exit 2 ;; esac
here=$(cd "$(dirname "$0")" && pwd)
repo=$(git -C "$here" rev-parse --show-toplevel)
k=(kubectl --context "$context" -n neurogirder)
DEADLINE=${DEADLINE:-7200}
ARGS=${ARGS:-}  # "chiave=valore ...", passati allo script in SCRIPT_ARGS
[[ $ARGS =~ ^[A-Za-z0-9=_\ .,-]*$ ]] || { echo "invalid ARGS" >&2; exit 1; }
base=$(basename "$script" .py)
name=client-${base//_/-}
[[ -f $script && $name =~ ^[a-z0-9-]{1,50}$ && $DEADLINE =~ ^[0-9]+$ ]] || { echo "invalid parameter" >&2; exit 1; }

girder() { "${k[@]}" get deployment girder -o jsonpath="$1"; }
image=$(girder '{.spec.template.spec.containers[0].image}')
pull=$(girder '{.spec.template.spec.imagePullSecrets[0].name}')
ca=$(girder '{.spec.template.spec.volumes[?(@.name=="ca")].configMap.name}')
hosts=$(girder '{.spec.template.spec.hostAliases}')
[[ $image && $pull && $ca ]] || { echo "cannot read the girder Deployment" >&2; exit 1; }
[[ ${#dry[@]} -gt 0 ]] || "${k[@]}" get secret openneuro-uploader -o name >/dev/null

"${k[@]}" create configmap client-run-girder-bids --from-file="$repo/girder-bids-client/girder_bids" \
  --dry-run=client -o yaml | "${k[@]}" apply "${dry[@]}" -f -
"${k[@]}" create configmap "$name" --from-file=script.py="$script" --dry-run=client -o yaml |
  "${k[@]}" apply "${dry[@]}" -f -
kubectl kustomize "$here" |
  sed -e "s|__IMAGE__|$image|g" -e "s|__PULL_SECRET__|$pull|" -e "s|__CA__|$ca|" \
      -e "s|__HOST_ALIASES__|${hosts:-[]}|" -e "s|__NAME__|$name|g" -e "s|__DEADLINE__|$DEADLINE|" -e "s|__ARGS__|$ARGS|" |
  "${k[@]}" apply "${dry[@]}" -f -
echo "job/$name"
