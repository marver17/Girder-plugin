#!/usr/bin/env bash
# Uso: run.sh <contesto kubectl> [--dry-run]
here=$(cd "$(dirname "$0")" && pwd)
exec "$here/../s-common/run.sh" "${1:?usage: run.sh <context> [--dry-run]}" s1-permissions "${2:-}"
