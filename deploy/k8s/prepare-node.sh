#!/bin/sh
# Da eseguire SUL NODO (root) prima del deploy con components/local-storage (e Harbor opzionale).
# I pod non girano come root e fsGroup non vale sui volumi hostPath: il proprietario si da' qui.
set -eu
base=${1:-/data/neurogirder}
for d in assetstore mongodb rabbitmq keycloak-db freesurfer harbor/registry harbor/jobservice harbor/database harbor/redis; do
    mkdir -p "$base/$d"
done
chown 1000:1000 "$base/assetstore"                          # utente girder
chown -R 999:999 "$base/mongodb"
chown -R 100:101 "$base/rabbitmq"
chown -R 70:70 "$base/keycloak-db"
chown 999:999 "$base/freesurfer" "$base/harbor/redis" "$base/harbor/database"  # harbor: redis e postgres
chown 10000:10000 "$base/harbor/registry" "$base/harbor/jobservice"
