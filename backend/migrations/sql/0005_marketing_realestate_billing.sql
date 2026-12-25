create table ad_metrics_daily (like _tenant including all, campaign_id uuid not null, day date not null, impressions bigint not null default 0, clicks bigint not null default 0, spend numeric(16,2) not null default 0, conversions numeric(12,2) not null default 0,
  currency text not null, data_source text not null check (data_source in ('api','csv_import','manual')), unique (workspace_id, campaign_id, day, data_source)); select vos_tenant('ad_metrics_daily'); select vos_fk('ad_metrics_daily','campaign_id','campaigns');
create table tracking_links (like _tenant including all, campaign_id uuid, slug text not null unique check (slug ~ '^[a-zA-Z0-9_-]{4,40}$'), target_url text not null check (target_url ~ '^https?://'), utm jsonb not null default '{}', clicks int not null default 0, active boolean not null default true);
select vos_tenant('tracking_links'); select vos_fk('tracking_links','campaign_id','campaigns','null');
create table forms (like _tenant including all, name text not null, public_key text not null unique default encode(gen_random_bytes(12),'hex'), fields jsonb not null, campaign_id uuid, consent_text text not null, thank_you text not null default 'Thank you. We will contact you soon.',
  allowed_origins jsonb not null default '[]', active boolean not null default true); select vos_tenant('forms'); select vos_fk('forms','campaign_id','campaigns','null');
create table landing_pages (like _tenant including all, slug text not null unique check (slug ~ '^[a-z0-9-]{3,60}$'), title text not null, status text not null default 'draft' check (status in ('draft','published')), blocks jsonb not null default '[]', form_id uuid, campaign_id uuid, version int not null default 1, published_blocks jsonb, published_at timestamptz);
select vos_tenant('landing_pages'); select vos_fk('landing_pages','form_id','forms','null'); select vos_fk('landing_pages','campaign_id','campaigns','null');
create table landing_page_versions (like _tenant including all, page_id uuid not null, version int not null, blocks jsonb not null, actor text not null); select vos_tenant('landing_page_versions', true); select vos_fk('landing_page_versions','page_id','landing_pages');
create table visitors (like _tenant including all, anon_id text not null, contact_id uuid, consent boolean not null default false, first_touch jsonb, last_touch jsonb, unique (workspace_id, anon_id)); select vos_tenant('visitors'); select vos_fk('visitors','contact_id','contacts','null');
create table tracking_events (like _tenant including all, visitor_id uuid, kind text not null, url text, campaign_id uuid, attribution jsonb not null default '{}', consent boolean not null default false, event_key text not null, unique (workspace_id, event_key));
select vos_tenant('tracking_events'); select vos_fk('tracking_events','visitor_id','visitors'); select vos_fk('tracking_events','campaign_id','campaigns','null');
create table form_submissions (like _tenant including all, form_id uuid not null, contact_id uuid, lead_id uuid, data jsonb not null, attribution jsonb not null default '{}', submission_key text not null, unique (workspace_id, submission_key));
select vos_tenant('form_submissions'); select vos_fk('form_submissions','form_id','forms'); select vos_fk('form_submissions','contact_id','contacts'); select vos_fk('form_submissions','lead_id','leads','null');
create table attribution_events (like _tenant including all, contact_id uuid not null, campaign_id uuid, touch text not null check (touch in ('first','last')), attribution jsonb not null, unique (workspace_id, contact_id, touch));
select vos_tenant('attribution_events'); select vos_fk('attribution_events','contact_id','contacts'); select vos_fk('attribution_events','campaign_id','campaigns','null');
create function app_public(p_kind text, p_key text) returns table (workspace_id uuid, id uuid) language plpgsql security definer set search_path = public as $$
begin
  if p_kind = 'form' then return query select f.workspace_id, f.id from forms f where f.public_key = p_key and f.active;
  elsif p_kind = 'link' then return query select l.workspace_id, l.id from tracking_links l where l.slug = p_key and l.active;
  elsif p_kind = 'page' then return query select g.workspace_id, g.id from landing_pages g where g.slug = p_key and g.status = 'published';
  elsif p_kind = 'site' then return query select w.id, w.id from workspaces w where w.slug = p_key and w.status = 'active'; end if;
