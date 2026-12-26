#!/usr/bin/env bash
# Builder nel cluster. Uso: KUBECONFIG=... builder.sh up|down|delete
# up: crea o riaccende il pod e il builder buildx "neurogirder"; down: spegne (la cache resta nel volume);
# delete: toglie tutto, cache compresa.
set -euo pipefail
: "${KUBECONFIG:?indicare il kubeconfig del cluster}"
cd "$(dirname "$0")"
NS=neurogirder-build
CTX=$(kubectl config current-context)
case "${1:-}" in
up)
    ip=$(kubectl -n harbor get svc harbor-core -o jsonpath='{.spec.clusterIP}')
    sed "s/HARBOR_CORE_IP/$ip/" buildkit.yaml | kubectl apply -f -
    kubectl -n $NS rollout status sts/buildkitd --timeout=10m
    docker buildx inspect neurogirder >/dev/null 2>&1 || docker buildx create --name neurogirder \
        --driver remote "kube-pod://buildkitd-0?namespace=$NS&context=$CTX"
    docker buildx inspect neurogirder --bootstrap
    ;;
down) kubectl -n $NS scale sts/buildkitd --replicas=0 ;;
delete)
    docker buildx rm neurogirder || true
    kubectl delete namespace $NS
    kubectl -n harbor delete networkpolicy harbor-build --ignore-not-found
    ;;
*) echo "uso: $0 up|down|delete" >&2; exit 2 ;;
esac
