import asyncio
import io
from datetime import UTC, datetime, timedelta

import openpyxl
import psycopg
import pytest

from estara.crm import messaging, service
from estara.platform.db import tx


def ahead(h=48):
    return (datetime.now(UTC) + timedelta(hours=h)).isoformat()


async def test_simultaneous_arrivals_make_one_contact(workspace):
    o = await workspace()

    async def one():
        async with tx(o.ws) as t:
            ct, _ = await service.find_or_create(t, phone_="+919831000001")
            return (await service.capture_lead(t, ct, "inbound_call"))[0]["id"]
    ids = await asyncio.gather(*(one() for _ in range(8)))
    assert len(set(ids)) == 1 and (await o.get("/v1/r/contacts"))["total"] == 1


async def test_a_shared_phone_keeps_two_people_apart(workspace):
    o = await workspace()
    a = await o.post("/v1/contacts", {"full_name": "Ravi Sen", "phone": "9831000002"})
    b = await o.post("/v1/contacts", {"full_name": "Mita Sen", "phone": "+91 98310 00002"})
    again = await o.post("/v1/contacts", {"full_name": "ravi", "phone": "09831000002"})
    assert a["id"] != b["id"] and again["id"] == a["id"] and not again["created"]
    d = await o.get("/v1/duplicates")
    assert len(d) == 1 and len(d[0]["contacts"]) == 2


async def test_merge_keeps_everything_and_withdrawn_consent(workspace):
    o = await workspace()
    a = await o.post("/v1/contacts", {"full_name": "A", "phone": "9831000003", "source": "manual"})
    b = await o.post("/v1/contacts", {"full_name": "B", "email": "b@x.example.com", "source": "manual"})
    await o.post(f"/v1/contacts/{a['id']}/consents", {"purpose": "call", "granted": True, "evidence": "said yes"})
    await o.post(f"/v1/contacts/{b['id']}/consents", {"purpose": "call", "granted": False, "evidence": "said no"})
    await o.post("/v1/r/notes", {"contact_id": b["id"], "body": "note"})
    await o.post("/v1/contacts/merge", {"keep": a["id"], "drop": b["id"]})
    p = await o.get(f"/v1/contacts/{a['id']}/profile")
    assert {x["kind"] for x in p["contact"]["points"]} == {"phone", "email"} and len(p["leads"]) == 2 and len(p["notes"]) == 1
    assert p["consents"][0]["granted"] is False
    await o.get(f"/v1/r/contacts/{b['id']}", 404)


async def test_deals_history_and_lost_reason(workspace):
    o = await workspace()
    ct = await o.post("/v1/contacts", {"full_name": "D", "phone": "9831000004", "source": "manual"})
    lead = (await o.get("/v1/r/leads"))["items"][0]
    d = await o.post("/v1/deals", {"contact_id": ct["id"], "lead_id": lead["id"], "title": "Flat", "value": 5000000})
    st = {s["name"]: s["id"] for s in (await o.get("/v1/r/stages"))["items"]}
    await o.post(f"/v1/deals/{d['id']}/move", {"stage_id": st["Lost"]}, 422)
    await o.post(f"/v1/deals/{d['id']}/move", {"stage_id": st["Won"]})
    row = (await o.get("/v1/r/deals"))["items"][0]
    assert row["closed_at"] and row["stage_kind"] == "won"
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        async with tx(o.ws) as t:
            await t.run("update stage_history set actor='x'")
    assert (await o.get("/v1/reports/overview"))["now"]["leads"] == 1


