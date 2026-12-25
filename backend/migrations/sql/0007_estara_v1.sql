-- ---- Workspace: real estate only, one operating country, demo flag
update workspaces set industry = 'realestate' where industry is distinct from 'realestate';
alter table workspaces alter column industry set default 'realestate', alter column industry set not null,
  add column country text not null default 'IN' check (country in ('IN','US','AE','GB','AU')),
  add column is_demo boolean not null default false,
  add constraint real_estate_only check (industry = 'realestate');

-- ---- Only authorised staff confirm. The signed-in person is set for each request; the AI and the worker have none.
alter table meetings rename column confirmed_by to confirmed_by_user_id;
create function vos_staff_confirms() returns trigger language plpgsql as $$
declare actor uuid := nullif(current_setting('app.user_id', true), '')::uuid;
begin
  if new.status not in ('confirmed','completed','no_show') then return new; end if;
  if tg_op = 'UPDATE' and old.status = new.status and old.confirmed_by_user_id is not distinct from new.confirmed_by_user_id then return new; end if;
  if actor is null or not exists (select 1 from memberships m where m.workspace_id = new.workspace_id and m.user_id = actor and m.active
      and (m.role in ('owner','admin','manager','agent') or exists (select 1 from roles r where r.workspace_id = m.workspace_id and r.key = m.role and r.permissions ? 'meetings.confirm'))) then
    raise exception 'Only authorised staff can confirm a visit or meeting' using errcode = 'insufficient_privilege';
  end if;
  if new.status = 'confirmed' and new.confirmed_by_user_id is distinct from actor then
    raise exception 'confirmed_by_user_id must be the person confirming' using errcode = 'insufficient_privilege';
  end if;
  return new;
end $$;
create trigger staff_confirms before insert or update on meetings for each row execute function vos_staff_confirms();
create index on meetings (workspace_id, kind, starts_at);

-- ---- Lead sources: inbound_call and manual. Older tags stay on older leads.
insert into lead_sources (workspace_id, key, label) select w.id, k.key, k.label from workspaces w cross join (values ('inbound_call','Inbound call'), ('manual','Added by staff')) k(key, label) on conflict do nothing;
update leads l set source_id = n.id from lead_sources o, lead_sources n where l.source_id = o.id and o.key = 'phone' and n.workspace_id = l.workspace_id and n.key = 'inbound_call';
update leads l set source_id = n.id from lead_sources n where l.source_id is null and n.workspace_id = l.workspace_id and n.key = 'manual';
create function vos_lead_source() returns trigger language plpgsql as $$
begin
  if coalesce((select key from lead_sources s where s.workspace_id = new.workspace_id and s.id = new.source_id), '') not in ('inbound_call','manual') then
    raise exception 'A lead source must be inbound_call or manual' using errcode = 'check_violation';
  end if;
  return new;
end $$;
create trigger lead_source before insert or update of source_id on leads for each row execute function vos_lead_source();
revoke update, delete on lead_sources from estara_app;

-- ---- Inventory and evidence
alter table re_unit_prices add column currency text;
alter table re_unit_prices disable trigger keep;
update re_unit_prices p set currency = u.currency from re_units u where u.id = p.unit_id;
alter table re_unit_prices enable trigger keep;
alter table re_lead_units add column fit jsonb not null default '[]', add column miss jsonb not null default '[]', add column conversation_id uuid;
select vos_fk('re_lead_units', 'conversation_id', 'conversations', 'null');
alter table re_visit_slots add column closed boolean not null default false;
alter table documents add column project_id uuid;
select vos_fk('documents', 'project_id', 're_projects', 'null');

-- ---- Calls: admission, disclosure, waiting
alter table calls add column admitted_at timestamptz, add column disclosed_at timestamptz, add column disclosure_text text, add column hold_count int not null default 0;
create index calls_admitted on calls (workspace_id, admitted_at) where admitted_at is not null and ended_at is null;
alter table agents add column call_policy jsonb not null default '{}';
update agents set max_minutes = 15 where max_minutes < 15;

-- ---- Approved templates and follow-up with hard limits
alter table message_templates add column purpose text not null default 'general' check (purpose in ('general','missed_call','after_call','visit_confirmed','visit_reminder','no_show')),
  add column language text not null default 'en', add column approved_by_user_id uuid references users(id), add column approved_at timestamptz,
  add constraint approval_has_a_person check ((approved_at is null) = (approved_by_user_id is null));
create table follow_ups (like _tenant including all, contact_id uuid not null, lead_id uuid, meeting_id uuid, purpose text not null check (purpose in ('missed_call','after_call','visit_confirmed','visit_reminder','no_show')),
  dedupe_key text not null, status text not null default 'active' check (status in ('active','done','stopped','failed')), max_attempts int not null default 3 check (max_attempts between 1 and 5),
  next_at timestamptz not null, outcome text, task_id uuid, finished_at timestamptz, unique (workspace_id, dedupe_key));
