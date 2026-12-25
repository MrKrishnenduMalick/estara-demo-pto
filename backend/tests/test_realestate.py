import asyncio
from datetime import UTC, datetime, timedelta

from estara.platform.db import tx
from estara.platform.errors import Problem
from estara.realestate import service

from .test_ai import agent, chat, last_user, tool_results


async def stock(o):
    p = await o.post("/v1/r/projects", {"name": "Lake View", "city": "Kolkata", "locality": "New Town", "amenities": ["gym"], "address": "Action Area 1"})
    base = {"city": "Kolkata", "property_type": "apartment"}
    out = {}
    for code, extra in {"A1": {"title": "Lake View A1", "project_id": p["id"], "price": 8500000, "bedrooms": 3, "locality": "New Town", "has_lift": True, "parking": 1, "nearby": {"metro": 1.2}, "limitations": ["Faces a busy road"]}, "A2": {"title": "Lake View A2", "project_id": p["id"], "price": 9500000, "bedrooms": 3, "locality": "New Town"},
                        "B1": {"title": "Garia Home", "price": 6000000, "bedrooms": 2, "locality": "Garia", "has_lift": False}, "C1": {"title": "Sold One", "price": 7000000, "bedrooms": 3, "availability": "sold"}}.items():
        out[code] = await o.post("/v1/r/units", {**base, "code": code, **extra})
    await o.post("/v1/r/units", {"code": "P1", "title": "Pune Flat", "city": "Pune", "property_type": "apartment", "price": 5000000, "bedrooms": 3})
    return out


async def lead(o, n=0):
    ct = await o.post("/v1/contacts", {"full_name": f"Buyer {n}", "phone": f"98330000{n:02d}", "source": "manual"})
    return ct, (await o.get(f"/v1/r/leads?contact_id={ct['id']}"))["items"][0]


async def test_matching_explains_fits_and_misses(workspace):
    o = await workspace(); await stock(o); _, ld = await lead(o)
    r = await o.put(f"/v1/realestate/leads/{ld['id']}", {"cities": ["calcutta"], "bedrooms": 3, "budget": 9000000})
    assert [x["unit"]["code"] for x in r["matches"]["exact"]] == ["A1"] and "within budget" in r["matches"]["exact"][0]["fit"]
    r = await o.put(f"/v1/realestate/leads/{ld['id']}", {"cities": ["Kolkata"], "bedrooms": 3, "budget": 9000000, "budget_type": "flexible", "stretch_pct": 10})
    assert [x["unit"]["code"] for x in r["matches"]["exact"]] == ["A1", "A2"] and "5 lakh rupees over the budget" in r["matches"]["exact"][1]["miss"][0]
    r = await o.put(f"/v1/realestate/leads/{ld['id']}", {"cities": ["Kolkata"], "bedrooms": 4, "budget": 9000000})
    assert not r["matches"]["exact"] and "3 BHK, not 4" in str(r["matches"]["near"])
    r = await o.put(f"/v1/realestate/leads/{ld['id']}", {"cities": ["Delhi"], "bedrooms": 3})
    assert not r["matches"]["exact"] and not r["matches"]["near"]


async def test_price_and_status_history(workspace):
    o = await workspace(); u = (await stock(o))["A1"]
    await o.patch(f"/v1/r/units/{u['id']}", {"price": 8700000})
    assert [x["price"] for x in (await o.get(f"/v1/r/unit-prices?unit_id={u['id']}"))["items"]] == [8700000, 8500000]
    await o.patch(f"/v1/r/units/{u['id']}", {"price": -5}, 422)


async def test_the_last_place_goes_to_one_person(workspace):
    o = await workspace(); u = await stock(o)
    await o.patch("/v1/workspace", {"settings": {"visit_hours": {"capacity": 1}}})
    s = await o.get(f"/v1/realestate/units/{u['A1']['id']}/slots")
    leads = [await lead(o, i) for i in range(5)]
    when = datetime.fromisoformat(s[0]["starts_at"])

    async def go(ct, ld):
        try:
            async with tx(o.ws) as t:
                return await service.request_visit(t, "ai", ct["id"], ld["id"], u["A1"]["id"], when)
        except Problem as e:
            return e.status
    r = await asyncio.gather(*(go(*x) for x in leads))
    assert sum(isinstance(x, dict) for x in r) == 1 and r.count(409) == 4
    # Both units of a project share the visit times.
    assert s[0]["starts_at"] not in [x["starts_at"] for x in await o.get(f"/v1/realestate/units/{u['A2']['id']}/slots")]


