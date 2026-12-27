#!/bin/bash
# Build del frontend per tutti i plugin con web_client.
# Da eseguire UNA VOLTA prima di docker compose up (o dopo modifiche ai file JS).
#
# Uso: bash build-frontend.sh
#      bash build-frontend.sh bids_hive   (solo un plugin)

set -e

WORKSPACE="$(cd "$(dirname "$0")" && pwd)"

# lint prima della build, se ESLint e' installato (tools/lint): un nome non definito ferma la build (#51)
if [ -x "$WORKSPACE/tools/lint/node_modules/.bin/eslint" ]; then
    bash "$WORKSPACE/lint-frontend.sh"
fi

PLUGINS=(
    "nifti_viewer"
    "bids_hive"
    "bids_import"
    "oauth2"
)

build_plugin() {
    local plugin="$1"
    local web_dir="$WORKSPACE/$plugin/girder_$(echo "$plugin" | tr '-' '_')/web_client"

    # Cerca la web_client anche con nomi leggermente diversi
    if [ ! -d "$web_dir" ]; then
        web_dir=$(find "$WORKSPACE/$plugin" -maxdepth 2 -name "web_client" -type d | head -1)
    fi

    if [ -z "$web_dir" ] || [ ! -f "$web_dir/package.json" ]; then
        echo "  ⚠  $plugin: nessuna web_client trovata, skip"
        return
    fi

    echo "──── Build $plugin ──────────────────────────────────────────────"
    echo "     $web_dir"
    cd "$web_dir"
    npm install --no-audit --no-fund
    npm run build
    echo "  ✓  $plugin OK"
}

if [ -n "$1" ]; then
    build_plugin "$1"
else
    for plugin in "${PLUGINS[@]}"; do
        build_plugin "$plugin"
    done
fi

echo ""
echo "✓ Build frontend completata."