select vos_tenant('follow_ups'); select vos_fk('follow_ups','contact_id','contacts'); select vos_fk('follow_ups','lead_id','leads','null'); select vos_fk('follow_ups','meeting_id','meetings'); select vos_fk('follow_ups','task_id','tasks','null');
create index follow_ups_due on follow_ups (workspace_id, next_at) where status = 'active';
create table follow_up_attempts (like _tenant including all, follow_up_id uuid not null, attempt_no int not null check (attempt_no between 1 and 5), channel text not null check (channel in ('whatsapp','email','sms','none')),
  message_id uuid, outcome text not null, detail text, unique (workspace_id, follow_up_id, attempt_no));
select vos_tenant('follow_up_attempts'); select vos_fk('follow_up_attempts','follow_up_id','follow_ups'); select vos_fk('follow_up_attempts','message_id','messages','null');
create index on messages (workspace_id, provider_id);
alter table consents drop constraint consents_purpose_check;
alter table consents add constraint consents_purpose_check check (purpose in ('call','recording','transcription','marketing','whatsapp','email','sms','tracking'));

-- Erasing a person also clears what the deferred features once stored about them, which the application cannot read.
create function app_erase_deferred(p_ws uuid, p_contacts uuid[]) returns void language sql security definer set search_path = public as $$
  delete from form_submissions where workspace_id = p_ws and contact_id = any(p_contacts);
  delete from attribution_events where workspace_id = p_ws and contact_id = any(p_contacts);
  delete from dial_attempts where workspace_id = p_ws and contact_id = any(p_contacts);
  delete from custom_values where workspace_id = p_ws and entity_id = any(p_contacts);
  delete from visitors where workspace_id = p_ws and contact_id = any(p_contacts) $$;

-- A caller who refuses a transcript: their words go, what they asked to be arranged stays. The proof of the refusal itself stays in consents.
create function app_forget_words(p_ws uuid, p_conversation uuid) returns void language sql security definer set search_path = public as $$
  update turns set text = '(not kept: the caller did not agree)' where workspace_id = p_ws and conversation_id = p_conversation;
  update memory_items set quote = null where workspace_id = p_ws and conversation_id = p_conversation;
  update concerns set quote = null where workspace_id = p_ws and conversation_id = p_conversation;
  update tool_executions set arguments = arguments - 'quote' where workspace_id = p_ws and conversation_id = p_conversation;
  delete from claim_checks where workspace_id = p_ws and conversation_id = p_conversation;
  delete from evidence where workspace_id = p_ws and conversation_id = p_conversation and kind <> 'record' $$;
create or replace function app_platform_workspaces() returns table (id uuid, name text, slug text, status text, industry text, created_at timestamptz, members bigint, usage_30d numeric)
language sql security definer set search_path = public as $$
  select w.id, w.name, w.slug, w.status, w.industry, w.created_at, (select count(*) from memberships m where m.workspace_id = w.id and m.active), null::numeric from workspaces w order by w.created_at desc $$;
create function app_create_estara_workspace(p_user uuid, p_name text, p_slug text, p_key text, p_country text, p_tz text, p_cur text, p_demo boolean) returns uuid
language plpgsql security definer set search_path = public as $$
declare w uuid;
begin
  insert into workspaces (name, slug, data_key_enc, country, timezone, currency, is_demo) values (p_name, p_slug, p_key, p_country, p_tz, p_cur, p_demo) returning id into w;
  insert into memberships (workspace_id, user_id, role) values (w, p_user, 'owner'); return w;
end $$;
do $$ declare r text; f record; begin
  revoke all on function app_create_workspace(uuid,text,text,text,text,text,text) from estara_app;
  revoke all on function app_erase_deferred(uuid,uuid[]) from public;
  grant execute on function app_erase_deferred(uuid,uuid[]) to estara_app;
  revoke all on function app_forget_words(uuid,uuid) from public;
  grant execute on function app_forget_words(uuid,uuid) to estara_app;
  revoke all on function app_create_estara_workspace(uuid,text,text,text,text,text,text,boolean) from public;
  grant execute on function app_create_estara_workspace(uuid,text,text,text,text,text,text,boolean) to estara_app;
  foreach r in array array['anon','authenticated'] loop
    if exists (select 1 from pg_roles where rolname = r) then
      execute format('revoke all on all tables in schema public from %I', r);
      for f in select oid::regprocedure sig from pg_proc where pronamespace = 'public'::regnamespace and proname ~ '^(app|vos)_' loop execute format('revoke all on function %s from %I', f.sig, r); end loop;
    end if;
  end loop; end $$;
