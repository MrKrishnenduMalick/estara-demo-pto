# Deployment guide

These files have been checked but **not deployed**. Allow time to try them on a test installation first.

Everything below is created in the **client's** own accounts.

## 1. Supabase

1. Create a project in a region near the callers.
2. Create a **private** storage bucket called `estara-private`.
3. In Authentication: turn on email confirmation and TOTP two-step sign-in, and add `https://<dashboard address>/reset` as a redirect address.
4. Copy the project address, the anon key, the service key and the database connection details.

## 2. Render

1. Put this folder in a private repository the client owns.
2. Choose **New > Blueprint** and select it. `render.yaml` creates four services: `estara-web`, `estara-api`, `estara-voice`, `estara-worker`.
3. Fill in what Render asks for, using [ENVIRONMENT_VARIABLES.md](ENVIRONMENT_VARIABLES.md).
   - `MIGRATION_DATABASE_URL`: the `postgres` user, port 5432.
   - `DATABASE_URL`: `postgresql://estara_app:PASSWORD@HOST:5432/postgres` with `APP_DB_PASSWORD` and the same host. Through Supabase's session pooler the user is `estara_app.<project ref>`.
4. Deploy the API first. It applies the migrations before it starts, and a failed migration stops the deploy.

Keep one `estara-voice` instance until you have measured it. Voice lines are counted in the database, so more instances stay within the Rumik limit.

## 3. Cloudflare

Point `app.`, `api.` and `voice.` at the Render services. Use Full (strict) TLS and allow WebSockets for `voice.`. If the orange-cloud proxy is on, set `TRUSTED_PROXY_HOPS=2`.

## 4. First sign-in

1. Set `ALLOW_SIGNUP=true`, create the owner's account and workspace, then set it back to `false`.
2. Invite the administrators. Each sets up two-step sign-in under **Password and security**. Then set `REQUIRE_MFA_FOR_ADMINS=true`.

## 5. Go-live list

| Check | How |
| --- | --- |
| Each connection | Integrations > Test |
| Rumik limit | Ask Rumik for the number your plan allows, enter it as `max_concurrent`, then ring from one phone more than that and hear the hold message |
| A real call | Ring, interrupt the agent, ask for a visit, confirm it in the dashboard |
| Each language you will use | Real callers, especially Bengali |
| Transfer | Ask for a person. Let it ring out once and check the agent comes back |
| A 15-minute call | Stay on the line and listen for the hand-over |
| Deploy during a call | Deploy `estara-voice` while talking |
| WhatsApp | Send an approved template, reply STOP, check it is under Audit and security > Do not contact |
| Other people's data | Sign in as a salesperson and as a viewer |
| Restore | Restore a Supabase backup into a spare project |
| Law | [COMPLIANCE_CHECKLIST.md](COMPLIANCE_CHECKLIST.md), signed off by the client's lawyer |

## Moving an existing database forward

Migrations 0006 and 0007 run after 0001 to 0005 and delete nothing. **Take a backup first.** They:

- create the role `estara_app`, so change the user in `DATABASE_URL`
- remove every right of the earlier application role
- keep the old features' tables but close them to the application
- turn off connections for advertising and payments
- move the lead source `phone` to `inbound_call`, and leads without a source to `manual`

The earlier application stops working on that database once they have run.

## Updating and going back

Deploy from Render. To return to an earlier version of the code after 0007, restore the backup too: there is no automatic way back.

## Demo

Use `deploy/render.demo.yaml` in BILEKSA's own accounts. See [DEMO_GUIDE.md](DEMO_GUIDE.md).
