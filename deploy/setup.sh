#!/usr/bin/env bash
# Prepares a development machine: ./deploy/setup.sh   (needs Python 3.12, Node 22 and PostgreSQL with pgvector)
set -euo pipefail
cd "$(dirname "$0")/.."
command -v tesseract >/dev/null || echo "Note: tesseract is not installed, so scanned documents will not be read."
[ -f .env ] || { cp .env.example .env; python3 - <<'PY'
import pathlib, re, secrets
p = pathlib.Path(".env"); s = p.read_text()
for k in ("MASTER_KEYS", "SESSION_SECRET", "WEB_PROXY_SECRET"):
    s = re.sub(rf"^{k}=.*$", f"{k}={secrets.token_urlsafe(48)}", s, flags=re.M)
p.write_text(s)
PY
echo "Created .env. Set the database addresses in it, then run this again."; exit 0; }
python3 -m venv .venv && .venv/bin/pip install -q -r backend/requirements-dev.txt
(cd frontend && PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD=1 npm ci)
set -a; . ./.env; set +a
(cd backend && ../.venv/bin/alembic upgrade head)
echo "Ready. Start everything with ./deploy/dev.sh"
