#!/bin/bash
# Costruisce le immagini del progetto col nome <REGISTRY>/<nome>:<TAG>; con --push le carica (docker login prima).
# Uso: REGISTRY=harbor.neurogirder.internal/neurogirder [OVERLAY=minikube] deploy/k8s/build.sh [--push|--tag-only|--cluster [mriqc-worker|freesurfer-worker|lstai-worker ...]]
# --cluster: costruisce nel pod BuildKit del cluster e carica in Harbor (components/build/, docs/build-nel-cluster.md).
set -euo pipefail
cd "$(dirname "$0")/../.."
: "${REGISTRY:?es. harbor.neurogirder.internal/neurogirder}"
# commit corto, "-dirty" se l'albero ha modifiche (anche file non tracciati)
# trame-app/ e' fuori dalle immagini e ha modifiche locali non legate al deploy: non rende sporco il tag
TAG=${TAG:-$(git rev-parse --short HEAD)$([ -z "$(git status --porcelain -- . ':!trame-app')" ] || echo -dirty)}
MODE=${1:-}
[ $# -eq 0 ] || shift
if [ "$MODE" = --push ] || [ "$MODE" = --cluster ]; then
    [[ $TAG != *-dirty ]] || { echo "albero sporco ($TAG): commit prima di $MODE" >&2; exit 1; }
    : "${OVERLAY:?con $MODE indicare OVERLAY, il nome dell overlay del cluster di destinazione}"
fi
[ $# -eq 0 ] || [ "$MODE" = --cluster ] || { echo "nomi di tool solo con --cluster: $*" >&2; exit 2; }
OVERLAY=${OVERLAY:-minikube}
# con --cluster <tool> si costruiscono solo i tool: il tag di girder, web, validator e dnsmasq non cambia
if [ $# -eq 0 ]; then
    mkdir -p "deploy/k8s/overlays/$OVERLAY/tag"
    { printf 'apiVersion: kustomize.config.k8s.io/v1alpha1\nkind: Component\nimages:\n'
      for n in girder web bids-validator-worker dnsmasq; do
          echo "  - {name: $n, newTag: \"$TAG\"}"
      done; } > "deploy/k8s/overlays/$OVERLAY/tag/kustomization.yaml"
fi
[ "$MODE" = --tag-only ] && exit 0

if [ "$MODE" = --cluster ]; then
    # il token di Harbor lo chiede il client (questa macchina), con la CA interna; i blob partono dal pod
    export SSL_CERT_FILE="$PWD/deploy/k8s/overlays/$OVERLAY/certs/ca.crt"
    B=(docker buildx build --builder neurogirder --platform linux/amd64 --provenance=false --push)
    BASE="$REGISTRY/girder-base:$TAG"  # BuildKit non vede le immagini del Docker locale: la base passa da Harbor
else
    B=(docker build)
    BASE=neurogirder/girder-base
fi

# immagini dei tool, grandi: solo a richiesta, col tag della versione del tool (come negli overlay)
if [ "$MODE" = --cluster ] && [ $# -gt 0 ]; then
    for n in "$@"; do
        case $n in
            mriqc-worker) "${B[@]}" -t "$REGISTRY/$n:26.1.1" -f hive-worker/mriqc.Dockerfile . ;;
            freesurfer-worker) "${B[@]}" -t "$REGISTRY/$n:8.1.0" -f freesurfer-worker/Dockerfile.push . ;;
            lstai-worker) "${B[@]}" -t "$REGISTRY/$n:1.2.0" -f lst-worker/Dockerfile.push . ;;
            *) echo "immagine sconosciuta: $n" >&2; exit 2 ;;
        esac
    done
    exit 0
fi

"${B[@]}" -t "$BASE" -f Dockerfile .
"${B[@]}" -t "$REGISTRY/girder:$TAG" --build-arg "BASE=$BASE" -f deploy/k8s/Dockerfile .
"${B[@]}" -t "$REGISTRY/web:$TAG" -f deploy/k8s/components/web/Dockerfile .
"${B[@]}" -t "$REGISTRY/bids-validator-worker:$TAG" -f bids-validator-worker/Dockerfile .
"${B[@]}" -t "$REGISTRY/dnsmasq:$TAG" deploy/k8s/components/dnsmasq

[ "$MODE" = --push ] || [ "$MODE" = --cluster ] || exit 0
if [ "$MODE" = --push ]; then
    for n in girder web bids-validator-worker dnsmasq; do docker push "$REGISTRY/$n:$TAG"; done
fi
# immagini infrastrutturali: stessi tag degli overlay
# fissate per digest; il nome in Harbor resta nome:tag
for i in mongo:7.0@sha256:3210401160ca092340cc794e2c26a428032b9b7b17cefc96a7e347d894bb1e02 \
         redis:7-alpine@sha256:7f7d30b7fdd09467bac58198a1f166dd69789d348d4fe859cccb20e0cf287fbe \
         rabbitmq:3-management-alpine@sha256:606d8c0d6b3c18d1da9afc53bc7cdb2a8d5486df91b5a9830e9e07626c9ae281 \
         postgres:17-alpine@sha256:84962f84a57fd2e6333de040999ad81cb6497e10bbf428579955fec06c5db325 \
         quay.io/keycloak/keycloak:26.4@sha256:9409c59bdfb65dbffa20b11e6f18b8abb9281d480c7ca402f51ed3d5977e6007; do
    t=${i%@*}
    if [ "$MODE" = --cluster ]; then
        echo "FROM $i" | "${B[@]}" -t "$REGISTRY/${t##*/}" -  # copia dal registry pubblico, strati invariati
    else
        docker pull "$i"
        docker tag "$i" "$REGISTRY/${t##*/}"
        docker push "$REGISTRY/${t##*/}"
    fi
done
