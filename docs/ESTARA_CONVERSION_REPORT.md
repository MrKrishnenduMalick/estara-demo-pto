# Conversion report

What changed when BILEKSA's earlier voice-and-CRM codebase became ESTARA.

**Product authority.** The conversion instruction is the only copy of the locked ESTARA plan that was supplied. No separate plan document came with it.

## Kept

The parts that already worked were kept and retested: workspace separation, sign-in, roles, audit, encrypted keys, private files, the job queue, contacts and leads, scoring, deals, tasks, knowledge search with approval, the model gateway with failover, the claim gate, the Pipecat pipeline with Deepgram and Rumik Silk, the telephone adapters for incoming calls, property matching and visiting times.

## Removed from version 1

| Feature | Screens and routes | Jobs and code | Database |
| --- | --- | --- | --- |
| Outbound calls, dialling lists | Removed | Every `dial` function removed from all seven telephone adapters | New outbound call records refused; dialling tables closed |
| Marketing campaigns; Meta, Google and LinkedIn ads | Removed | Connectors removed | Closed; connections turned off |
| Attribution, tracking, ROAS | Removed | Removed | Closed |
| Website forms and landing pages | Removed | Removed | Closed; published pages set back to draft |
| Marketing automation (workflows) | Removed | Removed | Closed |
| Plans, subscriptions, invoices, usage limits, provider prices | Removed | Removed | Closed |
| Razorpay payments | Removed | Removed | Connection turned off |
| Tags, custom fields, non-property industries | Removed | Removed | Closed; every workspace is real estate |
| Models from other providers | Removed from settings | Groq, OpenAI and Gemini only | |

"Closed" means the data is kept and the application has no right to read or write it. `backend/tests/test_scope.py` proves all of this: route by route, record by record, job by job and table by table. The browser tests check that the old pages answer "not found".

`website_form` as a lead source is left for later, as the instruction allows.

## Added or changed

| Area | Change |
| --- | --- |
| Voice lines | Rumik limit respected in the database, hold message, longest wait first, colleague, call back, places freed after a crash |
| Call length | Offer at 11 minutes, hand-over at 14, end at 15, never in the middle of a sentence. Configurable |
| Deploys | A call that would outlast Render's limit is handed to a person first |
| Disclosure | Said first on each call, in four languages, repeated if spoken over, kept as proof |
| Transcript refusal | The caller's words are deleted after the call |
| Latency | Rumik's time to first sound, and the silence the caller hears |
| Site visits | Own page, salesperson, closing times. `confirmed_by_user_id` checked by the database |
| Inventory | Status history, currency on every price, Requirements page, proof of each match and refusal |
| Leads | `inbound_call` and `manual` only, kept by the database |
| Follow-up | New: approved templates, consent per channel, replies, STOP, unsubscribe, limits, quiet hours, a task for a person |
| SMS | New: Twilio, US and Australia only |
| Countries | India, US, UAE, UK, Australia: currency, phone numbers, disclosure, SMS |
| Demo | New: 40 homes, reset, simulated call |
| Deployment | One `render.yaml` with four services, and a separate demo file |

## Faults found and fixed on the way

- A caller passed to a colleague because every line was busy left no call-back task if nobody answered.
- Turning on required two-step sign-in showed administrators the "create a workspace" page. They now see how to set it up.
- Status changes made by importing a sheet were missing from the history.
- Homes added outside India were priced in rupees by default.
- A caller who gave their name on a shared phone created a lead with a source that is no longer allowed.

## Database changes

Migrations 0001 to 0005 are unchanged, byte for byte. 0006 and 0007 are new and drop no table and no row. The upgrade was tested on a database holding data from the earlier version.

Some internal names stay because they are in applied migrations: helper functions starting with `vos_`, and the earlier application role, which now has no rights.

## Decisions to confirm

| Decision | Why | To change it |
| --- | --- | --- |
| One call at a time until a Rumik limit is entered | Never promise more than the plan allows | Integrations > Rumik Silk |
| Follow-up is on by default | Without consent, a provider and an approved template it only makes a task | Settings > Follow-up |
| Up to 3 messages, 24 hours apart, 10:00 to 19:00 | Modest contact | Settings > Follow-up |
| Every message needs consent for its channel, even a visit reminder | The careful reading in all five countries | Code change |
| Salespeople may confirm visits | They run them | Give them a custom role without it |

## Limits you should know

- **No live provider has been contacted, and nothing has been deployed.** See [INTEGRATION_STATUS.md](INTEGRATION_STATUS.md).
- The hold message is in English, in the carrier's voice.
- Exotel callers wait in silence for up to 20 seconds.
- A deploy of the voice service cannot keep a call longer than Render's 300 seconds.
- WhatsApp text outside a template is not offered, even inside Meta's 24-hour window.
