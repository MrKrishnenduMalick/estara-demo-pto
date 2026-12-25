# ESTARA

**Real Estate CRM with Integrated Inbound Voice Operations.** A product of BILEKSA.

ESTARA turns incoming property enquiries into qualified sales opportunities and site visits. A caller rings your number. A voice agent answers, finds out what they need, suggests homes from your own inventory with the reason each one fits, and asks for a site visit. Your team confirms the visit in the dashboard.

Version 1 answers calls. It does not place them.

## What is in this folder

| Folder | What it is |
| --- | --- |
| `frontend/` | The dashboard (Next.js, React, TypeScript, Tailwind) |
| `backend/estara/` | API, voice runtime and worker (FastAPI, Pipecat) |
| `backend/migrations/` | Database changes, applied in order |
| `backend/samples/demo-inventory.csv` | Forty fictional homes, and an example of the import format |
| `backend/tests/`, `frontend/e2e/` | Automated and browser tests |
| `render.yaml` | Default no-card demo Blueprint: two Free web services |
| `deploy/render.production.yaml` | Production: four paid Render services |
| `deploy/render.demo.yaml` | Four-service paid demo Blueprint |
| `deploy/` | Demo Blueprint, setup, packaging and key-rotation scripts |
| `docs/` | Product, architecture, database, deployment, security, compliance, ownership, demo and test documents |

## Run it on your computer

You need Python 3.12, Node 22, PostgreSQL 16 with `pgvector`, and optionally Tesseract for scanned documents.

```bash
./deploy/setup.sh      # first run: writes .env with new secrets, then stops
# put your database addresses in .env (DATABASE_URL, MIGRATION_DATABASE_URL, APP_DB_PASSWORD)
./deploy/setup.sh      # second run: installs packages and applies the migrations
./deploy/dev.sh        # starts all four parts; open http://localhost:3000
```

Create an account, name your workspace and choose its country. Then, in the dashboard:

1. **AI models:** add a Groq, OpenAI or Gemini key.
2. **Inventory:** import a CSV or add homes.
3. **Voice agents:** create one and talk to it by text.
4. **Integrations:** connect Deepgram, Rumik Silk and your telephone company. Enter your Rumik plan's number of simultaneous calls.
5. **Phone numbers:** give the agent a number.

To deploy the no-card demo, use Render's **New > Blueprint** and connect this repository. Render reads the root `render.yaml` by default; it defines only Free web services. Follow [docs/DEMO_GUIDE.md](docs/DEMO_GUIDE.md) for Supabase setup. The paid four-service production Blueprint is at `deploy/render.production.yaml`.

To see it filled with fictional data, follow [docs/DEMO_GUIDE.md](docs/DEMO_GUIDE.md).

## Run the tests

```bash
cd backend && TEST_ADMIN_DATABASE_URL=postgresql://postgres:postgres@localhost/postgres ../.venv/bin/python -m pytest
cd frontend && npx next typegen && npm run typecheck && npm run lint && npm test
source .venv/bin/activate && (cd frontend && npx playwright install chromium) && ./e2e.sh
```

Results and what they do not cover: [docs/TEST_REPORT.md](docs/TEST_REPORT.md).

## Before real callers

No outside service has been contacted from this code yet. Every provider still needs a live check with your accounts: see [docs/INTEGRATION_STATUS.md](docs/INTEGRATION_STATUS.md) and the go-live list in [docs/DEPLOYMENT_GUIDE.md](docs/DEPLOYMENT_GUIDE.md).
