create table llm_slots (like _tenant including all, slot_no int not null check (slot_no between 1 and 10), provider text not null check (provider in ('groq','openai','gemini','openai_compatible')),
  label text not null, account_label text not null, key_enc text not null, key_hint text not null, base_url text, models jsonb not null default '[]', embedding_model text,
  priority int not null default 100, enabled boolean not null default true, rpm_limit int, tpm_limit int, price_in numeric(12,6) not null default 0, price_out numeric(12,6) not null default 0,
  health text not null default 'untested' check (health in ('untested','ok','cooling','invalid','failing','quota')), cooldown_until timestamptz, consecutive_failures int not null default 0,
  unavailable_models jsonb not null default '{}', last_error text, last_used_at timestamptz, unique (workspace_id, slot_no)); select vos_tenant('llm_slots');
create table llm_requests (like _tenant including all, slot_id uuid, provider text not null, model text not null, purpose text not null, conversation_id uuid, turn_no int, attempt int not null default 1,
  outcome text not null, error_kind text, tokens_in int not null default 0, tokens_out int not null default 0, cost numeric(14,6) not null default 0, first_token_ms int, total_ms int);
select vos_tenant('llm_requests', true); select vos_fk('llm_requests','slot_id','llm_slots','null'); create index on llm_requests (workspace_id, created_at desc);
create table agents (like _tenant including all, name text not null, persona text not null default '', first_message text not null, goal text not null default '', instructions text not null default '',
  base_language text not null default 'en', languages jsonb not null default '["en","hi","hinglish","bn"]', voice jsonb not null default '{}', stt jsonb not null default '{}', tools jsonb not null default '[]',
  transfer_number text, recording_enabled boolean not null default false, max_minutes int not null default 15 check (max_minutes between 1 and 60), active boolean not null default true, version int not null default 1, unique (workspace_id, name));
select vos_tenant('agents');
create table agent_versions (like _tenant including all, agent_id uuid not null, version int not null, config jsonb not null, actor text not null, unique (workspace_id, agent_id, version));
select vos_tenant('agent_versions', true); select vos_fk('agent_versions','agent_id','agents');
create table conversations (like _tenant including all, agent_id uuid not null, contact_id uuid, lead_id uuid, channel text not null check (channel in ('phone','web','text')), language text not null default 'en',
  status text not null default 'active' check (status in ('active','ended')), identity text not null default 'unverified' check (identity in ('unverified','caller_id','verified')), state jsonb not null default '{}', summary text, outcome jsonb, ended_at timestamptz);
select vos_tenant('conversations'); select vos_fk('conversations','agent_id','agents'); select vos_fk('conversations','contact_id','contacts','null'); select vos_fk('conversations','lead_id','leads','null');
create table turns (like _tenant including all, conversation_id uuid not null, turn_no int not null, role text not null check (role in ('user','assistant')), text text not null, language text, started_ms int, interrupted boolean not null default false,
  metrics jsonb not null default '{}', unique (workspace_id, conversation_id, turn_no, role)); select vos_tenant('turns'); select vos_fk('turns','conversation_id','conversations');
create table tool_executions (like _tenant including all, conversation_id uuid not null, turn_no int not null, tool text not null, class text not null, arguments jsonb not null, idempotency_key text not null,
  status text not null check (status in ('requested','running','succeeded','failed','unknown')), result jsonb, error text, ms int, unique (workspace_id, idempotency_key));
select vos_tenant('tool_executions'); select vos_fk('tool_executions','conversation_id','conversations');
create table memory_items (like _tenant including all, contact_id uuid not null, key text not null, value jsonb not null, label text not null, priority text not null default 'strong' check (priority in ('mandatory','strong','flexible','exploratory')),
  origin text not null default 'stated' check (origin in ('stated','inferred')), quote text, conversation_id uuid, turn_no int, status text not null default 'active' check (status in ('active','superseded','withdrawn')), superseded_by uuid);
