# Database schema

PostgreSQL 16 with `pgvector` and `pg_trgm`, on Supabase. Seven migrations, applied in order. This list was made from the migrated database.

Every table with client data also has `id`, `workspace_id`, `created_at` and `updated_at`, forced row-level security, and links that include the workspace. See [SECURITY_AND_RLS.md](SECURITY_AND_RLS.md).

## Rules the database keeps by itself

| Rule | Where |
| --- | --- |
| Only an active, authorised member confirms a visit, in their own name | trigger `staff_confirms` on `meetings` |
| No new outbound call | trigger `inbound_only` on `calls` |
| A lead comes from `inbound_call` or `manual` | trigger `lead_source` on `leads` |
| One contact per number or email address record; one lead requirement; one visit per meeting | unique constraints |
| At most five follow-up attempts, numbered, once each | checks and unique constraint on `follow_up_attempts` |
| A template is approved by a named person | check on `message_templates` |
| Every workspace is a real-estate workspace in one of five countries | checks on `workspaces` |
| Price history, status history, consent, evidence and audit cannot be edited | append-only trigger and missing rights |
| The last place at a visiting time goes to one person | row lock on `re_visit_slots`, taken in `realestate/service.py` |

## Workspace, people and platform

| Table | Holds | Columns |
| --- | --- | --- |
| `workspaces` | One client business. Country, currency, time zone, demo mark | name, slug, industry, timezone, currency, status, data_key_enc, settings, country, is_demo |
| `users` | People who sign in | auth_subject, email, full_name, password_hash, token_version, is_platform_admin, last_login_at |
| `memberships` | Who belongs to which workspace, with which role | user_id, role, active |
| `roles` | Extra roles a workspace makes | key, label, permissions |
| `teams` | Teams | name |
| `team_members` | Team members | team_id, membership_id |
| `invitations` | Invitations | email, role, token_hash, expires_at, accepted_at, invited_by |
| `support_access` | Time-limited permission for BILEKSA support | admin_user_id, reason, expires_at, revoked_at |
| `integrations` | Provider connections, with encrypted keys | kind, provider, label, secrets_enc, hints, config, webhook_token, status, last_error, last_tested_at |
| `files` | Private files | name, content_type, size, storage_key, purpose, sha256, uploaded_by |
| `jobs` | Background work | kind, payload, run_at, status, attempts, max_attempts, dedupe_key, locked_at, last_error, finished_at |
| `audit_log` | Who did what. Cannot be changed | actor_id, actor, action, entity, entity_id, detail, ip |
| `notifications` | Notifications | membership_id, kind, title, body, link, read_at |
| `rate_hits` | Counts requests to slow abuse | bucket, window_start, hits |

## Real estate CRM

| Table | Holds | Columns |
| --- | --- | --- |
| `contacts` | People | full_name, company, language, owner_id, city, notes, merged_into_id, last_activity_at, deleted_at |
| `contact_points` | Phone numbers and emails, once each | kind, value |
| `contact_point_links` | Who can be reached at which; families share numbers | contact_id, point_id, verified_at |
| `leads` | One open enquiry per person | contact_id, source_id, campaign_id, title, status, owner_id, score, band, attribution, external_ref, disqualified_reason |
| `lead_sources` | `inbound_call` and `manual`; older ones stay on older leads | key, label |
| `pipelines` | Pipelines | name, is_default |
| `stages` | Stages | pipeline_id, name, position, kind |
| `deals` | Deals | contact_id, lead_id, pipeline_id, stage_id, title, value, currency, owner_id, expected_close, closed_at, lost_reason |
| `stage_history` | Stage history | deal_id, from_stage_id, to_stage_id, actor |
| `tasks` | Tasks | contact_id, lead_id, title, kind, status, due_at, requested_time, assignee_id, note, created_by, completed_at, reminded_at |
| `meetings` | Meetings and site visits, with `confirmed_by_user_id` | contact_id, lead_id, kind, title, status, starts_at, ends_at, proposed_starts_at, location, host_id, notes, requested_by, confirmed_by_user_id, confirmed_at, checked_in_at, feedback, rating |
| `meeting_status_history` | Meeting status history | meeting_id, from_status, to_status, actor, reason |
| `activities` | Timeline | contact_id, lead_id, deal_id, kind, summary, detail, actor, occurred_at |
| `notes` | Notes | contact_id, body, author |
| `attachments` | Attachments | contact_id, file_id |
| `consents` | Every yes and no, with proof. Cannot be changed | contact_id, purpose, granted, source, evidence, notice_version |
| `suppression_list` | Do not contact | value, channel, reason |
| `assignment_rules` | Who gets a new lead | name, position, field, value, membership_id, team_id, active |
| `score_models` | Score models | version, weights, thresholds, active |
| `scores` | Each score with its reasons | lead_id, score, maximum, band, factors, model_version |
| `imports` | Imports | kind, file_name, status, mapping, total, created_n, matched_n, failed_n, created_by |
| `import_rows` | Import rows | import_id, row_number, data, status, error, entity_id |
| `deletion_requests` | Deletion requests | contact_id, status, requested_by, completed_at, report |

