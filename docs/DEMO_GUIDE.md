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

**On Render:** deploy `deploy/render.demo.yaml` in BILEKSA's account, open the shell of `estara-demo-api` and run `python -m estara.demo reset`.

| Command | What it does |
| --- | --- |
| `python -m estara.demo reset` | Deletes the demo workspace and builds it again, in a few seconds |
| `python -m estara.demo call` | Plays one more simulated call, up to the visit request |
| `python -m estara.demo check` | Counts what is there |

The reset refuses to run without `DEMO_MODE=true`, or on a database that holds any other workspace.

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

For a live conversation, add a model key under AI models and use **Voice agents > Riya > Try it**. For a live phone call, connect telephony, Deepgram and Rumik with BILEKSA's own accounts.

The demo shows no pricing, included minutes, quotas, overages, provider expenses or infrastructure costs.
