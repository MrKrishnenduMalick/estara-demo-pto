"""What ESTARA V1 leaves out cannot be reached: not through a route, a record name, a job, a connection or the database."""
import re
import uuid

import psycopg
import pytest

from estara.platform import jobs
from estara.platform.crud import REG
from estara.platform.db import tx
from estara.platform.integrations import KINDS
from estara.platform.web import ALL_PERMISSIONS
from estara.telephony import providers, service

from .conftest import OWNER
from .test_telephony import line

GONE = ("campaign", "marketing", "ads", "ad-", "attribution", "tracking", "roas", "landing", "forms", "dial", "outbound", "workflow", "billing", "invoice", "subscription", "plans", "price-book", "limits", "usage", "razorpay", "payment", "custom-field", "custom-value", "tags")




async def test_no_route_record_job_or_connection_of_a_deferred_feature_exists(app):
    from estara.entrypoints.voice import app as voice
    everything = list(app.openapi()["paths"]) + list(voice.openapi()["paths"]) + list(REG) + list(jobs.HANDLERS) + ALL_PERMISSIONS + list(KINDS)
    assert len(everything) > 120 and [x for x in everything if any(w in x.lower() for w in GONE if w != "ads") or "ads" in re.split(r"[^a-z]+", x.lower())] == []
    assert not any(hasattr(p, "dial") for p in providers.PROVIDERS.values()) and not hasattr(service, "place")
    assert {k["kind"] for k in KINDS.values()} == {"voice", "messaging", "telephony"}


@pytest.mark.parametrize("method,path", [("POST", "/v1/calls"), ("POST", "/v1/calls/check"), ("GET", "/v1/usage"), ("GET", "/v1/billing"), ("PUT", "/v1/platform/plans"), ("POST", "/v1/billing/subscription"), ("GET", "/v1/marketing/performance"), ("GET", "/v1/analytics/overview"), ("GET", "/p/site"), ("POST", "/v1/public/forms/x"), ("POST", "/v1/track"), ("GET", "/l/x"),
                                         ("POST", "/v1/webhooks/razorpay/x"), ("POST", "/v1/webhooks/meta/x"), ("POST", "/v1/webhooks/google/x"), ("POST", "/v1/webhooks/lead_api/x")] + [(m, f"/v1/r/{n}") for n in ("campaigns", "tracking-links", "ad-metrics", "forms", "landing-pages", "dial-campaigns", "dial-attempts", "workflows", "workflow-runs", "limits", "price-books", "invoices", "tags", "custom-fields") for m in ("GET", "POST")])
async def test_deferred_routes_answer_not_found(workspace, method, path):
    o = await workspace()
    r = await o.http.request(method, path, headers={"authorization": f"Bearer {o.token}", "x-workspace-id": str(o.ws)}, **({"json": {}} if method != "GET" else {}))
    assert r.status_code in (404, 405), r.text


async def test_deferred_connections_cannot_be_added_or_revived(workspace):
    o = await workspace()
    for name in ("razorpay", "meta_ads", "google_ads", "linkedin_ads", "lead_api"):
        await o.post("/v1/integrations", {"provider": name, "secrets": {}, "config": {}}, 422)
    async with tx(o.ws) as t:
        i = await t.insert("integrations", kind="payments", provider="razorpay", label="old", secrets_enc="", status="disabled")
    await o.post(f"/v1/integrations/{i['id']}/disable", status=404)
    assert (await o.get("/v1/integrations"))["items"] == []


async def test_the_database_refuses_the_application_every_deferred_table(workspace):
    o = await workspace()
    with psycopg.connect(OWNER) as c:
        names = [r[0] for r in c.execute("select name from deferred_tables")]
        missing = c.execute("select name from deferred_tables where to_regclass(name) is null").fetchall()
        rights = c.execute("select count(*) from information_schema.role_table_grants where grantee='estara_app' and table_name in (select name from deferred_tables)").fetchone()[0]
        old_role = c.execute("select count(*) from information_schema.role_table_grants where grantee='voiceos_app'").fetchone()[0]
    assert len(names) == 24 and not missing and rights == 0 and old_role == 0
    for n in names:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            async with tx(o.ws) as t:
                await t.all(f"select 1 from {n}")
    for fn in ("app_public('form','x')", "app_save_plan('{}')"):
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            async with tx(o.ws) as t:
                await t.all(f"select {fn}")


