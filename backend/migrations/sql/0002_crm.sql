create table lead_sources (like _tenant including all, key text not null, label text not null, unique (workspace_id, key));
select vos_tenant('lead_sources');
create table contacts (like _tenant including all, full_name text not null default '', company text, language text,
  owner_id uuid, city text, notes text, merged_into_id uuid, last_activity_at timestamptz, deleted_at timestamptz);
select vos_tenant('contacts'); select vos_fk('contacts','merged_into_id','contacts','null'); select vos_fk('contacts','owner_id','memberships','null');
create index on contacts using gin (full_name gin_trgm_ops);
create table contact_points (like _tenant including all, kind text not null check (kind in ('phone','email')), value text not null,
  unique (workspace_id, kind, value));
select vos_tenant('contact_points');
create table contact_point_links (like _tenant including all, contact_id uuid not null, point_id uuid not null, verified_at timestamptz,
  unique (workspace_id, contact_id, point_id));
select vos_tenant('contact_point_links'); select vos_fk('contact_point_links','contact_id','contacts'); select vos_fk('contact_point_links','point_id','contact_points');
create table campaigns (like _tenant including all, name text not null, status text not null default 'draft' check (status in ('draft','active','paused','ended')),
  objective text, channel text, source text, medium text, budget numeric(16,2), currency text, starts_on date, ends_on date,
  landing_url text, integration_id uuid, external_id text, external_status text, external_error text, unique (workspace_id, name));
select vos_tenant('campaigns'); select vos_fk('campaigns','integration_id','integrations','null');
create table leads (like _tenant including all, contact_id uuid not null, source_id uuid, campaign_id uuid, title text,
  status text not null default 'open' check (status in ('open','qualified','converted','disqualified')), owner_id uuid,
  score int not null default 0, band text not null default 'cold' check (band in ('hot','warm','cold')),
  attribution jsonb not null default '{}', external_ref text, disqualified_reason text, unique (workspace_id, external_ref));
select vos_tenant('leads'); select vos_fk('leads','contact_id','contacts'); select vos_fk('leads','source_id','lead_sources','null');
select vos_fk('leads','campaign_id','campaigns','null'); select vos_fk('leads','owner_id','memberships','null');
create index on leads (workspace_id, status, updated_at desc);
create table pipelines (like _tenant including all, name text not null, is_default boolean not null default false, unique (workspace_id, name));
select vos_tenant('pipelines'); create unique index one_default_pipeline on pipelines (workspace_id) where is_default;
create table stages (like _tenant including all, pipeline_id uuid not null, name text not null, position int not null,
  kind text not null default 'open' check (kind in ('open','won','lost')), unique (workspace_id, pipeline_id, name));
select vos_tenant('stages'); select vos_fk('stages','pipeline_id','pipelines');
create table deals (like _tenant including all, contact_id uuid not null, lead_id uuid, pipeline_id uuid not null, stage_id uuid not null,
  title text not null, value numeric(16,2) check (value >= 0), currency text, owner_id uuid, expected_close date, closed_at timestamptz, lost_reason text);
select vos_tenant('deals'); select vos_fk('deals','contact_id','contacts'); select vos_fk('deals','lead_id','leads','null');
select vos_fk('deals','pipeline_id','pipelines','restrict'); select vos_fk('deals','stage_id','stages','restrict'); select vos_fk('deals','owner_id','memberships','null');
create table stage_history (like _tenant including all, deal_id uuid not null, from_stage_id uuid, to_stage_id uuid not null, actor text not null);
select vos_tenant('stage_history', true); select vos_fk('stage_history','deal_id','deals'); select vos_fk('stage_history','to_stage_id','stages');
create table activities (like _tenant including all, contact_id uuid, lead_id uuid, deal_id uuid, kind text not null, summary text not null,
  detail jsonb not null default '{}', actor text not null default 'system', occurred_at timestamptz not null default now());
select vos_tenant('activities'); select vos_fk('activities','contact_id','contacts'); select vos_fk('activities','lead_id','leads','null'); select vos_fk('activities','deal_id','deals','null');
create table tasks (like _tenant including all, contact_id uuid, lead_id uuid, title text not null, kind text not null default 'follow_up',
  status text not null default 'open' check (status in ('open','in_progress','done','cancelled')), due_at timestamptz, requested_time text,
  assignee_id uuid, note text, created_by text not null default 'system', completed_at timestamptz, reminded_at timestamptz);
select vos_tenant('tasks'); select vos_fk('tasks','contact_id','contacts'); select vos_fk('tasks','lead_id','leads','null'); select vos_fk('tasks','assignee_id','memberships','null');
create index on tasks (workspace_id, due_at) where status in ('open','in_progress');
create table meetings (like _tenant including all, contact_id uuid not null, lead_id uuid, kind text not null default 'meeting', title text not null,
  status text not null default 'requested' check (status in ('requested','confirmed','reschedule_requested','completed','no_show','cancelled')),
  starts_at timestamptz not null, ends_at timestamptz not null, proposed_starts_at timestamptz, location text, host_id uuid, notes text,
  requested_by text not null default 'system', confirmed_by uuid references users(id), confirmed_at timestamptz, checked_in_at timestamptz,
  feedback jsonb, rating int check (rating between 1 and 5), check (ends_at > starts_at),
  constraint only_people_confirm check (status not in ('confirmed','completed','no_show') or confirmed_by is not null),
  constraint no_future_attendance check (status not in ('completed','no_show') or starts_at <= updated_at));