## Follow-up

| Table | Holds | Columns |
| --- | --- | --- |
| `message_templates` | Wording, purpose, language and who approved it | name, channel, subject, body, provider_template, purpose, language, approved_by_user_id, approved_at |
| `messages` | Everything sent, and what became of it | contact_id, channel, to_address, subject, body, status, error, provider_id, sent_at, dedupe_key |
| `follow_ups` | One per event, with a fixed number of attempts | contact_id, lead_id, meeting_id, purpose, dedupe_key, status, max_attempts, next_at, outcome, task_id, finished_at |
| `follow_up_attempts` | Each try: channel and result | follow_up_id, attempt_no, channel, message_id, outcome, detail |

## Property

| Table | Holds | Columns |
| --- | --- | --- |
| `re_developers` | Re developers | name, description |
| `re_projects` | Re projects | developer_id, name, city, locality, address, rera_number, latitude, longitude, amenities, description, possession_date, construction |
| `re_units` | Homes | project_id, code, title, city, locality, property_type, listing, bedrooms, bathrooms, area_sqft, floor, facing, furnishing, parking, has_lift, price, currency, availability, construction, possession_date, amenities, nearby, limitations |
| `re_unit_prices` | Every price, with currency and who changed it | unit_id, price, actor, currency |
| `re_unit_status` | Every availability change | unit_id, availability, actor |
| `re_media` | Photos and documents | unit_id, project_id, file_id, url, caption |
| `re_requirements` | What each lead wants | lead_id, listing, cities, localities, property_types, bedrooms, budget, budget_currency, budget_type, stretch_pct, purpose, possession_by, ready_to_move, financing, timeline_months, must, near |
| `re_lead_units` | Homes matched, shortlisted or turned down, with fit, miss, reason and conversation | lead_id, unit_id, relation, reason, fit, miss, conversation_id |
| `re_visit_slots` | Visiting times and how many people fit | place_id, starts_at, capacity, closed |
| `re_site_visits` | Links a visit to its home and time | meeting_id, unit_id, slot_id, proposed_slot_id |

## Voice agent and knowledge

