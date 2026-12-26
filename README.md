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
| `render.yaml` | Free demo Blueprint: dashboard, API and dedicated voice service |
| `deploy/render.production.yaml` | Production: four paid Render services |
| `deploy/render.demo.yaml` | Four-service paid demo Blueprint |
| `deploy/` | Demo Blueprint, setup, packaging and key-rotation scripts |
| `docs/` | Product, architecture, database, deployment, security, compliance, ownership, demo and test documents |

## Current demo direction: local Dograh

The selected demo direction is **self-hosted Dograh on the operator's Windows laptop with Docker Desktop; no VPS is required**. This repository contains ESTARA's property, lead, sales, and claim-validation capabilities. The authenticated Dograh-to-ESTARA tool bridge is implemented in the ESTARA API, but it has not yet been executed against the Dograh instance or live-tested. The existing Pipecat runtime remains in the codebase and is not yet removed or replaced. The old Render blueprints are reference deployment files, not the selected local demo deployment.

Use [docs/DOGRAH_ESTARA_INTEGRATION.md](docs/DOGRAH_ESTARA_INTEGRATION.md) for the four HTTP tools, token setup, workflow instructions, and verification checklist. Use the upstream [RapidX Voice Agent Stack](https://github.com/toprmrproducer/rapidx-voice-agent-stack) repository as the source of truth for Dograh's current Docker Compose commands and ports. Do not copy secrets into this repository.

The local browser voice demo does not need a public endpoint. Real inbound phone calls are a separate test and require a secure public HTTPS/WSS route (for example, a temporary tunnel) plus a configured carrier. Do not describe phone calling as working until a real external call passes the acceptance checks.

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
3. **Voice agents:** create an agent and test its conversation.
4. **Integrations:** connect Deepgram and Rumik Silk for live browser conversations. Add a Groq, OpenAI or Gemini model under AI models.
5. **Phone calls (optional):** connect a telephone provider and assign a number. Browser conversations do not need a phone number.

To deploy the free demo, use Render's **New > Blueprint** and connect this repository. Render reads the root `render.yaml`; it creates the dashboard, API and a dedicated voice service. Free services sleep when idle, so the first connection may take time to wake. Follow [docs/DEMO_GUIDE.md](docs/DEMO_GUIDE.md) for Supabase and provider setup. The paid four-service production Blueprint is at `deploy/render.production.yaml`.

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