end $$;

-- ---- Real-estate pack. Refers to the core; no core table refers to it.
create table re_developers (like _tenant including all, name text not null, description text, unique (workspace_id, name)); select vos_tenant('re_developers');
create table re_projects (like _tenant including all, developer_id uuid, name text not null, city text not null, locality text, address text, rera_number text, latitude numeric(9,6), longitude numeric(9,6), amenities jsonb not null default '[]', description text, possession_date date,
  construction text not null default 'under_construction' check (construction in ('ready','under_construction','new_launch')), unique (workspace_id, name, city)); select vos_tenant('re_projects'); select vos_fk('re_projects','developer_id','re_developers','null');
create table re_units (like _tenant including all, project_id uuid, code text not null, title text not null, city text not null, locality text, property_type text not null, listing text not null default 'sale' check (listing in ('sale','rent')),
  bedrooms int check (bedrooms >= 0), bathrooms int, area_sqft numeric(12,2), floor int, facing text, furnishing text, parking int, has_lift boolean, price numeric(16,2) not null check (price > 0), currency text not null default 'INR',
  availability text not null default 'available' check (availability in ('available','held','sold','off_market')), construction text not null default 'ready' check (construction in ('ready','under_construction','new_launch')), possession_date date,
  amenities jsonb not null default '[]', nearby jsonb not null default '{}', limitations jsonb not null default '[]', unique (workspace_id, code)); select vos_tenant('re_units'); select vos_fk('re_units','project_id','re_projects','null');
create index on re_units (workspace_id, city, availability, price);
create table re_unit_prices (like _tenant including all, unit_id uuid not null, price numeric(16,2) not null, actor text not null); select vos_tenant('re_unit_prices', true); select vos_fk('re_unit_prices','unit_id','re_units');
create table re_unit_status (like _tenant including all, unit_id uuid not null, availability text not null, actor text not null); select vos_tenant('re_unit_status', true); select vos_fk('re_unit_status','unit_id','re_units');
create table re_media (like _tenant including all, unit_id uuid, project_id uuid, file_id uuid, url text, caption text, check (num_nonnulls(unit_id, project_id) = 1), check (num_nonnulls(file_id, url) = 1));
select vos_tenant('re_media'); select vos_fk('re_media','unit_id','re_units'); select vos_fk('re_media','project_id','re_projects'); select vos_fk('re_media','file_id','files');
create table re_requirements (like _tenant including all, lead_id uuid not null, listing text not null default 'sale', cities jsonb not null default '[]', localities jsonb not null default '[]', property_types jsonb not null default '[]', bedrooms int, budget numeric(16,2), budget_currency text,
  budget_type text not null default 'strict' check (budget_type in ('strict','flexible')), stretch_pct int check (stretch_pct between 0 and 50), purpose text, possession_by date, ready_to_move boolean, financing text, timeline_months int, must jsonb not null default '[]', near jsonb not null default '{}', unique (workspace_id, lead_id));
select vos_tenant('re_requirements'); select vos_fk('re_requirements','lead_id','leads');
create table re_lead_units (like _tenant including all, lead_id uuid not null, unit_id uuid not null, relation text not null check (relation in ('recommended','shortlisted','rejected')), reason text, unique (workspace_id, lead_id, unit_id));
select vos_tenant('re_lead_units'); select vos_fk('re_lead_units','lead_id','leads'); select vos_fk('re_lead_units','unit_id','re_units');
create table re_visit_slots (like _tenant including all, place_id uuid not null, starts_at timestamptz not null, capacity int not null check (capacity > 0), unique (workspace_id, place_id, starts_at)); select vos_tenant('re_visit_slots');
create table re_site_visits (like _tenant including all, meeting_id uuid not null, unit_id uuid not null, slot_id uuid not null, proposed_slot_id uuid, unique (workspace_id, meeting_id)); select vos_tenant('re_site_visits');
select vos_fk('re_site_visits','meeting_id','meetings'); select vos_fk('re_site_visits','unit_id','re_units'); select vos_fk('re_site_visits','slot_id','re_visit_slots'); select vos_fk('re_site_visits','proposed_slot_id','re_visit_slots','null');

