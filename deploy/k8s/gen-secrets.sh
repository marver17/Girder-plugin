#!/bin/bash
# Genera i segreti di un overlay: .env (password), certs/ (CA interna e certificato server), registry.json.
# Idempotente: cio' che esiste non viene rigenerato. Tutto e' ignorato da git.
# IP dell'Ingress cambiato: la CA vale solo per quell'IP, va cancellata tutta certs/ (e ridistribuito ca.crt),
# INGRESS_IP corretto in .env, poi riapplicare. NON cancellare .env se ci sono gia' dati: Mongo, RabbitMQ e
# PostgreSQL (PV Retain) tengono le password con cui sono nati.
# Uso: REGISTRY_HOST=harbor.neurogirder.internal REGISTRY_USER=... REGISTRY_PASSWORD=... \
#        deploy/k8s/gen-secrets.sh <overlay> <IP dell'Ingress>
set -euo pipefail
umask 077
dir="$(dirname "$0")/overlays/${1:?overlay}"
ip=${2:?IP dell\'Ingress (SAN di riserva)}
DOMAIN=${DOMAIN:-neurogirder.internal}
rnd() { openssl rand -hex 24; }  # hex: finisce dentro le URI senza escape

if [ ! -f "$dir/.env" ]; then
    mongo=$(rnd); rabbit=$(rnd)
    cat > "$dir/.env" <<END
INGRESS_IP=$ip
MONGO_PASSWORD=$mongo
MONGO_ROOT_PASSWORD=$(rnd)
RABBITMQ_PASS=$rabbit
GIRDER_MONGO_URI=mongodb://girder:$mongo@mongodb:27017/girder?authSource=admin
CELERY_RESULT_BACKEND=mongodb://girder:$mongo@mongodb:27017/girder?authSource=admin
CELERY_BROKER_URL=amqp://girder:$rabbit@rabbitmq:5672//
BROKER_URL=amqp://girder:$rabbit@rabbitmq:5672//
GIRDER_ADMIN_PASSWORD=$(rnd)
BIDS_VALIDATOR_WORKER_SECRET=$(rnd)
DIADEMA_WORKER_SECRET=$(rnd)
FREESURFER_WORKER_SECRET=$(rnd)
LSTAI_WORKER_SECRET=$(rnd)
KEYCLOAK_ADMIN_PASSWORD=$(rnd)
KEYCLOAK_DB_PASSWORD=$(rnd)
END
    echo "creato $dir/.env"
fi

mkdir -p "$dir/certs"
c="$dir/certs"
if [ ! -f "$c/ca.crt" ]; then
    openssl req -x509 -newkey rsa:4096 -nodes -keyout "$c/ca.key" -out "$c/ca.crt" -days 3650 \
        -subj "/O=NeuroGirder/CN=NeuroGirder Internal CA" \
        -addext "basicConstraints=critical,CA:TRUE,pathlen:0" \
        -addext "nameConstraints=critical,permitted;DNS:$DOMAIN,permitted;IP:$ip/255.255.255.255" -addext "keyUsage=critical,keyCertSign,cRLSign" 2>/dev/null
fi
if [ ! -f "$c/tls.crt" ]; then
    ext=$(mktemp)
    printf 'subjectAltName=DNS:girder.%s,DNS:keycloak.%s,DNS:harbor.%s,IP:%s\nextendedKeyUsage=serverAuth\nkeyUsage=critical,digitalSignature,keyEncipherment\nbasicConstraints=CA:FALSE\n' \
        "$DOMAIN" "$DOMAIN" "$DOMAIN" "$ip" > "$ext"
    openssl req -newkey rsa:2048 -nodes -keyout "$c/tls.key" -out "$c/tls.csr" -subj "/CN=girder.$DOMAIN" 2>/dev/null
    openssl x509 -req -in "$c/tls.csr" -CA "$c/ca.crt" -CAkey "$c/ca.key" -CAcreateserial -out "$c/tls.crt" \
        -days 825 -extfile "$ext" 2>/dev/null
    rm "$c/tls.csr" "$ext"
    echo "creati i certificati in $c"
fi

# registry.json: rilanciare con le credenziali di pull (robot account) di Harbor
if [ ! -f "$dir/registry.json" ] && [ -n "${REGISTRY_PASSWORD:-}" ]; then
    : "${REGISTRY_HOST:?}" "${REGISTRY_USER:?}"
    printf '{"auths":{"%s":{"auth":"%s"}}}\n' "$REGISTRY_HOST" \
        "$(printf '%s:%s' "$REGISTRY_USER" "$REGISTRY_PASSWORD" | base64 -w0)" > "$dir/registry.json"
    echo "creato $dir/registry.json"
fi