async def test_only_people_confirm_meetings(workspace):
    o = await workspace()
    ct = await o.post("/v1/contacts", {"full_name": "M", "phone": "9831000005", "source": "manual"})
    m = await o.post("/v1/meetings", {"contact_id": ct["id"], "title": "Demo", "starts_at": ahead()})
    async with tx(o.ws) as t:
        with pytest.raises(service.Problem):
            await service.move_meeting(t, m["id"], "confirmed", "ai")
    with pytest.raises(psycopg.errors.InsufficientPrivilege):  # nor can any other code path, through the database
        async with tx(o.ws) as t:
            await t.run("update meetings set status='confirmed'")
    r = await o.post(f"/v1/meetings/{m['id']}/status", {"status": "confirmed"})
    assert r["confirmed_by_user_id"]
    await o.post(f"/v1/meetings/{m['id']}/status", {"status": "completed"}, 409)
    new = ahead(72)
    async with tx(o.ws) as t:
        r = await service.move_meeting(t, m["id"], "reschedule_requested", "ai", starts_at=datetime.fromisoformat(new))
    assert r["status"] == "reschedule_requested" and r["confirmed_by_user_id"] is None and r["starts_at"] < r["proposed_starts_at"]
    r = await o.post(f"/v1/meetings/{m['id']}/status", {"status": "confirmed"})
    assert datetime.fromisoformat(r["starts_at"]) == datetime.fromisoformat(new)
    assert [h["to_status"] for h in await o.get(f"/v1/meetings/{m['id']}/history")] == ["requested", "confirmed", "reschedule_requested", "confirmed"]
    async with tx(o.ws) as t:
        await t.run("update meetings set starts_at=now()-interval '2 hours', ends_at=now()-interval '1 hour'")
    r = await o.post(f"/v1/meetings/{m['id']}/status", {"status": "completed", "rating": 5, "feedback": {"liked": "yes"}})
    assert r["rating"] == 5


async def test_import_preview_mapping_and_row_errors(workspace, work):
    o = await workspace()
    csv = "Name,Mobile,E-mail,City\nAnil,9831000006,,Kolkata\nSunita,,sunita@x.example.com,Howrah\nBad,12,,X\nAnil,+919831000006,anil@x.example.com,\n"
    p = await o("POST", "/v1/imports/contacts", files={"file": ("a.csv", csv.encode())})
    assert p["mapping"] == {"Name": "full_name", "Mobile": "phone", "E-mail": "email", "City": "city"} and p["total"] == 4
    await o.post(f"/v1/imports/{p['id']}/commit", {"mapping": p["mapping"]})
    await o.post(f"/v1/imports/{p['id']}/commit", {"mapping": p["mapping"]}, 409)
    await work()
    r = (await o.get("/v1/r/imports"))["items"][0]
    assert (r["status"], r["created_n"], r["matched_n"], r["failed_n"]) == ("done", 2, 1, 1)
    bad = (await o.get(f"/v1/r/import-rows?import_id={p['id']}&status=failed"))["items"]
    assert bad[0]["row_number"] == 4 and "not valid" in bad[0]["error"]
    wb = openpyxl.Workbook(); wb.active.append(["code", "title", "city", "type", "price", "bhk", "nearby"]); wb.active.append(["U1", "Lake flat", "Kolkata", "Flat", "85 lakh", "3 BHK", "metro 1.2 km; school 0.5"])
    buf = io.BytesIO(); wb.save(buf)
    p = await o("POST", "/v1/imports/units", files={"file": ("u.xlsx", buf.getvalue())})
    await o.post(f"/v1/imports/{p['id']}/commit", {"mapping": p["mapping"]}); await work()
    u = (await o.get("/v1/r/units"))["items"][0]
    assert u["price"] == 8500000 and u["bedrooms"] == 3 and u["nearby"] == {"metro": 1.2, "school": 0.5} and u["property_type"] == "apartment"
    await o("POST", "/v1/imports/contacts", 422, files={"file": ("a.csv", b"\x00\x01binary")})


async def test_export_cannot_carry_formulas(workspace):
    o = await workspace()
    await o.post("/v1/contacts", {"full_name": '=HYPERLINK("http://evil")', "phone": "9831000007"})
    r = await o.get("/v1/r/contacts/export.csv")
    assert "'=HYPERLINK" in r.text