select vos_tenant('meetings'); select vos_fk('meetings','contact_id','contacts'); select vos_fk('meetings','lead_id','leads','null'); select vos_fk('meetings','host_id','memberships','null');
create table meeting_status_history (like _tenant including all, meeting_id uuid not null, from_status text, to_status text not null, actor text not null, reason text);
select vos_tenant('meeting_status_history', true); select vos_fk('meeting_status_history','meeting_id','meetings');
create table notes (like _tenant including all, contact_id uuid not null, body text not null check (length(body) between 1 and 10000), author text not null);
select vos_tenant('notes'); select vos_fk('notes','contact_id','contacts');
create table attachments (like _tenant including all, contact_id uuid not null, file_id uuid not null);
select vos_tenant('attachments'); select vos_fk('attachments','contact_id','contacts'); select vos_fk('attachments','file_id','files');
create table tags (like _tenant including all, name text not null, color text, unique (workspace_id, name)); select vos_tenant('tags');
create table taggables (like _tenant including all, tag_id uuid not null, contact_id uuid not null, unique (workspace_id, tag_id, contact_id));
select vos_tenant('taggables'); select vos_fk('taggables','tag_id','tags'); select vos_fk('taggables','contact_id','contacts');
create table custom_fields (like _tenant including all, entity text not null check (entity in ('contact','lead','deal')), key text not null check (key ~ '^[a-z][a-z0-9_]{0,40}$'),
  label text not null, type text not null check (type in ('text','number','date','boolean','select')), options jsonb not null default '[]', required boolean not null default false,
  unique (workspace_id, entity, key)); select vos_tenant('custom_fields');
create table custom_values (like _tenant including all, field_id uuid not null, entity_id uuid not null, value jsonb, unique (workspace_id, field_id, entity_id));
select vos_tenant('custom_values'); select vos_fk('custom_values','field_id','custom_fields');
create table score_models (like _tenant including all, version int not null, weights jsonb not null, thresholds jsonb not null, active boolean not null default true, unique (workspace_id, version));
select vos_tenant('score_models'); create unique index one_active_score on score_models (workspace_id) where active;
create table scores (like _tenant including all, lead_id uuid not null, score int not null, maximum int not null, band text not null, factors jsonb not null, model_version int not null);
select vos_tenant('scores', true); select vos_fk('scores','lead_id','leads');
create table assignment_rules (like _tenant including all, name text not null, position int not null default 0, field text not null check (field in ('city','language','source','any')),
  value text, membership_id uuid, team_id uuid, active boolean not null default true, check (num_nonnulls(membership_id, team_id) = 1));
select vos_tenant('assignment_rules'); select vos_fk('assignment_rules','membership_id','memberships'); select vos_fk('assignment_rules','team_id','teams');
create table imports (like _tenant including all, kind text not null, file_name text not null, status text not null default 'previewed', mapping jsonb not null default '{}',
  total int not null default 0, created_n int not null default 0, matched_n int not null default 0, failed_n int not null default 0, created_by uuid); select vos_tenant('imports');
create table import_rows (like _tenant including all, import_id uuid not null, row_number int not null, data jsonb not null, status text not null default 'pending', error text, entity_id uuid);
select vos_tenant('import_rows'); select vos_fk('import_rows','import_id','imports');
create table workflows (like _tenant including all, name text not null, active boolean not null default true, trigger text not null, conditions jsonb not null default '[]', actions jsonb not null default '[]');
select vos_tenant('workflows');
create table workflow_runs (like _tenant including all, workflow_id uuid not null, event_key text not null, status text not null, result jsonb not null default '[]', unique (workspace_id, workflow_id, event_key));
select vos_tenant('workflow_runs'); select vos_fk('workflow_runs','workflow_id','workflows');
create table message_templates (like _tenant including all, name text not null, channel text not null check (channel in ('email','whatsapp','sms')), subject text, body text not null, provider_template text, unique (workspace_id, name));
select vos_tenant('message_templates');
create table messages (like _tenant including all, contact_id uuid, channel text not null, to_address text not null, subject text, body text not null,
  status text not null default 'queued' check (status in ('queued','sent','failed','blocked','delivered')), error text, provider_id text, sent_at timestamptz, dedupe_key text, unique (workspace_id, dedupe_key));
select vos_tenant('messages'); select vos_fk('messages','contact_id','contacts');
create table consents (like _tenant including all, contact_id uuid not null, purpose text not null check (purpose in ('call','recording','marketing','whatsapp','email','sms','tracking')),
  granted boolean not null, source text not null, evidence text, notice_version text);
select vos_tenant('consents', true); select vos_fk('consents','contact_id','contacts');
create table suppression_list (like _tenant including all, value text not null, channel text not null default 'all', reason text, unique (workspace_id, value, channel)); select vos_tenant('suppression_list');
create table deletion_requests (like _tenant including all, contact_id uuid, status text not null default 'pending', requested_by text, completed_at timestamptz, report jsonb); select vos_tenant('deletion_requests');
create table notifications (like _tenant including all, membership_id uuid, kind text not null, title text not null, body text, link text, read_at timestamptz);
select vos_tenant('notifications'); select vos_fk('notifications','membership_id','memberships');
