#!/bin/bash
# Ruff sul Python del progetto (pyflakes e sintassi, niente stile). Solo sviluppo e revisione.
# Uso: bash lint-python.sh [file o cartelle]   (installazione una volta: cd tools/lint && uv venv .venv && uv pip install --python .venv/bin/python ruff)
set -e
cd "$(dirname "$0")"
[ -x tools/lint/.venv/bin/ruff ] || { echo "Ruff non installato: vedi lint-python.sh" >&2; exit 2; }
# trame-app sospesa e provider oauth2 esclusi (ruff.toml)
[ $# -gt 0 ] || set -- bids_hive bids_import nifti_viewer oauth2 hive-worker girder-bids-client deploy \
    freesurfer-worker lst-worker bids-validator-worker
exec tools/lint/.venv/bin/ruff check --config tools/lint/ruff.toml "$@"
