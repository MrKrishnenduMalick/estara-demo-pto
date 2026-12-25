# Security and row-level security

## Workspaces are separated in the database

- Every table with client data carries `workspace_id`, has row-level security **forced**, and has a policy that shows only the current workspace.
- The application connects as `estara_app`. It owns no table, is not a superuser and cannot bypass row-level security.
- The workspace is set for one transaction only, so a pooled connection cannot carry it into another request.
- Links between records include the workspace, so a record cannot point into another one even when its id is known.
- Supabase's public roles (`anon`, `authenticated`) have no rights here. The browser never talks to the database.
- A few tasks need more, such as finding the workspace of a webhook. They use fixed `app_*` database functions, granted one by one.

## Who may do what

| Role | In short |
| --- | --- |
| Owner | Everything |
| Admin | Everything except closing the workspace |
| Manager | All customers, inventory, agents, approvals of knowledge, recordings |
| Agent (salesperson) | Their own and unassigned customers; may confirm visits |
| Viewer | Reads |
| Custom | Chosen permissions, never more than the person creating it has |

## Only staff confirm a visit

Three checks, each enough alone:

1. The API needs the `meetings.confirm` permission.
2. The CRM code refuses a confirmation without a signed-in person. The voice agent has none.
3. A database trigger checks that the signed-in person is an active member allowed to confirm, and that `confirmed_by_user_id` is that person.

## Keys and secrets

- Provider keys are encrypted with a key per workspace, which is itself encrypted with `MASTER_KEYS`. They are never sent back; the dashboard shows the last characters.
- Changing a connection's address means entering its key again, so a key cannot be sent somewhere new.
- Logs are cleaned of keys, call tokens, phone numbers and what people say.
- `deploy/check_secrets.py` looks for real keys, and packaging stops if it finds one.

## Sign-in

Supabase Auth, with email confirmation, password reset and two-step sign-in. `REQUIRE_MFA_FOR_ADMINS=true` closes a workspace to administrators without it. Tokens are in cookies that scripts cannot read. Local sign-in is refused in production.

## Webhooks

Every connection has its own secret address. Twilio, Plivo, Telnyx, Vonage, WhatsApp and SMS requests are also checked by signature. **VoBiz and Exotel do not document a signature**, so for them the secret address is the only check.

## Files, privacy and audit

- Files are private, checked by content and size, and downloaded through the API with a permission check.
- A person can be exported or erased. Erasing covers calls, transcripts, recordings, files and anything the closed features once stored about them.
- Recordings are deleted after 90 days by default.
- Changes, exports, downloads, merges, confirmations and support visits are in the audit log, which the application cannot alter.
- BILEKSA support can look into a workspace only if the client allows it: read only, time-limited and logged.

## Known gaps

- `pillow` 13.0.0 has an open advisory, CVE-2026-137940, with no fixed version yet. ESTARA does not use the affected feature. Update when a fix is released.
- No outside penetration test has been done.
