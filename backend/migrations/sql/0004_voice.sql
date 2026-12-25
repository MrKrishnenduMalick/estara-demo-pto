create table phone_numbers (like _tenant including all, number text not null unique, integration_id uuid not null, agent_id uuid, label text, active boolean not null default true, series text);
select vos_tenant('phone_numbers'); select vos_fk('phone_numbers','integration_id','integrations'); select vos_fk('phone_numbers','agent_id','agents','null');
create table routing_rules (like _tenant including all, phone_number_id uuid not null, position int not null default 0, days jsonb not null default '[0,1,2,3,4,5,6]', from_time time not null default '00:00', to_time time not null default '23:59',
  action text not null check (action in ('agent','transfer','reject')), agent_id uuid, transfer_number text); select vos_tenant('routing_rules'); select vos_fk('routing_rules','phone_number_id','phone_numbers'); select vos_fk('routing_rules','agent_id','agents','null');
create table dial_campaigns (like _tenant including all, name text not null, agent_id uuid not null, phone_number_id uuid not null, status text not null default 'draft' check (status in ('draft','running','paused','done')),
  max_attempts int not null default 2 check (max_attempts between 1 and 5), per_minute int not null default 5 check (per_minute between 1 and 60), filter jsonb not null default '{}'); select vos_tenant('dial_campaigns');
select vos_fk('dial_campaigns','agent_id','agents'); select vos_fk('dial_campaigns','phone_number_id','phone_numbers');
create table calls (like _tenant including all, provider text not null, external_call_id text not null, integration_id uuid, phone_number_id uuid, conversation_id uuid, contact_id uuid, agent_id uuid, direction text not null check (direction in ('inbound','outbound')),
  from_number text, to_number text, status text not null default 'created' check (status in ('created','ringing','in_progress','transferring','ended','failed','no_answer','busy')), started_at timestamptz not null default now(), answered_at timestamptz, ended_at timestamptz,
  duration_seconds int, end_reason text, cost numeric(12,4), stream_token_hash text, unique (workspace_id, provider, external_call_id));
select vos_tenant('calls'); select vos_fk('calls','integration_id','integrations','null'); select vos_fk('calls','phone_number_id','phone_numbers','null'); select vos_fk('calls','conversation_id','conversations','null');
select vos_fk('calls','contact_id','contacts','null'); select vos_fk('calls','agent_id','agents','null'); create index on calls (workspace_id, started_at desc);
create table call_events (like _tenant including all, call_id uuid not null, kind text not null, external_event_id text not null, payload jsonb not null default '{}', unique (workspace_id, call_id, external_event_id));
select vos_tenant('call_events', true); select vos_fk('call_events','call_id','calls');
create table recordings (like _tenant including all, call_id uuid not null, file_id uuid, status text not null default 'pending', consent_id uuid, seconds int, delete_after timestamptz, unique (workspace_id, call_id));
select vos_tenant('recordings'); select vos_fk('recordings','call_id','calls'); select vos_fk('recordings','file_id','files','null'); select vos_fk('recordings','consent_id','consents','null');
create table dial_attempts (like _tenant including all, dial_campaign_id uuid not null, contact_id uuid not null, call_id uuid, attempt int not null, outcome text not null, detail text, unique (workspace_id, dial_campaign_id, contact_id, attempt));
select vos_tenant('dial_attempts'); select vos_fk('dial_attempts','dial_campaign_id','dial_campaigns'); select vos_fk('dial_attempts','contact_id','contacts'); select vos_fk('dial_attempts','call_id','calls','null');
create function app_number(p text) returns table (workspace_id uuid, id uuid, integration_id uuid) language sql security definer set search_path = public as
$$ select workspace_id, id, integration_id from phone_numbers where number = p and active $$;
create function app_stream(p text) returns table (workspace_id uuid, id uuid) language sql security definer set search_path = public as
$$ select workspace_id, id from calls where stream_token_hash = p and status in ('created','ringing','in_progress') and started_at > now() - interval '10 minutes' $$;
