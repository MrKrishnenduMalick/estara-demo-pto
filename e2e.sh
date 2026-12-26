#!/usr/bin/env bash
# Browser tests against the whole system: ./e2e.sh   (needs PostgreSQL, the backend venv and `npm ci` done)
set -euo pipefail
cd "$(dirname "$0")"
ADMIN="${TEST_ADMIN_DATABASE_URL:-postgresql://postgres:postgres@localhost/postgres}"
BASE="${ADMIN%/*}"; HOST="${BASE#*@}"
psql "$ADMIN" -qc "drop database if exists estara_e2e with (force)" -c "create database estara_e2e"
export ENVIRONMENT=test APP_DB_PASSWORD=apppass MIGRATION_DATABASE_URL="$BASE/estara_e2e" DATABASE_URL="postgresql://estara_app:apppass@$HOST/estara_e2e" STORAGE_DIR="$(mktemp -d)" WEB_PROXY_SECRET=e2e-secret PLATFORM_ADMIN_EMAILS=boss@example.com
export API_URL=http://127.0.0.1:8000 NEXT_PUBLIC_API_URL=http://localhost:8000 NEXT_PUBLIC_WEB_URL=http://localhost:3000 NEXT_PUBLIC_VOICE_URL=http://localhost:8001 INSECURE_COOKIES=1 HOSTNAME=127.0.0.1 PORT=3000
(cd backend && python -m alembic upgrade head)
[ "${SKIP_BUILD:-}" ] || (cd frontend && npm run build)
(cd frontend && cp -r public .next/standalone/ && mkdir -p .next/standalone/.next && cp -r .next/static .next/standalone/.next/)
(cd backend && exec python -W ignore -m tests.e2e_server) > "${E2E_LOG:-/tmp/estara-e2e.log}" 2>&1 & A=$!
(cd frontend && exec node .next/standalone/server.js) > /tmp/estara-web.log 2>&1 & B=$!
trap 'kill $A $B 2>/dev/null || true; wait 2>/dev/null || true' EXIT
for _ in $(seq 60); do curl -fs localhost:8000/health >/dev/null && curl -fs localhost:3000/login >/dev/null && break; sleep 1; done
cd frontend && node e2e/flows.mjs
