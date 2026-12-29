#!/usr/bin/env bash
# Uso: run.sh <contesto kubectl> [--dry-run]
# SCAN=0: solo la parte Harbor (i Job di scansione scaricano sui nodi le immagini grandi che non hanno gia').
set -euo pipefail
context=${1:?usage: run.sh <context> [--dry-run]}
dry=()
case ${2:-} in "") ;; --dry-run) dry=(--dry-run=server) ;; *) echo "unknown option: $2" >&2; exit 2 ;; esac
here=$(cd "$(dirname "$0")" && pwd)
k=(kubectl --context "$context" -n neurogirder)
girder() { "${k[@]}" get deployment girder -o jsonpath="$1"; }
image=$(girder '{.spec.template.spec.containers[0].image}')
pull=$(girder '{.spec.template.spec.imagePullSecrets[0].name}')
ca=$(girder '{.spec.template.spec.volumes[?(@.name=="ca")].configMap.name}')
ip=$(girder '{.spec.template.spec.hostAliases[0].ip}')
[[ $image && $pull && $ca ]] || { echo "cannot read the girder Deployment" >&2; exit 1; }
harbor=${image%%/*}
hosts='[]'
[[ -z $ip ]] || hosts="[{\"ip\":\"$ip\",\"hostnames\":[\"$harbor\"]}]"

# immagini di Deployment, StatefulSet, pod presenti e ScaledJob (worker a zero repliche)
spec='{range .items[*]}{range ..containers[*]}{.image}{"\n"}{end}{end}'
images=$({ "${k[@]}" get deployments,statefulsets,pods -o jsonpath="$spec" &&
           "${k[@]}" get scaledjobs.keda.sh -o jsonpath="$spec"; } | grep "^$harbor/" | sort -u)
[[ $images ]] || { echo "no image from $harbor in use" >&2; exit 1; }
echo "$images"

"${k[@]}" apply "${dry[@]}" -f "$here/../client-run/networkpolicy.yaml"
"${k[@]}" create configmap sectest-s6 --from-file="$here/s6.py" --from-file="$here/scan.sh" \
  --dry-run=client -o yaml | "${k[@]}" apply "${dry[@]}" -f -
sed -e "s|__IMAGE__|$image|g" -e "s|__PULL_SECRET__|$pull|" -e "s|__CA__|$ca|" -e "s|__HARBOR__|$harbor|" \
    -e "s|__HOST_ALIASES__|$hosts|" -e "s|__IMAGES__|$(echo $images)|" "$here/job.yaml" |
  "${k[@]}" apply "${dry[@]}" -f -
[[ ${SCAN:-1} == 1 ]] || exit 0
n=0
for target in $images; do
  n=$((n + 1))
  echo "sectest-s6-scan-$n: $target"
  sed -e "s|__NAME__|sectest-s6-scan-$n|" -e "s|__TARGET__|$target|" -e "s|__PULL_SECRET__|$pull|" \
      "$here/scan-job.yaml" | "${k[@]}" apply "${dry[@]}" -f -
done
