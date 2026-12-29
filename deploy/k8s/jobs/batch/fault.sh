#!/usr/bin/env bash
# Uso: fault.sh <contesto> c6|c7|c8. Un guasto solo, con batch_run.py gia' in corso.
#   c6: uccide di colpo un pod MRIQC con un job; c7: gli toglie la rete per 8 minuti (sopra la lease di 300 s) e poi
#   la ridà; c8: riavvia Girder e aspetta che torni.
set -euo pipefail
context=${1:?usage: fault.sh <context> c6|c7|c8}
k=(kubectl --context "$context" -n neurogirder)
busy() {
  "${k[@]}" get pods -l app=mriqc-pull -o \
    jsonpath='{range .items[*]}{.metadata.name} {.status.containerStatuses[0].ready} {.status.phase}{"\n"}{end}' |
    awk '$2=="true" && $3=="Running"{print $1; exit}'
}
case ${2:-} in
  c6) pod=$(busy); [[ $pod ]] || { echo "no busy pod" >&2; exit 1; }
      date -u +%T; "${k[@]}" delete pod "$pod" --grace-period=0 --force ;;
  c7) pod=$(busy); [[ $pod ]] || { echo "no busy pod" >&2; exit 1; }
      trap '"${k[@]}" label pod "$pod" app=mriqc-pull --overwrite; "${k[@]}" delete netpol fault-c7 --ignore-not-found' EXIT
      # il pod cambia etichetta: perde la policy del worker (e con lei l'uscita verso l'Ingress)
      "${k[@]}" apply -f - <<YAML
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata: {name: fault-c7}
spec: {podSelector: {matchLabels: {app: fault-c7}}, policyTypes: [Ingress, Egress]}
YAML
      date -u +%T; "${k[@]}" label pod "$pod" app=fault-c7 --overwrite
      sleep "${OFFLINE:-480}"; date -u +%T; echo "network restored to $pod" ;;
  c8) date -u +%T; "${k[@]}" rollout restart deployment/girder
      "${k[@]}" rollout status deployment/girder --timeout=600s; date -u +%T ;;
  *) echo "usage: fault.sh <context> c6|c7|c8" >&2; exit 2 ;;
esac
