create extension if not exists pgcrypto;
create extension if not exists pg_trgm;
create extension if not exists vector;

-- Template for tenant tables: `create table x (like _tenant including all, ...)`.
create table _tenant (
  id uuid primary key default gen_random_uuid(),
  workspace_id uuid not null,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create function vos_touch() returns trigger language plpgsql as $$
begin new.updated_at = now(); return new; end $$;
create function vos_append_only() returns trigger language plpgsql as $$
begin
  -- Depth 2: a foreign key is clearing a link because the record it pointed to was deleted. The facts stay as they were.
  if pg_trigger_depth() > 1 then return new; end if;
  raise exception '% is append-only', tg_table_name;
end $$;
create function vos_ws() returns uuid language sql stable as
$$ select nullif(current_setting('app.workspace_id', true), '')::uuid $$;

create table workspaces (
  id uuid primary key default gen_random_uuid(),
  name text not null check (length(name) between 1 and 120),
  slug text not null unique,
  industry text,
  timezone text not null default 'Asia/Kolkata',
  currency text not null default 'INR',
  status text not null default 'active' check (status in ('active','suspended','closed')),
  data_key_enc text not null,
  settings jsonb not null default '{}',
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);
alter table workspaces enable row level security;
alter table workspaces force row level security;
create policy ws_self on workspaces to voiceos_app using (id = vos_ws()) with check (id = vos_ws());
grant select, update on workspaces to voiceos_app;

-- Makes a table a tenant table: owner FK, composite key, forced RLS, grants, updated_at.
create function vos_tenant(t text, append_only boolean default false) returns void language plpgsql as $$
begin
  execute format('alter table %I add foreign key (workspace_id) references workspaces(id) on delete cascade', t);
  execute format('alter table %I add unique (workspace_id, id)', t);
  execute format('alter table %I enable row level security', t);
  execute format('alter table %I force row level security', t);
  execute format('create policy tenant on %I to voiceos_app using (workspace_id = vos_ws()) with check (workspace_id = vos_ws())', t);
  if append_only then
    execute format('grant select, insert on %I to voiceos_app', t);
    execute format('create trigger keep before update on %I for each row execute function vos_append_only()', t);
  else
    execute format('grant select, insert, update, delete on %I to voiceos_app', t);
    execute format('create trigger touch before update on %I for each row execute function vos_touch()', t);
  end if;
end $$;
-- Foreign key that includes workspace_id, so a row can never point into another workspace.
create function vos_fk(t text, col text, target text, on_del text default 'cascade') returns void language plpgsql as $$
begin
  execute format('alter table %I add foreign key (workspace_id, %I) references %I(workspace_id, id) on delete %s',
    t, col, target, case when on_del = 'null' then format('set null (%I)', col) else on_del end);
  execute format('create index on %I (workspace_id, %I)', t, col);
end $$;

create table users (
  id uuid primary key default gen_random_uuid(),
  auth_subject text unique,
  email text not null unique check (email = lower(email)),
  full_name text not null default '',
  password_hash text,
  token_version int not null default 1,
  is_platform_admin boolean not null default false,
  last_login_at timestamptz,
  created_at timestamptz not null default now()
);
alter table users enable row level security; alter table users force row level security;

create table memberships (
  like _tenant including all,
  user_id uuid not null references users(id) on delete cascade,
  role text not null default 'agent',
  active boolean not null default true,
  unique (workspace_id, user_id)
);
select vos_tenant('memberships');
create policy users_in_ws on users for select to voiceos_app using (exists (
  select 1 from memberships m where m.user_id = users.id and m.workspace_id = vos_ws()));
grant select (id, email, full_name, last_login_at, created_at) on users to voiceos_app;

create table roles (like _tenant including all, key text not null, label text not null,
  permissions jsonb not null default '[]', unique (workspace_id, key));
select vos_tenant('roles');
create table teams (like _tenant including all, name text not null, unique (workspace_id, name));
select vos_tenant('teams');
create table team_members (like _tenant including all, team_id uuid not null, membership_id uuid not null,
  unique (workspace_id, team_id, membership_id));
select vos_tenant('team_members'); select vos_fk('team_members','team_id','teams'); select vos_fk('team_members','membership_id','memberships');
create table invitations (like _tenant including all, email text not null, role text not null,
  token_hash text not null unique, expires_at timestamptz not null, accepted_at timestamptz, invited_by uuid);
select vos_tenant('invitations');
create table support_access (like _tenant including all, admin_user_id uuid not null references users(id),
  reason text not null check (length(reason) >= 10), expires_at timestamptz not null, revoked_at timestamptz);
select vos_tenant('support_access');

create table audit_log (like _tenant including all, actor_id uuid, actor text not null, action text not null,
  entity text, entity_id text, detail jsonb not null default '{}', ip text);
select vos_tenant('audit_log', true); create index on audit_log (workspace_id, created_at desc);

create table jobs (like _tenant including all, kind text not null, payload jsonb not null default '{}',
  run_at timestamptz not null default now(), status text not null default 'queued'
    check (status in ('queued','running','done','failed','cancelled')),
  attempts int not null default 0, max_attempts int not null default 5, dedupe_key text,
  locked_at timestamptz, last_error text, finished_at timestamptz, unique (workspace_id, dedupe_key));
select vos_tenant('jobs'); create index jobs_due on jobs (run_at) where status in ('queued','running');

create table webhook_inbox (like _tenant including all, provider text not null, external_event_id text not null,
  kind text, payload jsonb not null, status text not null default 'received', error text, processed_at timestamptz,
  unique (workspace_id, provider, external_event_id));
select vos_tenant('webhook_inbox');

create table files (like _tenant including all, name text not null, content_type text not null, size bigint not null,
  storage_key text not null, purpose text not null, sha256 text not null, uploaded_by uuid);
select vos_tenant('files');

-- Encrypted credentials for every external integration (telephony, ads, messaging, payments, voice).
create table integrations (like _tenant including all, kind text not null, provider text not null, label text not null,
  secrets_enc text, hints jsonb not null default '{}', config jsonb not null default '{}',
  webhook_token text not null unique default encode(gen_random_bytes(24),'hex'),
  status text not null default 'untested' check (status in ('untested','ok','error','disabled')),
  last_error text, last_tested_at timestamptz, unique (workspace_id, provider, label));
select vos_tenant('integrations');

create table rate_hits (bucket text not null, window_start timestamptz not null, hits int not null default 1,
  primary key (bucket, window_start));
alter table rate_hits enable row level security;

-- ---- Narrow doors across workspaces. Everything else goes through RLS.
create function app_rate_hit(p_bucket text, p_window int) returns int language plpgsql security definer set search_path = public as $$
declare w timestamptz := to_timestamp(floor(extract(epoch from now()) / p_window) * p_window); n int;
begin
  insert into rate_hits values (p_bucket, w, 1) on conflict (bucket, window_start)
    do update set hits = rate_hits.hits + 1 returning hits into n;
  if random() < 0.01 then delete from rate_hits where window_start < now() - interval '1 day'; end if;
  return n;
end $$;
create function app_user_by_email(p text) returns setof users language sql security definer set search_path = public as
$$ select * from users where email = lower(p) $$;
create function app_user_by_id(p uuid) returns setof users language sql security definer set search_path = public as
$$ select * from users where id = p $$;
create function app_user_by_subject(p text) returns setof users language sql security definer set search_path = public as
$$ select * from users where auth_subject = p $$;
create function app_save_user(p_email text, p_name text, p_subject text, p_hash text) returns users language sql security definer set search_path = public as $$
  insert into users (email, full_name, auth_subject, password_hash) values (lower(p_email), coalesce(p_name,''), p_subject, p_hash)
  on conflict (email) do update set auth_subject = coalesce(users.auth_subject, excluded.auth_subject),
    full_name = case when users.full_name = '' then excluded.full_name else users.full_name end returning * $$;
create function app_touch_login(p uuid) returns void language sql security definer set search_path = public as
$$ update users set last_login_at = now() where id = p $$;
create function app_set_password(p uuid, p_hash text) returns void language sql security definer set search_path = public as
$$ update users set password_hash = p_hash, token_version = token_version + 1 where id = p $$;
create function app_revoke_sessions(p uuid) returns void language sql security definer set search_path = public as
$$ update users set token_version = token_version + 1 where id = p $$;
create function app_memberships(p uuid) returns table (workspace_id uuid, name text, slug text, role text, industry text, currency text, timezone text)
language sql security definer set search_path = public as $$
  select w.id, w.name, w.slug, m.role, w.industry, w.currency, w.timezone from memberships m join workspaces w on w.id = m.workspace_id
  where m.user_id = p and m.active and w.status = 'active' order by w.name $$;
create function app_create_workspace(p_user uuid, p_name text, p_slug text, p_key text, p_industry text, p_tz text, p_cur text) returns uuid
language plpgsql security definer set search_path = public as $$
declare w uuid;
begin
  insert into workspaces (name, slug, data_key_enc, industry, timezone, currency) values (p_name, p_slug, p_key, p_industry, p_tz, p_cur) returning id into w;
  insert into memberships (workspace_id, user_id, role) values (w, p_user, 'owner'); return w;
end $$;
create function app_invitation(p_hash text) returns table (workspace_id uuid, id uuid, email text, role text)
language sql security definer set search_path = public as $$
  select workspace_id, id, email, role from invitations where token_hash = p_hash and accepted_at is null and expires_at > now() $$;
create function app_workspaces_active() returns setof uuid language sql security definer set search_path = public as
$$ select id from workspaces where status = 'active' $$;
create function app_all_workspaces() returns setof uuid language sql security definer set search_path = public as $$ select id from workspaces $$;
create function app_platform_workspaces() returns table (id uuid, name text, slug text, status text, industry text, created_at timestamptz, members bigint, usage_30d numeric)
language sql security definer set search_path = public as $$
  select w.id, w.name, w.slug, w.status, w.industry, w.created_at, (select count(*) from memberships m where m.workspace_id = w.id and m.active), 0::numeric
  from workspaces w order by w.created_at desc $$;
create function app_set_workspace_status(p uuid, s text) returns void language sql security definer set search_path = public as
$$ update workspaces set status = s where id = p $$;
create function app_integration(p_token text) returns table (workspace_id uuid, id uuid, provider text, kind text)
language sql security definer set search_path = public as
$$ select workspace_id, id, provider, kind from integrations where webhook_token = p_token and status <> 'disabled' $$;
create function app_claim_jobs(n int) returns setof jobs language sql security definer set search_path = public as $$
  update jobs set status = 'running', attempts = attempts + 1, locked_at = now() where id in (
    select id from jobs where (status = 'queued' and run_at <= now()) or (status = 'running' and locked_at < now() - interval '15 minutes')
    order by run_at limit n for update skip locked) returning * $$;
do $$ declare f record; begin
  for f in select oid::regprocedure as sig from pg_proc where pronamespace = 'public'::regnamespace and proname like 'app\_%' loop
    execute format('revoke all on function %s from public', f.sig); execute format('grant execute on function %s to voiceos_app', f.sig);
  end loop; end $$;
grant execute on function vos_ws() to voiceos_app;
