"""Who may confirm a site visit: checked by the API and, separately, by the database."""
from datetime import UTC, datetime

import psycopg
import pytest

from estara.platform.db import tx

from .test_realestate import lead, stock


async def visit(o):
    u = await stock(o); _, ld = await lead(o)
    s = await o.get(f"/v1/realestate/units/{u['A1']['id']}/slots")
    return await o.post("/v1/realestate/visits", {"lead_id": ld["id"], "unit_id": u["A1"]["id"], "starts_at": s[0]["starts_at"]}), u, s


async def me(u):
    return (await u.get("/v1/auth/me"))["id"]


async def confirm_in_db(ws, vid, actor, by):
    async with tx(ws, actor) as t:
        await t.run("update meetings set status='confirmed', confirmed_by_user_id=%(b)s, confirmed_at=now() where id=%(i)s", b=by, i=vid)


async def test_only_authorised_staff_of_this_workspace_confirm(workspace, join):
    o, other = await workspace(), await workspace()
    m, _, _ = await visit(o); viewer, sales, gone = await join(o, "viewer"), await join(o, "agent"), await join(o, "agent")
    await o.patch(f"/v1/members/{gone.mid}", {"active": False})
    await viewer.post(f"/v1/meetings/{m['id']}/status", {"status": "confirmed"}, 403)
    await gone.post(f"/v1/meetings/{m['id']}/status", {"status": "confirmed"}, 403)
    await other.post(f"/v1/meetings/{m['id']}/status", {"status": "confirmed"}, 404)
    ids = {n: await me(u) for n, u in {"o": o, "other": other, "viewer": viewer, "sales": sales, "gone": gone}.items()}
    # The same through the database, as if the code above were wrong: nobody signed in, a stranger, a viewer, a former member, or somebody else's name.
    for actor, by in ((None, ids["o"]), (ids["other"], ids["other"]), (ids["viewer"], ids["viewer"]), (ids["gone"], ids["gone"]), (ids["sales"], ids["o"])):
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            await confirm_in_db(o.ws, m["id"], actor, by)
    with pytest.raises(psycopg.errors.InsufficientPrivilege):  # nor can a visit be born confirmed
        async with tx(o.ws) as t:
            await t.insert("meetings", contact_id=m["contact_id"], title="x", starts_at=datetime(2030, 1, 1, tzinfo=UTC), ends_at=datetime(2030, 1, 2, tzinfo=UTC), status="confirmed", confirmed_by_user_id=ids["o"])
    r = await sales.post(f"/v1/meetings/{m['id']}/status", {"status": "confirmed"})
    assert r["confirmed_by_user_id"] == ids["sales"] and r["confirmed_at"]
    v = (await o.get("/v1/r/site-visits"))["items"][0]
    assert v["confirmed_by_name"] and v["unit"]["code"] == "A1" and v["contact_name"] == "Buyer 0"


async def test_a_custom_role_confirms_only_with_the_permission(workspace, join):
    o = await workspace(); m, _, _ = await visit(o)
    for key, perms, status in (("desk", ["crm.read", "crm.write"], 403), ("host", ["crm.read", "crm.write", "meetings.confirm"], 200)):
        await o.post("/v1/roles", {"key": key, "label": key, "permissions": perms})
        u = await join(o, key)
        await u.post(f"/v1/meetings/{m['id']}/status", {"status": "confirmed"}, status)


async def test_a_salesperson_is_assigned_and_times_can_be_closed(workspace, join):
    o = await workspace(); m, u, s = await visit(o); a = await join(o, "agent")
    assert (await o.patch(f"/v1/r/site-visits/{m['id']}", {"host_id": a.mid}))["host_name"]
    await o.patch(f"/v1/r/site-visits/{m['id']}", {"status": "confirmed"}, 422)
    slots = (await o.get("/v1/r/visit-slots"))["items"]
    taken = next(x for x in slots if x["starts_at"] == s[0]["starts_at"]); free = next(x for x in slots if x["starts_at"] == s[1]["starts_at"])
    assert taken["taken"] == 1 and taken["place"] == "Lake View"
    await o.patch(f"/v1/r/visit-slots/{free['id']}", {"closed": True})
    assert free["starts_at"] not in [x["starts_at"] for x in await o.get(f"/v1/realestate/units/{u['A1']['id']}/slots")]
    _, ld = await lead(o, 2)
    assert "no visit at that time" in (await o.post("/v1/realestate/visits", {"lead_id": ld["id"], "unit_id": u["A1"]["id"], "starts_at": free["starts_at"]}, 409))["error"]


async def test_every_match_keeps_its_evidence_and_rejection(workspace, slot, model):
    from .test_ai import agent, chat, tool_results
    o = await workspace(); await slot(o); await stock(o); a = await agent(o); _, say = await chat(o, a)
    model.script = lambda m, t: "Lake View A1 fits you." if tool_results(m) else [("remember", {"key": "city", "value": ["Kolkata"], "quote": "in Kolkata"}), ("remember", {"key": "bedrooms", "value": 3, "quote": "three bedrooms"}), ("search_properties", {})]
    await say("I need three bedrooms in Kolkata")
    model.script = lambda m, t: "Noted." if tool_results(m) else [("not_interested", {"property_id": "A2", "reason": "Too costly"})]
    await say("Not the second one, too costly")
    ld = (await o.get("/v1/r/leads"))["items"][0]
    d = await o.get(f"/v1/realestate/leads/{ld['id']}")
    x = {r["code"]: r for r in d["units"]}
    assert x["A1"]["relation"] == "recommended" and "3 BHK" in x["A1"]["fit"] and x["A1"]["conversation_id"] and x["A2"]["relation"] == "rejected" and x["A2"]["reason"] == "Too costly"
    assert any(e["source"] == "A1" and "85 lakh" in e["content"] for e in d["evidence"])
    r = (await o.get("/v1/r/requirements"))["items"][0]
    assert r["bedrooms"] == 3 and r["matched"] == 1 and r["rejected"] == 1


async def test_currency_follows_the_country_and_history_keeps_it(workspace):
    o = await workspace("AE")
    u = await o.post("/v1/r/units", {"code": "D1", "title": "Marina", "city": "Dubai", "property_type": "apartment", "price": 1200000})
    assert u["currency"] == "AED"
    await o.patch(f"/v1/r/units/{u['id']}", {"price": 1300000, "availability": "held"})
    assert [(p["price"], p["currency"]) for p in (await o.get(f"/v1/r/unit-prices?unit_id={u['id']}"))["items"]] == [(1300000, "AED"), (1200000, "AED")]
    assert [s["availability"] for s in (await o.get(f"/v1/r/unit-status?unit_id={u['id']}"))["items"]] == ["held", "available"]
    c = await o.post("/v1/contacts", {"full_name": "Local", "phone": "050 123 4567"})
    assert c["points"][0]["value"] == "+971501234567"
