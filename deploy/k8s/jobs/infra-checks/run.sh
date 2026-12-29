#!/usr/bin/env bash
# Uso: run.sh <contesto kubectl> [--dry-run]. I4 (elenco immagini), poi I2 e I5 da un pod effimero, cancellato alla
# fine. Solo letture e connessioni.
set -euo pipefail
context=${1:?usage: run.sh <context> [--dry-run]}
dry=()
case ${2:-} in "") ;; --dry-run) dry=(--dry-run=server) ;; *) echo "unknown option: $2" >&2; exit 2 ;; esac
here=$(cd "$(dirname "$0")" && pwd)
k=(kubectl --context "$context" -n neurogirder)

nodes=$(mktemp); trap 'rm -f "$nodes"' EXIT
"${k[@]}" get nodes -o json > "$nodes"
"${k[@]}" get pods,scaledjobs -o json | python3 -B "$here/images.py" "$nodes"

girder() { "${k[@]}" get deployment girder -o jsonpath="$1"; }
image=$(girder '{.spec.template.spec.containers[0].image}')
pull=$(girder '{.spec.template.spec.imagePullSecrets[0].name}')
ca=$(girder '{.spec.template.spec.volumes[?(@.name=="ca")].configMap.name}')
hosts=$(girder '{.spec.template.spec.hostAliases}')

"${k[@]}" create configmap infra-probe --from-file="$here/probe.py" --dry-run=client -o yaml |
  "${k[@]}" apply "${dry[@]}" -f -
# app=mriqc-pull: stesse NetworkPolicy di un worker (un pod nudo non e' adottato da KEDA)
"${k[@]}" apply "${dry[@]}" -f - <<YAML
apiVersion: v1
kind: Pod
metadata: {name: infra-probe, labels: {app: mriqc-pull}}
spec:
  restartPolicy: Never
  automountServiceAccountToken: false
  enableServiceLinks: false
  imagePullSecrets: [{name: $pull}]
  hostAliases: ${hosts:-[]}
  securityContext: {runAsNonRoot: true, runAsUser: 1000, seccompProfile: {type: RuntimeDefault}}
  containers:
    - name: probe
      image: $image
      command: [python3, -B, /opt/probe/probe.py]
      securityContext: {allowPrivilegeEscalation: false, readOnlyRootFilesystem: true, capabilities: {drop: [ALL]}}
      resources: {requests: {cpu: 10m, memory: 64Mi}, limits: {cpu: 500m, memory: 128Mi}}
      volumeMounts:
        - {name: script, mountPath: /opt/probe}
        - {name: ca, mountPath: /ca, readOnly: true}
  volumes:
    - {name: script, configMap: {name: infra-probe}}
    - {name: ca, configMap: {name: $ca}}
YAML
[[ ${#dry[@]} -eq 0 ]] || exit 0
trap 'rm -f "$nodes"; "${k[@]}" delete pod/infra-probe configmap/infra-probe --wait=false >/dev/null' EXIT
for _ in $(seq 60); do
  phase=$("${k[@]}" get pod infra-probe -o jsonpath='{.status.phase}')
  [[ $phase == Succeeded || $phase == Failed ]] && break
  sleep 3
done
"${k[@]}" logs infra-probe
[[ $phase == Succeeded ]]
