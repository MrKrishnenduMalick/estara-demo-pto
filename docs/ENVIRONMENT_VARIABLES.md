# Environment variables

Set these in Render, never in a file. `.env.example` has placeholders for a local run. Provider keys (Deepgram, Rumik, models, telephony, WhatsApp, SMS, email) are **not** environment variables: each workspace enters its own in the dashboard, and they are stored encrypted.

## api, voice and worker

| Name | Needed | What it is |
| --- | --- | --- |
| `ENVIRONMENT` | yes | `production` on Render. Refuses unsafe settings at start |
| `DEPLOYMENT_MODE` | yes | `dedicated`: one client, and only the administrator adds workspaces. `shared`: several |
| `DATABASE_URL` | yes | Connection as `estara_app`, the restricted role |
| `DB_POOL_MAX` | no | Connections per process, 10 by default |
| `MASTER_KEYS` | yes | Encrypts stored provider keys. 32 characters or more. **Losing it loses them all.** To rotate: `new,old`, deploy, run `deploy/rotate_master_key.py`, remove the old one |
| `SESSION_SECRET` | yes | Signs local sessions and unsubscribe links |
| `WEB_PROXY_SECRET` | yes | Same value in web and api, so the API can trust the visitor's address |
| `DOGRAH_BRIDGE_SECRET` | Dograh integration | 32+ random characters. Signs short-lived workspace-scoped Dograh tool tokens. Keep it only in the ESTARA API and token-issuing environment; never send this signing secret to Dograh. |
| `AUTH_PROVIDER` | yes | `supabase` in production |
| `SUPABASE_URL`, `SUPABASE_ANON_KEY` | yes | From the Supabase project |
| `SUPABASE_SERVICE_KEY` | yes | Server only. Private files, and demo accounts |
| `SUPABASE_JWT_SECRET` | no | Only for a project still on the old shared secret |
| `STORAGE_BUCKET` | yes | A **private** bucket |
| `STORAGE_DIR` | no | Local folder when Supabase Storage is not set |
| `PUBLIC_API_URL`, `PUBLIC_VOICE_URL`, `PUBLIC_WEB_URL` | yes | Public https addresses |
| `CORS_ORIGINS` | api | The dashboard's address |
| `TRUSTED_PROXY_HOPS` | yes | 1 on Render, 2 when Cloudflare's proxy is also in front |
| `ALLOW_SIGNUP` | no | `false` for one client |
| `REQUIRE_MFA_FOR_ADMINS` | no | `true` once administrators have set up two-step sign-in |
| `PLATFORM_ADMIN_EMAILS` | no | People who may suspend workspaces. They cannot see inside one without its permission |
| `UPLOAD_MAX_MB` | no | 20 by default |

## api only

| Name | What it is |
| --- | --- |
| `MIGRATION_DATABASE_URL` | The database owner. Used by migrations and the demo reset |
| `APP_DB_PASSWORD` | The password migrations give to `estara_app`; the same one is in `DATABASE_URL` |

## voice only

| Name | What it is |
| --- | --- |
| `DRAIN_SECONDS` | How long a deploy waits for calls, 280 by default. Render's limit is 300 |

## web

| Name | What it is |
| --- | --- |
| `API_URL` | The API's address, used by the server |
| `NEXT_PUBLIC_API_URL`, `NEXT_PUBLIC_VOICE_URL`, `NEXT_PUBLIC_WEB_URL` | Public addresses, fixed when the dashboard is built |

## Demo installation only

| Name | What it is |
| --- | --- |
| `DEMO_MODE` | `true` allows the demo reset. Never set it for a client |
| `DEMO_PASSWORD` | Password of the demo accounts, 12 characters or more |
| `DEMO_EMAIL_DOMAIN`, `DEMO_INVENTORY` | Optional: another domain for the accounts, another CSV |


## Dograh integration bridge

The API exposes the authenticated bridge under `/v1/integrations/dograh`:

- `GET /health`
- `POST /buyer-enquiries`
- `POST /properties/search`
- `POST /visit-times`
- `POST /site-visit-requests`

Set `DOGRAH_BRIDGE_SECRET` to a unique random value of at least 32 characters in the API environment. From the `backend/` directory, issue a workspace-specific token with:

```powershell
$env:DOGRAH_BRIDGE_SECRET = 'the-same-32-plus-character-secret-as-the-api'
python scripts/create_dograh_bridge_token.py <workspace-uuid> --hours 24
```

Store the printed token as a protected Dograh credential and send it as `Authorization: Bearer <token>`. The token is signed, expires, and binds to one workspace. The API never accepts a workspace id from the tool request body. Rotating the signing secret invalidates all outstanding bridge tokens. Do not put the signing secret or generated token in source control, browser code, transcripts, or logs.

The bridge is an integration surface, not proof that a Dograh workflow has been configured. It still requires end-to-end tests against the local Dograh instance and real ESTARA inventory.
