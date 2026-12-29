#!/usr/bin/env bash
# Uso: run.sh <contesto kubectl> <cartella del test, es. s1-permissions> [--dry-run]
# Lancia S1-S4. Il Job si chiama sectest-s<n>; prima di rilanciarlo cancellare quello vecchio.
set -euo pipefail
context=${1:?usage: run.sh <context> <test dir> [--dry-run]}
test=${2:?usage: run.sh <context> <test dir> [--dry-run]}
dry=()
case ${3:-} in "") ;; --dry-run) dry=(--dry-run=server) ;; *) echo "unknown option: $3" >&2; exit 2 ;; esac
here=$(cd "$(dirname "$0")" && pwd)
repo=$(git -C "$here" rev-parse --show-toplevel)
k=(kubectl --context "$context" -n neurogirder)
n=${test%%-*}
name=sectest-$n
[[ $n =~ ^s[1-4]$ && -f $here/../$test/$n.py ]] || { echo "unknown test: $test" >&2; exit 2; }

girder() { "${k[@]}" get deployment girder -o jsonpath="$1"; }
image=$(girder '{.spec.template.spec.containers[0].image}')
pull=$(girder '{.spec.template.spec.imagePullSecrets[0].name}')
ca=$(girder '{.spec.template.spec.volumes[?(@.name=="ca")].configMap.name}')
hosts=$(girder '{.spec.template.spec.hostAliases}')
[[ $image && $pull && $ca ]] || { echo "cannot read the girder Deployment" >&2; exit 1; }

"${k[@]}" apply "${dry[@]}" -f "$here/../client-run/networkpolicy.yaml"
"${k[@]}" create configmap client-run-girder-bids --from-file="$repo/girder-bids-client/girder_bids" \
  --dry-run=client -o yaml | "${k[@]}" apply "${dry[@]}" -f -
"${k[@]}" create configmap "$name" --from-file=script.py="$here/../$test/$n.py" --from-file="$here/sec.py" \
  --dry-run=client -o yaml | "${k[@]}" apply "${dry[@]}" -f -
sed -e "s|__IMAGE__|$image|g" -e "s|__PULL_SECRET__|$pull|" -e "s|__CA__|$ca|" \
    -e "s|__HOST_ALIASES__|${hosts:-[]}|" -e "s|__NAME__|$name|g" "$here/job.yaml" | "${k[@]}" apply "${dry[@]}" -f -
echo "job/$name"
