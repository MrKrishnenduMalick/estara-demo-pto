import pytest

from .test_ai import agent, chat, upload
from .test_realestate import lead, stock


async def test_things_that_have_been_used_can_still_be_removed(workspace, slot, work, model):
    """Every delete button, on records other records point to. History stays; nothing falls over."""
    o = await workspace(); await slot(o); a = await agent(o); cid, say = await chat(o, a); await say("Hello there my friend")
    await o("DELETE", "/v1/llm/slots/1")
    log = (await o.get("/v1/r/llm-requests"))["items"]
    assert log and log[0]["slot_id"] is None and log[0]["model"]
    u = await stock(o); ct, ld = await lead(o)
    s = await o.get(f"/v1/realestate/units/{u['A1']['id']}/slots")
    await o.post("/v1/realestate/visits", {"lead_id": ld["id"], "unit_id": u["A1"]["id"], "starts_at": s[0]["starts_at"]})
    d = await upload(o, work, "a.txt", b"Parking costs 300 rupees for every car each month.")
    p = (await o.get("/v1/r/projects"))["items"][0]
    for path in (f"units/{u['A1']['id']}", f"projects/{p['id']}", f"documents/{d['id']}"):
        await o("DELETE", f"/v1/r/{path}")
    assert (await o.get("/v1/r/units"))["total"] == 4 and (await o.get("/v1/r/meetings"))["total"] == 1
    st = next(x for x in (await o.get("/v1/r/stages"))["items"] if x["name"] == "New enquiry")
    await o.post("/v1/deals", {"contact_id": ct["id"], "title": "D"})
    await o("DELETE", f"/v1/r/stages/{st['id']}", 409)  # still holds a deal


_ = pytest
