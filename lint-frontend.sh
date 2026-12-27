#!/bin/bash
# ESLint sui web client dei plugin e sull'app web/ (#51): nomi non definiti e variabili inutilizzate. Solo sviluppo e revisione.
# Uso: bash lint-frontend.sh [file o cartelle]   (installazione una volta: cd tools/lint && npm ci)
set -e
cd "$(dirname "$0")"
[ -x tools/lint/node_modules/.bin/eslint ] || { echo "ESLint non installato: cd tools/lint && npm ci" >&2; exit 2; }
[ $# -gt 0 ] || set -- bids_hive/girder_bids_hive/web_client nifti_viewer/girder_nifti_viewer/web_client \
    bids_import/girder_bids_import/web_client web
# vue-eslint-parser cerca espree ed eslint-scope dalla cartella corrente: senza NODE_PATH prende quelli di sistema
NODE_PATH=$PWD/tools/lint/node_modules exec tools/lint/node_modules/.bin/eslint --config tools/lint/eslint.config.js "$@"
