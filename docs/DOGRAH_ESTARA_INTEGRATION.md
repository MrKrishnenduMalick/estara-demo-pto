# Dograh ↔ ESTARA integration

This is the setup contract for the Dograh HTTP API tools. The ESTARA bridge is tenant-scoped: each Dograh deployment/workspace must use a token issued for exactly one ESTARA workspace.

## 1. Configure the ESTARA API

Set `DOGRAH_BRIDGE_SECRET` on the ESTARA API service to a random secret of at least 32 characters. Keep it out of Git, browser code, call transcripts and Dograh prompts. It is optional for existing deployments; the bridge returns 503 until configured.

From the `backend/` directory, issue a short-lived token for the customer's workspace:

```powershell
$env:DOGRAH_BRIDGE_SECRET = '<same-secret-as-api>'
python scripts/create_dograh_bridge_token.py <workspace-uuid> --hours 24
```

Save the printed token in Dograh Credentials as a **Bearer Token** credential. Never save the signing secret in Dograh. Use HTTPS for the ESTARA API.

## 2. Dograh HTTP API tools

In Dograh, create each item under Tools → Create Tool → External HTTP API. Select the saved Bearer Token credential for each tool. Attach tools only to the relevant Agent nodes. Set a 5–10 second timeout for lookups and up to 15 seconds for writes; on timeout, the agent must say it cannot verify the result and must not invent one.

Replace `https://YOUR-ESTARA-API` with the deployed API base URL.

### capture_buyer_enquiry

- Method: POST
- URL: `https://YOUR-ESTARA-API/v1/integrations/dograh/buyer-enquiries`
- Description: Save a buyer's details and property requirements after they have shared them. Call once the caller has given at least a name, phone or email. Do not invent missing details.
- JSON body fields:
  - `name` string, optional
  - `phone` string, optional; include country code where possible
  - `email` string, optional
  - `language` string, optional (e.g. Bengali, Hindi, English)
  - `listing` string: sale or rent
  - `city` string, optional
  - `localities` array of strings, optional
  - `property_types` array of strings, optional
  - `bedrooms` integer, optional
  - `budget` number, optional; use the workspace currency
  - `budget_type` string: strict or flexible
  - `stretch_pct` integer, optional, 0–50
  - `ready_to_move` boolean, optional
  - `purpose` string, optional
  - `timeline_months` integer, optional
- Response: `lead_id`, `contact_id`, `created`, `status`, `requirements_saved`.

### search_estara_properties

- Method: POST
- URL: `https://YOUR-ESTARA-API/v1/integrations/dograh/properties/search`
- Description: Search only the caller's ESTARA workspace inventory for available homes matching a saved buyer requirement. Use after capture_buyer_enquiry. Do not call until you have at least one search criterion.
- JSON body:
  - `lead_id` string (required; exact ID returned by capture_buyer_enquiry)
  - `city` string, optional override
  - `locality` string, optional override
  - `max_price` number, optional override in workspace currency
  - `bedrooms` integer, optional override
  - `property_type` string, optional override
  - `limit` integer, optional, 1–3
- Response: `matches` array. Each match includes property `id` (inventory code), title, project, area, type, size, price, status, possession, recorded facts, `fit`, `misses`, and `match_type`.
- If no match is returned, say so. Never fabricate availability, price, amenities or features.

### get_estara_visit_times

- Method: POST
- URL: `https://YOUR-ESTARA-API/v1/integrations/dograh/visit-times`
- Description: Retrieve open site-visit times for a property the caller is interested in. Call before offering a specific visit time.
- JSON body:
  - `lead_id` string (required)
  - `property_code` string (required; exact property id returned by search)
  - `day` ISO datetime with timezone offset, optional
- Response: property name and `times` array with `starts_at` and available capacity.

### request_estara_site_visit

- Method: POST
- URL: `https://YOUR-ESTARA-API/v1/integrations/dograh/site-visit-requests`
- Description: Create a site-visit request only after the caller explicitly chooses one of the exact times returned by get_estara_visit_times. This does not confirm the visit.
- JSON body:
  - `lead_id` string (required)
  - `property_code` string (required)
  - `starts_at` ISO datetime with timezone offset (required; copy exactly from get_estara_visit_times)
- Response: `requested`, `meeting_id`, `property`, `starts_at`, and `status=waiting_for_team_confirmation`.

## 3. Agent workflow and prompt rules

Use a small number of nodes and attach only the tools needed by each node:

1. Greeting and consent: identify the company and agent, ask what property help is needed, and follow the client's recording/consent policy.
2. Qualification: understand buy/rent, city/area, budget and currency, bedrooms, property type, possession preference and timeline. Ask one natural follow-up at a time.
3. CRM capture: call `capture_buyer_enquiry` once there is enough contact information and buyer requirements. Keep the returned `lead_id` for the rest of the call.
4. Property matching: call `search_estara_properties`; explain only returned facts. Mention important mismatches honestly. If no result, offer a human follow-up.
5. Visit scheduling: call `get_estara_visit_times`, offer only returned times, then call `request_estara_site_visit` after explicit choice. Say “request submitted; our team will confirm” rather than “confirmed”.
6. Close: recap the buyer's requirement and next step. Never claim a human callback or visit is confirmed unless the CRM says so.

Suggested system/node instruction:

> You are a professional real-estate sales representative. Speak naturally in the caller's language and do not switch languages because of one English word. Ask one question at a time. Capture only details the caller actually stated. Use ESTARA tools for every property search and visit-time check. Never invent a property, price, availability, amenity, discount, legal status or visit slot. If a tool fails or times out, apologise briefly, collect the preferred details and say a team member will verify them. A site visit created by the tool is only a request; the human team confirms it. Never say it is confirmed. Do not read IDs, tokens or internal system details to callers.

## 4. Security and tenant isolation

- Issue a separate token for each customer's ESTARA workspace.
- Keep tokens in Dograh's saved credentials, not prompts or LLM parameters.
- Do not put a workspace ID in tool parameters; the signed token selects the workspace.
- Use HTTPS only. Rotate `DOGRAH_BRIDGE_SECRET` to invalidate all outstanding tokens, then issue new tokens.
- Do not reuse a customer's token for another customer or shared demo.
- Never expose the API response's internal IDs except the lead ID and property code needed for subsequent tool calls.

## 5. Verification checklist

- [ ] API health succeeds using the customer's token.
- [ ] Invalid, expired and altered tokens return 401.
- [ ] Token for workspace A cannot read or modify workspace B.
- [ ] Buyer enquiry creates/reuses the correct contact and open lead.
- [ ] Search returns only available inventory in that workspace.
- [ ] Unsupported property claims are not spoken.
- [ ] Visit times are current and timezone-aware.
- [ ] Request is saved as pending; no automatic confirmation.
- [ ] Tool timeout/error produces a safe spoken fallback.
- [ ] A real test call completes in English and the customer's required local languages.

**Status:** ESTARA bridge endpoints and a buyer-to-visit integration test are in source. Dograh tool definitions must still be created in the Dograh instance, and the checklist must be run against the deployed API and live voice call before this integration is described as production-ready.
