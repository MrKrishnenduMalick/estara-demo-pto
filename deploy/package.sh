#!/usr/bin/env bash
# Makes the release ZIP from this folder, leaving out everything local, and stops if a secret is found.
set -euo pipefail
cd "$(dirname "$0")/.."
OUT="$(realpath -m "${1:-../ESTARA-Final.zip}")"
python3 deploy/check_secrets.py
rm -f "$OUT"
cd ..; NAME="$(basename "$OLDPWD")"
zip -qr "$OUT" "$NAME" -x '*/node_modules/*' '*/.next/*' '*/.venv/*' '*/venv/*' '*/__pycache__/*' '*.pyc' '*/.pytest_cache/*' '*/.ruff_cache/*' '*/.import_linter_cache/*' '*.tsbuildinfo' '*/next-env.d.ts' '*/backend/data/*' '*/.env' '*/.git/*' '*.dump' '*.log' '*/.DS_Store'
unzip -tq "$OUT"
