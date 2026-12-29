#!/usr/bin/env bash
# Uso: run.sh <contesto kubectl> [--dry-run | --cleanup]
set -euo pipefail
context=${1:?usage: run.sh <context> [--dry-run|--cleanup]}
here=$(cd "$(dirname "$0")" && pwd)
k=(kubectl --context "$context" -n neurogirder)
dry=()
case ${2:-} in
  "") ;;
  --dry-run) dry=(--dry-run=server) ;;
  --cleanup) "${k[@]}" delete job,configmap,serviceaccount,role,rolebinding,networkpolicy \
               --field-selector metadata.name=sectest-s5; exit 0 ;;
  *) echo "unknown option: $2" >&2; exit 2 ;;
esac
girder() { "${k[@]}" get deployment girder -o jsonpath="$1"; }
image=$(girder '{.spec.template.spec.containers[0].image}')
pull=$(girder '{.spec.template.spec.imagePullSecrets[0].name}')
ca=$(girder '{.spec.template.spec.volumes[?(@.name=="ca")].configMap.name}')
hosts=$(girder '{.spec.template.spec.hostAliases}')
[[ $image && $pull && $ca ]] || { echo "cannot read the girder Deployment" >&2; exit 1; }
"${k[@]}" create configmap sectest-s5 --from-file="$here/s5.py" --dry-run=client -o yaml |
  "${k[@]}" apply "${dry[@]}" -f -
sed -e "s|__IMAGE__|$image|g" -e "s|__PULL_SECRET__|$pull|" -e "s|__CA__|$ca|" \
    -e "s|__HOST_ALIASES__|${hosts:-[]}|" "$here/job.yaml" | "${k[@]}" apply "${dry[@]}" -f -
echo "job/sectest-s5"
