#!/bin/bash
# Costruisce le immagini del progetto col nome <REGISTRY>/<nome>:<TAG>; con --push le carica (docker login prima).
# Uso: REGISTRY=harbor.neurogirder.internal/neurogirder [OVERLAY=minikube] deploy/k8s/build.sh [--push|--tag-only]
set -euo pipefail
cd "$(dirname "$0")/../.."
: "${REGISTRY:?es. harbor.neurogirder.internal/neurogirder}"
# commit corto, "-dirty" se l'albero ha modifiche (anche file non tracciati)
# trame-app/ e' fuori dalle immagini e ha modifiche locali non legate al deploy: non rende sporco il tag
TAG=${TAG:-$(git rev-parse --short HEAD)$([ -z "$(git status --porcelain -- . ':!trame-app')" ] || echo -dirty)}
if [ "${1:-}" = --push ]; then
    [[ $TAG != *-dirty ]] || { echo "albero sporco ($TAG): commit prima di --push" >&2; exit 1; }
    : "${OVERLAY:?con --push indicare OVERLAY, il nome dell overlay del cluster di destinazione}"
fi
OVERLAY=${OVERLAY:-minikube}
mkdir -p "deploy/k8s/overlays/$OVERLAY/tag"
{ printf 'apiVersion: kustomize.config.k8s.io/v1alpha1\nkind: Component\nimages:\n'
  for n in girder bids-validator-worker dnsmasq; do
      echo "  - {name: $n, newTag: \"$TAG\"}"
  done; } > "deploy/k8s/overlays/$OVERLAY/tag/kustomization.yaml"
[ "${1:-}" = --tag-only ] && exit 0

docker build -t neurogirder/girder-base -f Dockerfile .
docker build -t "$REGISTRY/girder:$TAG" -f deploy/k8s/Dockerfile .
docker build -t "$REGISTRY/bids-validator-worker:$TAG" -f bids-validator-worker/Dockerfile .

docker build -t "$REGISTRY/dnsmasq:$TAG" deploy/k8s/components/dnsmasq

[ "${1:-}" = --push ] || exit 0
docker push "$REGISTRY/girder:$TAG"
docker push "$REGISTRY/bids-validator-worker:$TAG"
docker push "$REGISTRY/dnsmasq:$TAG"
# immagini infrastrutturali: stessi tag degli overlay
# fissate per digest; il nome in Harbor resta nome:tag
for i in mongo:7.0@sha256:3210401160ca092340cc794e2c26a428032b9b7b17cefc96a7e347d894bb1e02 \
         redis:7-alpine@sha256:7f7d30b7fdd09467bac58198a1f166dd69789d348d4fe859cccb20e0cf287fbe \
         rabbitmq:3-management-alpine@sha256:606d8c0d6b3c18d1da9afc53bc7cdb2a8d5486df91b5a9830e9e07626c9ae281 \
         postgres:17-alpine@sha256:84962f84a57fd2e6333de040999ad81cb6497e10bbf428579955fec06c5db325 \
         quay.io/keycloak/keycloak:26.4@sha256:9409c59bdfb65dbffa20b11e6f18b8abb9281d480c7ca402f51ed3d5977e6007; do
    t=${i%@*}
    docker pull "$i"
    docker tag "$i" "$REGISTRY/${t##*/}"
    docker push "$REGISTRY/${t##*/}"
done
