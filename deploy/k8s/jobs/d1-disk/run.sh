#!/usr/bin/env bash
# Uso: run.sh <contesto kubectl> <StorageClass con reclaimPolicy Delete> [--dry-run]
set -euo pipefail
context=${1:?usage: run.sh <context> <storageclass> [--dry-run]}
class=${2:?usage: run.sh <context> <storageclass> [--dry-run]}
dry=()
case ${3:-} in "") ;; --dry-run) dry=(--dry-run=server) ;; *) echo "unknown option: $3" >&2; exit 2 ;; esac
here=$(cd "$(dirname "$0")" && pwd)
k=(kubectl --context "$context" -n neurogirder)

# Retain lascerebbe un volume orfano nella quota
policy=$(kubectl --context "$context" get storageclass "$class" -o jsonpath='{.reclaimPolicy}')
[[ $policy == Delete ]] || { echo "StorageClass $class: reclaimPolicy is not Delete" >&2; exit 1; }

girder() { "${k[@]}" get deployment girder -o jsonpath="$1"; }
image=$(girder '{.spec.template.spec.containers[0].image}')
pull=$(girder '{.spec.template.spec.imagePullSecrets[0].name}')
[[ $image && $pull ]] || { echo "cannot read the girder Deployment" >&2; exit 1; }

"${k[@]}" create configmap d1-disk-script --from-file="$here/d1_disk.py" --dry-run=client -o yaml |
  "${k[@]}" apply "${dry[@]}" -f -
sed -e "s|__IMAGE__|$image|" -e "s|__PULL_SECRET__|$pull|" -e "s|__STORAGE_CLASS__|$class|" "$here/job.yaml" |
  "${k[@]}" apply "${dry[@]}" -f -