async def test_assignment_and_scoring_are_explained(workspace, join):
    o = await workspace()
    a, b = await join(o, "agent"), await join(o, "agent")
    team = await o.post("/v1/teams", {"name": "Sales", "members": [a.mid, b.mid]})
    await o.post("/v1/r/assignment-rules", {"name": "all", "field": "any", "team_id": team["id"]})
    for i in range(4):
        await o.post("/v1/contacts", {"full_name": f"L{i}", "phone": f"983200000{i}", "source": "manual"})
    owners = [x["owner_id"] for x in (await o.get("/v1/r/leads"))["items"]]
    assert owners.count(a.mid) == 2 and owners.count(b.mid) == 2
    lead = (await o.get("/v1/r/leads"))["items"][0]
    s = (await o.get(f"/v1/leads/{lead['id']}/detail"))["scores"][0]
    assert sum(f["points"] for f in s["factors"]) == s["score"] and all(f["reason"] for f in s["factors"])
    await o.put("/v1/score-model", {"weights": {"reachable": 10}, "hot": 40, "warm": 20})


async def test_messages_need_provider_consent_and_respect_refusals(workspace, work, monkeypatch):
    o = await workspace()
    ct = await o.post("/v1/contacts", {"full_name": "E", "email": "e@x.example.com"})

    async def send(body="Hello"):
        await o.post("/v1/messages", {"contact_id": ct["id"], "channel": "email", "subject": "Hi", "body": body}); await work()
        return (await o.get("/v1/r/messages?channel=email"))["items"][0]
    assert (await send())["error"] == "No consent for this channel"
    await o.post(f"/v1/contacts/{ct['id']}/consents", {"purpose": "email", "granted": True, "evidence": "ticked the box"})
    assert "No email provider" in (await send())["error"]
    await o.post("/v1/integrations", {"provider": "smtp", "secrets": {"username": "u", "password": "p"}, "config": {"host": "smtp.x.example.com", "from": "a@x.example.com"}})
    sent = []

    async def fake(e, **kw):
        sent.append((str(e["To"]), e.get_content().strip(), kw["hostname"]))
    monkeypatch.setattr(messaging.aiosmtplib, "send", fake)
    m = await send("Hello {{name}}")
    assert m["status"] == "sent" and sent[0][0] == "e@x.example.com" and sent[0][1].startswith("Hello E\n") and "/v1/unsubscribe/" in sent[0][1] and sent[0][2] == "smtp.x.example.com"

    async def silent(e, **kw):
        raise TimeoutError
    monkeypatch.setattr(messaging.aiosmtplib, "send", silent)
    m = await send(); assert m["status"] == "failed" and "may have been delivered" in m["error"]
    await o.post("/v1/r/suppression", {"value": "E@x.example.com", "reason": "asked"})
    assert "asked not to be contacted" in (await send())["error"]


async def test_erasure_removes_the_person_everywhere(workspace, work):
    o = await workspace()
    ct = await o.post("/v1/contacts", {"full_name": "Erase Me", "phone": "9831000010", "source": "manual"})
    other = await o.post("/v1/contacts", {"full_name": "Stay Here", "phone": "9831000010"})
    await o("POST", f"/v1/contacts/{ct['id']}/files", files={"file": ("id.pdf", b"%PDF-1.4 x")})
    d = await o.get(f"/v1/contacts/{ct['id']}/data"); assert d["files"]
    await o.post(f"/v1/contacts/{ct['id']}/erase"); await work()
    await o.get(f"/v1/r/contacts/{ct['id']}", 404)
    assert (await o.get(f"/v1/r/contacts/{other['id']}"))["points"][0]["value"] == "+919831000010"
    async with tx(o.ws) as t:
        assert await t.val("select count(*) from files where purpose='contact'") == 0 and await t.val("select count(*) from consents where contact_id=%(c)s", c=ct["id"]) == 0


async def test_uploads_are_checked_by_content(workspace):
    o = await workspace()
    ct = await o.post("/v1/contacts", {"full_name": "F", "phone": "9831000011"})
    await o("POST", f"/v1/contacts/{ct['id']}/files", 422, files={"file": ("x.pdf", b"MZ not a pdf")})
    await o("POST", f"/v1/contacts/{ct['id']}/files", 422, files={"file": ("x.html", b"<script>")})