| Table | Holds | Columns |
| --- | --- | --- |
| `agents` | Agents | name, persona, first_message, goal, instructions, base_language, languages, voice, stt, tools, transfer_number, recording_enabled, max_minutes, active, version, call_policy |
| `agent_versions` | Agent versions | agent_id, version, config, actor |
| `conversations` | Conversations | agent_id, contact_id, lead_id, channel, language, status, identity, state, summary, outcome, ended_at |
| `turns` | Transcript | conversation_id, turn_no, role, text, language, started_ms, interrupted, metrics |
| `memory_items` | Requirements, with the caller's words | contact_id, key, value, label, priority, origin, quote, conversation_id, turn_no, status, superseded_by |
| `concerns` | Concerns | contact_id, conversation_id, turn_no, description, quote, topic, resolved |
| `tool_executions` | Every action the agent took | conversation_id, turn_no, tool, class, arguments, idempotency_key, status, result, error, ms |
| `evidence` | What was looked up | conversation_id, turn_no, kind, source, content, facts, chunk_id, document_version_id, score |
| `claim_checks` | Every sentence checked | conversation_id, turn_no, sentence, claims, verdict, phase |
| `handovers` | Handovers | conversation_id, contact_id, reason, summary, open_questions, previous_actions, assignee_id, status, task_id |
| `documents` | Approved information, by project if wanted | title, category, source_kind, source_ref, status, approved_version_id, review_by, agent_ids, visibility, project_id |
| `document_versions` | Document versions | document_id, version, content_hash, file_id, pages, status, error, chunk_count, embedded_count, uploaded_by |
| `chunks` | Chunks | version_id, ordinal, section, page, text, is_table, tsv, embedding, embedding_model |
| `llm_slots` | Llm slots | slot_no, provider, label, account_label, key_enc, key_hint, base_url, models, embedding_model, priority, enabled, rpm_limit, tpm_limit, price_in, price_out, health, cooldown_until, consecutive_failures, unavailable_models, last_error, last_used_at |
| `llm_requests` | Llm requests | slot_id, provider, model, purpose, conversation_id, turn_no, attempt, outcome, error_kind, tokens_in, tokens_out, cost, first_token_ms, total_ms |

## Calls

| Table | Holds | Columns |
| --- | --- | --- |
| `phone_numbers` | Phone numbers | number, integration_id, agent_id, label, active, series |
| `routing_rules` | Routing rules | phone_number_id, position, days, from_time, to_time, action, agent_id, transfer_number |
| `calls` | Inbound calls, with voice-line, waiting and disclosure times | provider, external_call_id, integration_id, phone_number_id, conversation_id, contact_id, agent_id, direction, from_number, to_number, status, started_at, answered_at, ended_at, duration_seconds, end_reason, cost, stream_token_hash, admitted_at, disclosed_at, disclosure_text, hold_count |
| `call_events` | Call events | call_id, kind, external_event_id, payload |
| `recordings` | Recordings | call_id, file_id, status, consent_id, seconds, delete_after |

## Smaller tables

| Table | Columns |
| --- | --- |
| `eval_cases` | set_id, question, language, kind, expected_document_ids, expected_text, context |
| `eval_results` | run_id, case_id, passed, detail |
| `eval_runs` | set_id, metrics, passed, thresholds, actor |
| `eval_sets` | name |
| `verifications` | document_id, version_id, decision, note, actor |
| `webhook_inbox` | provider, external_event_id, kind, payload, status, error, processed_at |

## Kept, but closed

These 24 tables belong to features outside version 1. Migration 0006 kept their data and removed every right of the application. `deferred_tables` lists them with the reason.

`ad_metrics_daily`, `attribution_events`, `campaigns`, `custom_fields`, `custom_values`, `dial_attempts`, `dial_campaigns`, `form_submissions`, `forms`, `invoices`, `landing_page_versions`, `landing_pages`, `limits`, `plans`, `price_books`, `subscriptions`, `taggables`, `tags`, `tracking_events`, `tracking_links`, `usage_events`, `visitors`, `workflow_runs`, `workflows`.

`attribution`, `campaign_id` and `external_ref` on `leads`, `series` on `phone_numbers`, `cost` on `calls` and `llm_requests`, and the price columns on `llm_slots` also remain from earlier versions and are not used.

## Migrations

| Number | Adds |
| --- | --- |
| 0001 to 0005 | The platform, CRM, voice agent, calls and property tables, as first applied. **Never rewritten** |
| 0006 | The `estara_app` role, closes the features outside version 1, inbound-only calls |
| 0007 | Confirmation rule, lead sources, history with currency, match evidence, voice lines, disclosure, follow-up, country, demo mark |

Some internal names (`vos_` helper functions, and the earlier role, which now has no rights) come from migrations that are already applied, so they stay.