select vos_tenant('memory_items'); select vos_fk('memory_items','contact_id','contacts'); create index on memory_items (workspace_id, contact_id, key) where status = 'active';
create table concerns (like _tenant including all, contact_id uuid, conversation_id uuid not null, turn_no int, description text not null, quote text not null, topic text, resolved boolean not null default false);
select vos_tenant('concerns'); select vos_fk('concerns','conversation_id','conversations'); select vos_fk('concerns','contact_id','contacts');
create table evidence (like _tenant including all, conversation_id uuid not null, turn_no int not null, kind text not null, source text not null, content text not null, facts jsonb not null default '{}', chunk_id uuid, document_version_id uuid, score real);
select vos_tenant('evidence', true); select vos_fk('evidence','conversation_id','conversations');
create table claim_checks (like _tenant including all, conversation_id uuid not null, turn_no int not null, sentence text not null, claims jsonb not null, verdict text not null check (verdict in ('supported','blocked')), phase text not null default 'pre_speech');
select vos_tenant('claim_checks', true); select vos_fk('claim_checks','conversation_id','conversations');
create table handovers (like _tenant including all, conversation_id uuid, contact_id uuid, reason text not null, summary text not null, open_questions jsonb not null default '[]', previous_actions jsonb not null default '[]', assignee_id uuid,
  status text not null default 'requested' check (status in ('requested','transferring','connected','failed','callback','closed')), task_id uuid);
select vos_tenant('handovers'); select vos_fk('handovers','conversation_id','conversations'); select vos_fk('handovers','contact_id','contacts'); select vos_fk('handovers','assignee_id','memberships','null'); select vos_fk('handovers','task_id','tasks','null');

create table documents (like _tenant including all, title text not null, category text, source_kind text not null, source_ref text, status text not null default 'pending' check (status in ('pending','verified','rejected','outdated','archived','needs_review')),
  approved_version_id uuid, review_by date, agent_ids jsonb not null default '[]', visibility text not null default 'agent' check (visibility in ('agent','staff')));
select vos_tenant('documents');
create table document_versions (like _tenant including all, document_id uuid not null, version int not null, content_hash text not null, file_id uuid, pages jsonb not null default '[]', status text not null default 'processing'
    check (status in ('processing','pending','verified','rejected','superseded','failed')), error text, chunk_count int not null default 0, embedded_count int not null default 0, uploaded_by uuid, unique (workspace_id, document_id, version));
select vos_tenant('document_versions'); select vos_fk('document_versions','document_id','documents'); select vos_fk('document_versions','file_id','files','null');
select vos_fk('documents','approved_version_id','document_versions','null');
create table verifications (like _tenant including all, document_id uuid not null, version_id uuid not null, decision text not null, note text, actor text not null);
select vos_tenant('verifications', true); select vos_fk('verifications','document_id','documents'); select vos_fk('verifications','version_id','document_versions');
create table chunks (like _tenant including all, version_id uuid not null, ordinal int not null, section text, page int, text text not null, is_table boolean not null default false,
  tsv tsvector generated always as (to_tsvector('simple', coalesce(section,'') || ' ' || text)) stored, embedding vector(1536), embedding_model text, unique (workspace_id, version_id, ordinal));
select vos_tenant('chunks'); select vos_fk('chunks','version_id','document_versions');
create index on chunks using gin (tsv); create index on chunks using gin (text gin_trgm_ops); create index on chunks using hnsw (embedding vector_cosine_ops);
create table eval_sets (like _tenant including all, name text not null, unique (workspace_id, name)); select vos_tenant('eval_sets');
create table eval_cases (like _tenant including all, set_id uuid not null, question text not null, language text not null default 'en', kind text not null default 'answerable' check (kind in ('answerable','unanswerable','conflict','outdated','follow_up')),
  expected_document_ids jsonb not null default '[]', expected_text text, context text); select vos_tenant('eval_cases'); select vos_fk('eval_cases','set_id','eval_sets');
create table eval_runs (like _tenant including all, set_id uuid not null, metrics jsonb not null default '{}', passed boolean, thresholds jsonb not null, actor text); select vos_tenant('eval_runs'); select vos_fk('eval_runs','set_id','eval_sets');
create table eval_results (like _tenant including all, run_id uuid not null, case_id uuid not null, passed boolean not null, detail jsonb not null); select vos_tenant('eval_results'); select vos_fk('eval_results','run_id','eval_runs'); select vos_fk('eval_results','case_id','eval_cases');
