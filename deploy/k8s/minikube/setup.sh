#!/bin/bash
# Prepara il profilo minikube di prova: certificato di default dell'Ingress, Harbor, immagini.
# Idempotente; da rilanciare dopo ogni `minikube start` (il nodo perde /etc/hosts).
# Uso: deploy/k8s/minikube/setup.sh   (le immagini del progetto si costruiscono prima: ../build.sh)
set -euo pipefail
cd "$(dirname "$0")/.."
P=${PROFILE:-neurogirder}
REG=harbor.neurogirder.internal/neurogirder
tagfile=overlays/minikube/tag/kustomization.yaml
[ -f $tagfile ] || { echo "manca $tagfile: lanciare prima ../build.sh" >&2; exit 1; }
TAG=$(sed -n 's/.*name: girder, newTag: "\(.*\)".*/\1/p' $tagfile)
k() { kubectl --context "$P" "$@"; }
node() { minikube -p "$P" ssh -- "$@"; }
IP=$(minikube -p "$P" ip)

./gen-secrets.sh minikube "$IP"
d=overlays/minikube

# certificato di default (accesso per IP)
k -n ingress-nginx get deploy ingress-nginx-controller -o yaml | grep -q default-ssl-certificate ||
    k -n ingress-nginx patch deploy ingress-nginx-controller --type=json -p \
    '[{"op":"add","path":"/spec/template/spec/containers/0/args/-","value":"--default-ssl-certificate=neurogirder/tls"}]'
k -n ingress-nginx rollout status deploy/ingress-nginx-controller --timeout=300s

# nodo: containerd risolve Harbor e si fida della CA
node "grep -q harbor.neurogirder.internal /etc/hosts || echo '$IP harbor.neurogirder.internal' | sudo tee -a /etc/hosts >/dev/null"
minikube -p "$P" cp $d/certs/ca.crt "$P:/etc/containerd/certs.d/harbor.neurogirder.internal/ca.crt"
node "printf 'server = \"https://harbor.neurogirder.internal\"\n[host.\"https://harbor.neurogirder.internal\"]\n  ca = \"/etc/containerd/certs.d/harbor.neurogirder.internal/ca.crt\"\n' | sudo tee /etc/containerd/certs.d/harbor.neurogirder.internal/hosts.toml >/dev/null"

# cartelle dei dati (components/local-storage) e Harbor di prova
# il bind del nodo esiste anche se l'host non ha rimontato il disco (cartella vuota sul disco di sistema): solo il
# marcatore scritto alla prima preparazione dimostra che e' il disco giusto
if [ "${NEUROGIRDER_NEW_DISK:-}" = 1 ]; then
    node "mountpoint -q /mnt/neurogirder && sudo touch /mnt/neurogirder/.neurogirder-disk"
fi
node "test -f /mnt/neurogirder/.neurogirder-disk" || {
    echo "/mnt/neurogirder non e' il disco dei dati: rimontare il disco sull'host e ricreare il profilo con" \
         "--mount-string; solo per un disco nuovo e vuoto rilanciare con NEUROGIRDER_NEW_DISK=1" >&2
    exit 1; }
minikube -p "$P" cp prepare-node.sh "$P:/tmp/prepare-node.sh"
node "sudo sh /tmp/prepare-node.sh"
HARBOR_ALLOW=10.244.0.0/16,192.168.49.0/24 components/harbor/install.sh "$P" minikube --local-storage

PW=$(cat $d/.harbor-admin)
api() { curl -sS --cacert $d/certs/ca.crt --resolve "harbor.neurogirder.internal:443:$IP" \
    -K <(echo "user = \"admin:$PW\"") -H 'Content-Type: application/json' "$@"; }
H=https://harbor.neurogirder.internal/api/v2.0
api -o /dev/null "$H/projects" -d '{"project_name":"neurogirder","metadata":{"public":"false"}}'  # 409 se c'e'
if [ ! -f $d/registry.json ]; then
    robot=$(api "$H/robots" -d '{"name":"pull","duration":-1,"level":"project","permissions":[{"kind":"project","namespace":"neurogirder","access":[{"resource":"repository","action":"pull"}]}]}')
    REGISTRY_HOST=harbor.neurogirder.internal \
    REGISTRY_USER=$(python3 -c 'import json,sys;print(json.load(sys.stdin)["name"])' <<<"$robot") \
    REGISTRY_PASSWORD=$(python3 -c 'import json,sys;print(json.load(sys.stdin)["secret"])' <<<"$robot") \
        ./gen-secrets.sh minikube "$IP"
fi
[ -f $d/registry.json ] || {
    echo "manca $d/registry.json: il robot account 'pull' esiste gia' o Harbor non risponde. Cancellarlo da Harbor e rilanciare." >&2
    exit 1
}

# immagini: docker dell'host -> containerd del nodo -> Harbor, poi via dal nodo (i pod le tirano da Harbor)
push() { # <origine docker> <nome:tag in Harbor>
    local repo=${2%:*} tag=${2##*:}
    # si salta solo se in Harbor c'e' la stessa immagine (digest della configurazione), non solo lo stesso tag
    if ! docker image inspect "$1" >/dev/null 2>&1; then
        # gia' in Harbor e non sull'host: non si riscarica
        ! api -f -o /dev/null "$H/projects/neurogirder/repositories/$repo/artifacts/$tag" 2>/dev/null || return 0
        docker pull -q "$1"
    fi
    remote=$(api -f -H 'Accept: application/vnd.oci.image.manifest.v1+json, application/vnd.docker.distribution.manifest.v2+json' \
        "https://harbor.neurogirder.internal/v2/neurogirder/$repo/manifests/$tag" 2>/dev/null |
        python3 -c 'import json,sys;print(json.load(sys.stdin)["config"]["digest"])' 2>/dev/null || true)
    [ "$remote" != "$(docker image inspect -f '{{.Id}}' "$1")" ] || return 0
    docker tag "$1" "$REG/$2"
    minikube -p "$P" image load "$REG/$2"
    node "sudo ctr -n k8s.io images push --platform linux/amd64 --hosts-dir /etc/containerd/certs.d -u 'admin:$PW' $REG/$2 >/dev/null && sudo ctr -n k8s.io images rm $REG/$2 >/dev/null"
    [ "$1" = "$REG/$2" ] || docker rmi "$REG/$2" >/dev/null
    rm -rf "${MINIKUBE_HOME:-$HOME}/.minikube/cache/images/"*"/${REG%%/*}"  # copie di `image load`: GB
    echo "in Harbor: $REG/$2"
}
push "$REG/girder:$TAG" "girder:$TAG"
push "$REG/bids-validator-worker:$TAG" "bids-validator-worker:$TAG"
push "$REG/dnsmasq:$TAG" "dnsmasq:$TAG"
for i in mongo:7.0@sha256:3210401160ca092340cc794e2c26a428032b9b7b17cefc96a7e347d894bb1e02 \
         redis:7-alpine@sha256:7f7d30b7fdd09467bac58198a1f166dd69789d348d4fe859cccb20e0cf287fbe \
         rabbitmq:3-management-alpine@sha256:606d8c0d6b3c18d1da9afc53bc7cdb2a8d5486df91b5a9830e9e07626c9ae281 \
         postgres:17-alpine@sha256:84962f84a57fd2e6333de040999ad81cb6497e10bbf428579955fec06c5db325 \
         quay.io/keycloak/keycloak:26.4@sha256:9409c59bdfb65dbffa20b11e6f18b8abb9281d480c7ca402f51ed3d5977e6007; do
    t=${i%@*}
    push "$i" "${t##*/}"
done
