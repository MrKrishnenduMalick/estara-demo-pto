#!/usr/bin/env bash
# Starts the API, voice service, worker and dashboard on this machine. Ctrl+C stops all four.
set -euo pipefail
cd "$(dirname "$0")/.."
set -a; . ./.env; set +a
trap 'kill 0' EXIT
(cd backend && exec ../.venv/bin/uvicorn estara.entrypoints.api:app --port 8000 --reload) &
(cd backend && PORT=8001 exec ../.venv/bin/python -m estara.entrypoints.voice) &
(cd backend && exec ../.venv/bin/python -m estara.entrypoints.worker) &
(cd frontend && exec npm run dev) &
wait