async def test_no_outbound_call_can_be_recorded_or_answered(workspace):
    o = await workspace(); i, _, _ = await line(o, number="+913345000050")
    with pytest.raises(psycopg.errors.CheckViolation):
        async with tx(o.ws) as t:
            await t.insert("calls", provider="vobiz", external_call_id="x", direction="outbound")
    async with tx(o.ws) as t:
        row = await t.get("integrations", i["id"])
    said = await service.answer(o.ws, row, providers.Event("out-1", "ringing", "+919800000001", "+913345000050", outbound=True))
    assert "<Stream" not in said and (await o.get("/v1/r/calls"))["total"] == 0
    await o.patch("/v1/workspace", {"settings": {"outbound_enabled": True}}, 422)


async def test_leads_come_only_from_calls_and_staff(workspace):
    o = await workspace()
    await o.post("/v1/contacts", {"full_name": "A", "phone": "9830000201", "source": "website"}, 422)
    ct = await o.post("/v1/contacts", {"full_name": "A", "phone": "9830000201", "source": "manual"})
    assert {s["key"] for s in (await o.get("/v1/r/sources"))["items"]} == {"inbound_call", "manual"}
    await o.post("/v1/r/sources", {"key": "website", "label": "Website"}, 405)
    ld = (await o.get("/v1/r/leads"))["items"][0]; assert ld["source"] == "Added by staff"
    direct = await o.post("/v1/r/leads", {"contact_id": ct["id"], "title": "Second"}); assert direct["source"] == "Added by staff"
    with pytest.raises(psycopg.errors.CheckViolation):
        async with tx(o.ws) as t:
            s = await t.insert("lead_sources", key="website", label="Website")
            await t.update("leads", ld["id"], source_id=s["id"])


async def test_a_real_installation_moves_forward_without_losing_anything():
    """The five earlier migrations run first, with data in the tables ESTARA no longer uses. Nothing may be dropped."""
    from alembic import command
    from alembic.config import Config

    from .conftest import fresh
    url = fresh("upgrade")
    import os
    keep = os.environ["MIGRATION_DATABASE_URL"]; os.environ["MIGRATION_DATABASE_URL"] = url
    try:
        command.upgrade(Config("alembic.ini"), "0005")
        w, u = uuid.uuid4(), uuid.uuid4()
        with psycopg.connect(url) as c:
            c.execute("insert into users (id,email) values (%s,'a@x.example.com')", (u,))
            c.execute("insert into workspaces (id,name,slug,data_key_enc,industry) values (%s,'Old','old','k','clinic')", (w,))
            c.execute("insert into memberships (workspace_id,user_id,role) values (%s,%s,'owner')", (w, u))
            s = c.execute("insert into lead_sources (workspace_id,key,label) values (%s,'phone','Phone'),(%s,'referral','Referral') returning id", (w, w)).fetchall()
            s2 = c.execute("select id from lead_sources where key='referral'").fetchone()[0]; s1 = next(x[0] for x in s if x[0] != s2)
            ct = c.execute("insert into contacts (workspace_id,full_name) values (%s,'P') returning id", (w,)).fetchone()[0]
            for x in (s1, s2, None):
                c.execute("insert into leads (workspace_id,contact_id,source_id) values (%s,%s,%s)", (w, ct, x))
            c.execute("insert into meetings (workspace_id,contact_id,title,starts_at,ends_at,status,confirmed_by) values (%s,%s,'V',now()+interval '1 day',now()+interval '25 hours','confirmed',%s)", (w, ct, u))
            c.execute("insert into campaigns (workspace_id,name) values (%s,'Diwali')", (w,)); c.execute("insert into tags (workspace_id,name) values (%s,'vip')", (w,))
            c.execute("insert into calls (workspace_id,provider,external_call_id,direction) values (%s,'t','1','outbound')", (w,))
            un = c.execute("insert into re_units (workspace_id,code,title,city,property_type,price,currency) values (%s,'U','U','X','villa',5,'AED') returning id", (w,)).fetchone()[0]
            c.execute("insert into re_unit_prices (workspace_id,unit_id,price,actor) values (%s,%s,5,'x')", (w, un))
            c.execute("insert into agents (workspace_id,name,first_message,max_minutes) values (%s,'R','Hi',8)", (w,))
        command.upgrade(Config("alembic.ini"), "head")
        with psycopg.connect(url) as c:
            def one(q): return c.execute(q).fetchone()[0]
            assert [one(f"select count(*) from {t}") for t in ("campaigns", "tags", "calls", "leads", "meetings")] == [1, 1, 1, 3, 1]
            assert one("select confirmed_by_user_id from meetings") == u and one("select currency from re_unit_prices") == "AED" and one("select max_minutes from agents") == 15 and one("select country from workspaces") == "IN"
            assert sorted(r[0] for r in c.execute("select s.key from leads l join lead_sources s on s.id=l.source_id")) == ["inbound_call", "manual", "referral"]
            c.execute("update meetings set title='V2'"); c.execute("update leads set title='still editable'")
    finally:
        os.environ["MIGRATION_DATABASE_URL"] = keep


