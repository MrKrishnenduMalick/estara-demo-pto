# Demo guide

The demo is a separate BILEKSA installation with its own database. Everybody, every home and every price in it is fictional.

## What it holds after a reset

- One workspace, **Shorobor Homes (demo)**, with one project, Shorobor Residences in New Town, Kolkata
- 40 homes from `backend/samples/demo-inventory.csv`: 26 available, 6 held, 8 sold, each with price and status history
- One approved project document, visiting times for two weeks, one voice agent
- Four accounts: `owner`, `manager`, `sales1` and `sales2` at `demo.estara.example`
- Two finished **simulated** calls, one visit confirmed and one waiting

## Set it up

**On a computer:** follow the README with a new, empty database, then:

```bash
set -a; . ./.env; set +a
export DEMO_MODE=true DEMO_PASSWORD='choose twelve or more characters'
cd backend && ../.venv/bin/python -m estara.demo reset
```

**On Render (free demo):** create a Blueprint from the repository's root `render.yaml`. It creates three Free web services: dashboard, API and a dedicated voice runtime. The API runs migrations and initializes the fictional demo on first startup. Set the Supabase values, database URLs, `APP_DB_PASSWORD`, `DEMO_PASSWORD` (12+ characters), and `PLATFORM_ADMIN_EMAILS` when Render prompts you. The `ensure` step runs on startup but never resets existing demo data. No Render Shell is needed. Free services sleep when idle; the first voice connection may need time to wake.

**Paid demo:** `deploy/render.demo.yaml` remains the four-service paid option. Do not use it if you do not want to add a payment method.

| Command | What it does |
| --- | --- |
| `python -m estara.demo ensure` | Creates the demo only when the database is empty; safe to run at startup |
| `python -m estara.demo reset` | Deletes the demo workspace and builds it again, in a few seconds |
| `python -m estara.demo call` | Plays one more simulated call, up to the visit request |
| `python -m estara.demo check` | Counts what is there |

The reset refuses to run without `DEMO_MODE=true`, or on a database that holds any other workspace. The free Blueprint uses three Free web services and has no separate Render worker. It does include the dedicated live voice service. Free services sleep after 15 minutes without traffic, can take about a minute to wake, and share the workspace's free instance-hour allowance. This is a demo deployment, not production hosting.

## Showing it

1. Reset before the meeting and sign in as `manager`.
2. **Overview:** calls, leads, and one visit waiting for a person.
3. Play a call: `python -m estara.demo call`. Refresh. A new caller, lead and visit request appear.
4. **Calls:** open it. Read the conversation, then the Actions and Evidence tabs.
5. **Leads:** open the caller. Show what they want, the homes that fit and why, and the score with its reasons.
6. **Site visits:** press Review, choose a salesperson, press Confirm. This is the step only a person can take.
7. **Inventory:** Photos and history shows every price a home has had.

## Be clear about what is simulated

The simulated call runs the real CRM, matching, visiting-time and claim-gate code. **Its words are scripted, and no phone, speech or language-model provider takes part.** Call quality therefore shows no reply times for it.

For a real browser conversation, connect Deepgram and Rumik Silk under **Integrations**, add a model key under **AI models**, then open **Voice agents > Riya > Try it** and press **Start Conversation**. Speak through your laptop microphone; the browser connects to the dedicated voice service and uses the same live agent runtime, LLM and CRM tools. No telephone number is needed. For inbound phone calls, additionally connect a telephony provider and assign a number.

The demo shows no pricing, included minutes, quotas, overages, provider expenses or infrastructure costs.