create table usage_events (like _tenant including all, event_key text not null, meter text not null, quantity numeric(18,4) not null, unit text not null, provider text, agent_id uuid, call_id uuid, cost numeric(14,6) not null default 0, occurred_at timestamptz not null default now(), unique (workspace_id, event_key));
select vos_tenant('usage_events', true); create index on usage_events (workspace_id, occurred_at, meter);
create table price_books (like _tenant including all, meter text not null, provider text not null default '*', unit_cost numeric(14,6) not null, unit_price numeric(14,6) not null default 0, currency text not null default 'INR', unique (workspace_id, meter, provider)); select vos_tenant('price_books');
create table limits (like _tenant including all, meter text not null, monthly numeric(18,4) not null check (monthly >= 0), warn_pct int not null default 80, action text not null default 'warn' check (action in ('warn','block')), unique (workspace_id, meter)); select vos_tenant('limits');
create table plans (id uuid primary key default gen_random_uuid(), key text not null unique, name text not null, monthly_price numeric(12,2) not null, currency text not null default 'INR', included jsonb not null default '{}', overage jsonb not null default '{}', features jsonb not null default '[]', max_members int, active boolean not null default true);
alter table plans enable row level security; create policy plans_read on plans for select to voiceos_app using (active); grant select on plans to voiceos_app;
create table subscriptions (like _tenant including all, plan_id uuid not null references plans(id), status text not null default 'active' check (status in ('trial','active','past_due','cancelled')), period_start date not null, period_end date not null, unique (workspace_id)); select vos_tenant('subscriptions');
create table invoices (like _tenant including all, number text not null, period_start date not null, period_end date not null, currency text not null, lines jsonb not null, total numeric(14,2) not null, status text not null default 'open' check (status in ('open','paid','void')), payment_link text, payment_ref text, paid_at timestamptz,
  unique (workspace_id, number), unique (workspace_id, period_start)); select vos_tenant('invoices');
create function app_save_plan(p jsonb) returns uuid language sql security definer set search_path = public as $$
  insert into plans (key,name,monthly_price,currency,included,overage,features,max_members,active) values (p->>'key', p->>'name', (p->>'monthly_price')::numeric, coalesce(p->>'currency','INR'), coalesce(p->'included','{}'), coalesce(p->'overage','{}'), coalesce(p->'features','[]'), (p->>'max_members')::int, coalesce((p->>'active')::boolean,true))
  on conflict (key) do update set name=excluded.name, monthly_price=excluded.monthly_price, currency=excluded.currency, included=excluded.included, overage=excluded.overage, features=excluded.features, max_members=excluded.max_members, active=excluded.active returning id $$;
create or replace function app_platform_workspaces() returns table (id uuid, name text, slug text, status text, industry text, created_at timestamptz, members bigint, usage_30d numeric)
language sql security definer set search_path = public as $$
  select w.id, w.name, w.slug, w.status, w.industry, w.created_at, (select count(*) from memberships m where m.workspace_id = w.id and m.active),
  (select coalesce(sum(cost),0) from usage_events u where u.workspace_id = w.id and u.occurred_at > now() - interval '30 days') from workspaces w order by w.created_at desc $$;
do $$ declare f record; begin
  for f in select oid::regprocedure as sig from pg_proc where pronamespace = 'public'::regnamespace and proname like 'app\_%' loop
    execute format('revoke all on function %s from public', f.sig); execute format('grant execute on function %s to voiceos_app', f.sig);
  end loop; end $$;
-- Supabase exposes `public` through its REST roles: give those roles nothing at all.
alter table _tenant enable row level security; alter table alembic_version enable row level security;
do $$ declare r text; f record; begin
  foreach r in array array['anon','authenticated'] loop
    if exists (select 1 from pg_roles where rolname = r) then
      execute format('revoke all on all tables in schema public from %I', r);
      for f in select oid::regprocedure as sig from pg_proc where pronamespace = 'public'::regnamespace and proname ~ '^(app|vos)_' loop
        execute format('revoke all on function %s from %I', f.sig, r);
      end loop;
    end if;
  end loop; end $$;