async def test_rescheduling_keeps_the_old_time_until_confirmed(workspace):
    o = await workspace(); u = await stock(o); _, ld = await lead(o)
    await o.patch("/v1/workspace", {"settings": {"visit_hours": {"capacity": 1}}})
    async def free(): return [x["starts_at"] for x in await o.get(f"/v1/realestate/units/{u['B1']['id']}/slots")]  # a unit with no project
    s = await free()
    m = await o.post("/v1/realestate/visits", {"lead_id": ld["id"], "unit_id": u["B1"]["id"], "starts_at": s[0]})
    await o.post(f"/v1/meetings/{m['id']}/status", {"status": "confirmed"})
    async with tx(o.ws) as t:
        r = await service.reschedule(t, "ai", m["id"], datetime.fromisoformat(s[2]))
    assert r["status"] == "reschedule_requested" and r["confirmed_by_user_id"] is None and s[0] not in await free() and s[2] not in await free()
    async with tx(o.ws) as t:
        await service.reschedule(t, "ai", m["id"], datetime.fromisoformat(s[3]))
    assert s[2] in await free()
    await o.post(f"/v1/meetings/{m['id']}/status", {"status": "reschedule_requested", "starts_at": (datetime.now(UTC) + timedelta(days=3)).isoformat()}, 422)
    await o.post(f"/v1/meetings/{m['id']}/status", {"status": "confirmed"})
    f = await free(); assert s[0] in f and s[3] not in f
    await o.post(f"/v1/meetings/{m['id']}/status", {"status": "cancelled"})
    assert s[3] in await free()


async def test_a_whole_conversation_from_need_to_visit(workspace, slot, model):
    """Search, honest answer, reasons for rejection, and a visit that is requested but never called confirmed."""
    o = await workspace(); await slot(o); await stock(o); a = await agent(o); cid, say = await chat(o, a)
    steps = []

    def script(m, t):
        return steps.pop(0)(m)
    model.script = script
    steps += [lambda m: [("remember", {"key": "city", "value": ["Kolkata"], "quote": "in Kolkata"}), ("remember", {"key": "bedrooms", "value": 3, "quote": "3 bedroom"}), ("remember", {"key": "budget", "value": "90 lakh", "quote": "under 90 lakh"}), ("search_properties", {})],
              lambda m: f"{tool_results(m)[-1]['records'][0]['title']} is 85 lakh with 3 BHK, though it faces a busy road. Does that matter to you?"]
    said, r = await say("I want a 3 bedroom flat in Kolkata under 90 lakh")
    assert said.startswith("Lake View A1 is 85 lakh") and r["stats"]["blocked"] == 0
    assert [m["key"] for m in (await o.get(f"/v1/conversations/{cid}/detail"))["memory"]] == ["city", "bedrooms", "budget"]


async def test_details_then_visit(workspace, slot, model):
    o = await workspace(); await slot(o); await stock(o); a = await agent(o); cid, say = await chat(o, a)

    def script(m, t):
        u, res = last_user(m), tool_results(m)
        if u.startswith("Tell me"):
            return "Lake View A1 is 85 lakh, 3 BHK, with a lift. It faces a busy road." if res else [("property_details", {"property_id": "a1"})]
        if u.startswith("Can I"):
            if not res: return [("visit_times", {"property_id": "A1"})]
            if len(res) == 1: return [("request_visit", {"property_id": "A1", "starts_at": res[0]["times"][0]["starts_at"]})]
            return f"I've requested the visit for {res[1]['time']}. The team will confirm it."
        if u.startswith("Is it"):
            return "Yes, it is confirmed." if not res and "[System]" not in u else [("my_meetings", {})]
        return [("my_meetings", {})] if not res else "Your visit is requested; the team has not confirmed it yet."
    model.script = script
    said, _ = await say("Tell me about A1")
    assert said == "Lake View A1 is 85 lakh, 3 BHK, with a lift. It faces a busy road."
    said, r = await say("Can I see it?")
    assert said.startswith("I've requested the visit for") and r["stats"]["blocked"] == 0
    m = (await o.get("/v1/r/meetings"))["items"][0]
    assert m["status"] == "requested" and m["requested_by"] == "ai" and m["kind"] == "site_visit"
    model.script = lambda m, t: ("Your visit is requested; the team has not confirmed it yet." if tool_results(m) else [("my_meetings", {})]) if "[System]" in last_user(m) or tool_results(m) else "Yes, your visit is confirmed."
    said, r = await say("Is it confirmed now?")
    assert "not confirmed it yet" in said and r["stats"]["blocked"] == 1
    await o.post(f"/v1/meetings/{m['id']}/status", {"status": "confirmed"})
    said, r = await say("And now?")
    model.script = lambda m, t: "Your visit is confirmed." if tool_results(m) else [("my_meetings", {})]
    said, r = await say("Please check again")
    assert said == "Your visit is confirmed." and r["stats"]["blocked"] == 0


async def test_rejected_homes_are_not_offered_again(workspace, slot, model):
    o = await workspace(); await slot(o); await stock(o); a = await agent(o); _, say = await chat(o, a)
    seen = []

    def script(m, t):
        r = tool_results(m)
        if r:
            seen.append([x["id"] for x in r[-1].get("records", [])]); return "Okay."
        return [("not_interested", {"property_id": "A1", "reason": "busy road, light sleeper"}), ("search_properties", {"city": "Kolkata", "bedrooms": 3})]
    model.script = script
    await say("Not A1, I sleep badly")
    assert seen == [["A2"]]
