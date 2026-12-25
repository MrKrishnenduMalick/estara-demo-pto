-- ESTARA V1 scope. Tables of deferred features keep their data, but the application role loses every right to them,
-- so no route, job or mistake in the code can reach them. Nothing is dropped.
create or replace function vos_tenant(t text, append_only boolean default false) returns void language plpgsql as $$
begin
  execute format('alter table %I add foreign key (workspace_id) references workspaces(id) on delete cascade', t);
  execute format('alter table %I add unique (workspace_id, id)', t);
  execute format('alter table %I enable row level security', t);
  execute format('alter table %I force row level security', t);
  execute format('create policy tenant on %I to estara_app using (workspace_id = vos_ws()) with check (workspace_id = vos_ws())', t);
  if append_only then
    execute format('grant select, insert on %I to estara_app', t);
    execute format('create trigger keep before update on %I for each row execute function vos_append_only()', t);
  else
    execute format('grant select, insert, update, delete on %I to estara_app', t);
    execute format('create trigger touch before update on %I for each row execute function vos_touch()', t);
  end if;
end $$;

create table deferred_tables (name text primary key, reason text not null);
alter table deferred_tables enable row level security;
insert into deferred_tables values
  ('campaigns','marketing campaigns'), ('ad_metrics_daily','advertising results'), ('tracking_links','advertising attribution'), ('tracking_events','advertising attribution'),
  ('visitors','advertising attribution'), ('attribution_events','advertising attribution'), ('forms','website forms'), ('form_submissions','website forms'),
  ('landing_pages','marketing pages'), ('landing_page_versions','marketing pages'), ('dial_campaigns','outbound calling'), ('dial_attempts','outbound calling'),
  ('workflows','marketing automation'), ('workflow_runs','marketing automation'), ('tags','universal CRM'), ('taggables','universal CRM'), ('custom_fields','universal CRM'), ('custom_values','universal CRM'),
  ('plans','internal billing'), ('subscriptions','internal billing'), ('invoices','internal billing'), ('price_books','internal billing'), ('limits','internal billing'), ('usage_events','internal billing');

do $$ declare r record; begin
  for r in select tablename, policyname from pg_policies where schemaname = 'public' and 'voiceos_app' = any(roles) loop
    execute format('alter policy %I on %I to estara_app', r.policyname, r.tablename);
  end loop;
  for r in select c.relname, a.privilege_type p from pg_class c cross join lateral aclexplode(c.relacl) a join pg_roles g on g.oid = a.grantee
           where c.relnamespace = 'public'::regnamespace and c.relkind = 'r' and g.rolname = 'voiceos_app' loop
    if not exists (select 1 from deferred_tables d where d.name = r.relname) then
      execute format('grant %s on %I to estara_app', r.p, r.relname);
    end if;
    execute format('revoke all on %I from voiceos_app', r.relname);
  end loop;
  revoke all (id, email, full_name, last_login_at, created_at) on users from voiceos_app;
  grant select (id, email, full_name, last_login_at, created_at) on users to estara_app;
  for r in select oid::regprocedure sig, proname from pg_proc where pronamespace = 'public'::regnamespace and (proname like 'app\_%' or proname = 'vos_ws') loop
    execute format('revoke all on function %s from voiceos_app', r.sig);
    if r.proname not in ('app_public', 'app_save_plan') then execute format('grant execute on function %s to estara_app', r.sig); end if;
  end loop;
  revoke usage on schema public from voiceos_app;
end $$;

-- Connections that belong to deferred features can no longer be used.
update integrations set status = 'disabled' where kind in ('ads', 'payments', 'api');
update jobs set status = 'cancelled' where status = 'queued' and (kind like 'ads.%' or kind like 'workflow.%' or kind like 'dialer.%' or kind like 'billing.%' or kind like 'usage.%');
update dial_campaigns set status = 'paused' where status = 'running';
update landing_pages set status = 'draft' where status = 'published';

-- ESTARA answers calls. New outbound call records are refused; old ones stay readable.
create function vos_inbound_only() returns trigger language plpgsql as $$
begin
  if new.direction <> 'inbound' then raise exception 'ESTARA V1 is inbound only' using errcode = 'check_violation'; end if;
  return new;
end $$;
create trigger inbound_only before insert on calls for each row execute function vos_inbound_only();

update roles set permissions = coalesce((select jsonb_agg(distinct replace(p, 'industry.', 'inventory.')) from jsonb_array_elements_text(permissions) p
  where p not like 'marketing.%' and p not in ('usage.read', 'billing.manage')), '[]');
