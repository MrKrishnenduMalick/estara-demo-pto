"""Follow-up: only with consent and an approved template, a fixed number of times, then a person takes over."""
import base64
import hashlib
import hmac
import json
from urllib.parse import parse_qs, urlencode

import httpx
import pytest

from estara.crm import followup, messaging, rules
from estara.platform import events
from estara.platform.db import tx


class Carrier:
    """WhatsApp and SMS providers, over real HTTP messages."""

    def __init__(self):
        self.seen, self.refuse = [], set()

    def __call__(self, r):
        kind = "sms" if "twilio" in r.url.host else "whatsapp"
        self.seen.append((kind, r))
        if kind in self.refuse:
            return httpx.Response(400, json={"error": {"message": "not allowed"}})
        return httpx.Response(200, json={"sid": f"SM{len(self.seen)}", "messages": [{"id": f"wamid.{len(self.seen)}"}]})


@pytest.fixture
def carrier(monkeypatch):
    c = Carrier(); monkeypatch.setattr(messaging, "TRANSPORT", httpx.MockTransport(c)); mails = []

    async def mail(e, **kw):
        if "email" in c.refuse: raise messaging.aiosmtplib.SMTPResponseException(550, "no such mailbox")
        mails.append(e)
    monkeypatch.setattr(messaging.aiosmtplib, "send", mail); monkeypatch.setattr(followup, "_open_hours", lambda w, f: None)
    c.mails = mails
    return c


async def ready(workspace, country="IN", channels=("whatsapp", "email", "sms"), consent=True, phone="+919830055501"):
    o = await workspace(country)
    for p, s, k in (("whatsapp_cloud", {"access_token": "wa-token-123", "app_secret": "wa-secret-123"}, {"phone_number_id": "555"}), ("smtp", {"username": "u", "password": "p"}, {"host": "smtp.x.example.com", "from": "a@x.example.com"}), ("twilio_sms", {"auth_token": "sms-token-123"}, {"account_sid": "AC1", "from": "+15550001111"})):
        await o.post("/v1/integrations", {"provider": p, "secrets": s, "config": k})
    for ch in channels:
        for pu in ("after_call", "missed_call", "visit_confirmed", "visit_reminder", "no_show"):
            t = await o.post("/v1/r/templates", {"name": f"{ch}-{pu}", "channel": ch, "purpose": pu, "subject": "Hi", "body": "Hello {{name}}, about {{property}} {{time}}" if "visit" in pu else "Hello {{name}}", "provider_template": f"{pu}_v1"})
            await o.post(f"/v1/templates/{t['id']}/approve")
    ct = await o.post("/v1/contacts", {"full_name": "Asha", "phone": phone, "email": "asha@x.example.com", "source": "manual"})
    for ch in ("whatsapp", "email", "sms") if consent else ():
        await o.post(f"/v1/contacts/{ct['id']}/consents", {"purpose": ch, "granted": True, "evidence": "said yes"})
    return o, ct


async def start(o, ct, purpose="after_call"):
    async with tx(o.ws) as t:
        await followup.begin(t, purpose, "k", ct["id"])
        await t.run("update follow_ups set next_at=now()")


async def tick(o, work, days=0):
    async with tx(o.ws) as t:
        await t.run("update follow_ups set next_at=now()-interval '1 second' where status='active'")
    await followup.tick(o.ws, {}); await work()
    async with tx(o.ws) as t:
        await t.run("update follow_ups set next_at=now()-interval '1 second' where status='active'")
    await followup.tick(o.ws, {})  # reads whether the message went out


async def row(o):
    return (await o.get("/v1/r/follow-ups"))["items"][0]


async def test_it_ends_after_its_attempts_with_a_task_for_a_person(workspace, work, carrier):
    o, ct = await ready(workspace); await start(o, ct)
    for _ in range(12):  # far more often than allowed
        await tick(o, work)
    f = await row(o)
    assert len(carrier.seen) == 3 and not carrier.mails and f["status"] == "done" and f["outcome"] == "No reply after 3 message(s)" and [a["outcome"] for a in f["attempts"]] == ["sent"] * 3
    t = (await o.get("/v1/r/tasks"))["items"]
    assert [x["title"] for x in t] == ["Follow up personally after a call"] and str(f["task_id"]) == t[0]["id"]
    b = json.loads(carrier.seen[0][1].content); assert b["template"]["name"] == "after_call_v1" and b["template"]["components"][0]["parameters"] == [{"type": "text", "text": "Asha"}]


async def test_a_failed_channel_gives_way_to_the_next_and_sms_comes_last(workspace, work, carrier):
    o, ct = await ready(workspace, "US", phone="+12125550123"); carrier.refuse = {"whatsapp", "email"}; await start(o, ct)
    for _ in range(5): await tick(o, work)
    f = await row(o)
    assert [(a["channel"], a["outcome"]) for a in f["attempts"]] == [("whatsapp", "failed"), ("email", "failed"), ("sms", "sent")]
    sms = parse_qs(carrier.seen[-1][1].content.decode()); assert sms["To"] == ["+12125550123"] and "STOP" in sms["Body"][0]


@pytest.mark.parametrize("country,phone,sent", [("IN", "+919830055502", False), ("GB", "+447700900123", False), ("AE", "+971501234567", False), ("US", "+919830055503", False), ("AU", "+61412345678", True), ("US", "+12125550124", True)])
async def test_sms_only_in_the_us_and_australia(workspace, work, carrier, country, phone, sent):
    o, ct = await ready(workspace, country, channels=("sms",), phone=phone); await start(o, ct); await tick(o, work)
    assert bool(carrier.seen) is sent
    async with tx(o.ws) as t:  # and not by going round the follow-up either
        await messaging.queue(t, "sms", phone, "direct", contact_id=ct["id"])
    await work(); assert len(carrier.seen) == (2 if sent else 0)


async def test_nothing_goes_out_without_consent_or_an_approved_template(workspace, work, carrier):
    o, ct = await ready(workspace, consent=False); await start(o, ct); await tick(o, work)
    f = await row(o); assert not carrier.seen and not carrier.mails and f["status"] == "failed" and "whatsapp: no consent" in f["outcome"] and f["task_id"]
    o, ct = await ready(workspace)
    for x in (await o.get("/v1/r/templates"))["items"]: await o.patch(f"/v1/r/templates/{x['id']}", {"body": "Changed"})  # approval lapses
    await start(o, ct); await tick(o, work)
    assert not carrier.seen and "no approved template" in (await row(o))["outcome"]


async def hook(o, name):
    i = next(x for x in (await o.get("/v1/integrations"))["items"] if x["provider"] == name)
    return i["urls"]["webhook_url"].removeprefix("http://api.test")


def wa(text, mid="wamid.in1", sender="919830055501"):
    b = json.dumps({"entry": [{"changes": [{"value": {"metadata": {"phone_number_id": "555"}, "messages": [{"from": sender, "id": mid, "type": "text", "text": {"body": text}}]}}]}]}).encode()
    return b, {"x-hub-signature-256": "sha256=" + hmac.new(b"wa-secret-123", b, hashlib.sha256).hexdigest()}


async def test_stop_by_whatsapp_ends_everything_for_good(workspace, work, carrier, http):
    o, ct = await ready(workspace, channels=("whatsapp",)); await start(o, ct); await tick(o, work); url = await hook(o, "whatsapp_cloud")
    b, h = wa("STOP")
    assert (await http.post(url, content=b)).status_code == 403 and (await http.post(url, content=b + b" ", headers=h)).status_code == 403
    for _ in range(2): assert (await http.post(url, content=b, headers=h)).status_code == 200
    f = await row(o); assert f["status"] == "stopped" and f["outcome"] == "they opted out"
    p = await o.get(f"/v1/contacts/{ct['id']}/profile")
    assert next(c for c in p["consents"] if c["purpose"] == "whatsapp")["granted"] is False and sum(a["kind"] == "message.received" for a in p["timeline"]) == 1
    async with tx(o.ws) as t:
        await followup.begin(t, "no_show", "later", ct["id"])
    await tick(o, work); assert len(carrier.seen) == 1
    tok = url.rsplit("/", 1)[1]
    assert (await http.get(url, params={"hub.mode": "subscribe", "hub.verify_token": tok, "hub.challenge": "42"})).text == "42" and (await http.get(url, params={"hub.mode": "subscribe", "hub.verify_token": "x", "hub.challenge": "42"})).status_code == 403


async def test_a_reply_stops_the_messages_and_reaches_a_person(workspace, work, carrier, http):
    o, ct = await ready(workspace); await start(o, ct); await tick(o, work)
    b, h = wa("Yes, Sunday works for me"); await http.post(await hook(o, "whatsapp_cloud"), content=b, headers=h)
    for _ in range(3): await tick(o, work)
    assert len(carrier.seen) == 1 and (await row(o))["outcome"] == "they replied" and (await o.get("/v1/r/tasks"))["items"][0]["title"] == "Answer their whatsapp reply"


async def test_sms_stop_and_the_unsubscribe_link(workspace, work, carrier, http):
    o, ct = await ready(workspace, "US", channels=("email",), phone="+12125550125")
    url = await hook(o, "twilio_sms"); d = {"From": "+12125550125", "Body": "Stop", "MessageSid": "SM9"}
    sig = base64.b64encode(hmac.new(b"sms-token-123", ("http://api.test" + url + "".join(k + v for k, v in sorted(d.items()))).encode(), hashlib.sha1).digest()).decode()
    head = {"content-type": "application/x-www-form-urlencoded"}
    assert (await http.post(url, content=urlencode(d), headers=head)).status_code == 403
    assert (await http.post(url, content=urlencode(d), headers={**head, "x-twilio-signature": sig})).status_code == 200
    async with tx(o.ws) as t: assert await messaging.service.suppressed(t, "+12125550125", "sms")
    await start(o, ct); await tick(o, work)
    link = carrier.mails[0]["List-Unsubscribe"].strip("<>"); assert link in carrier.mails[0].get_content()
    p = link.removeprefix("http://api.test")
    assert "Stop these emails" in (await http.get(p)).text
    async with tx(o.ws) as t: assert not await messaging.service.suppressed(t, "asha@x.example.com", "email")  # looking is not leaving
    assert (await http.post(p)).status_code == 200 and (await http.post(p[:-1] + ("0" if p[-1] != "0" else "1"))).status_code == 404
    async with tx(o.ws) as t: assert await messaging.service.suppressed(t, "asha@x.example.com", "email")


async def test_visits_are_confirmed_and_reminded_once_and_stop_when_cancelled(workspace, work, carrier):
    from .test_realestate import stock
    o, ct = await ready(workspace); u = await stock(o); ld = (await o.get("/v1/r/leads"))["items"][0]
    s = await o.get(f"/v1/realestate/units/{u['A1']['id']}/slots")
    m = await o.post("/v1/realestate/visits", {"lead_id": ld["id"], "unit_id": u["A1"]["id"], "starts_at": s[-1]["starts_at"]})
    assert (await o.get("/v1/r/follow-ups"))["total"] == 0  # a request is not announced as a visit
    await o.post(f"/v1/meetings/{m['id']}/status", {"status": "confirmed"})
    assert {f["purpose"] for f in (await o.get("/v1/r/follow-ups"))["items"]} == {"visit_confirmed", "visit_reminder"}
    async with tx(o.ws) as t: await t.run("update follow_ups set next_at=now() where purpose='visit_confirmed'")
    await followup.tick(o.ws, {}); await work()
    assert len(carrier.seen) == 1 and "Lake View A1" in str(json.loads(carrier.seen[0][1].content))
    await o.post(f"/v1/meetings/{m['id']}/status", {"status": "cancelled"})
    for _ in range(3): await tick(o, work)
    assert len(carrier.seen) == 1 and {f["status"] for f in (await o.get("/v1/r/follow-ups"))["items"]} == {"stopped"}


async def test_the_first_call_comes_first(workspace, work, carrier):
    """A call that ended with something arranged is not followed by messages; one that did not is."""
    o, ct = await ready(workspace)
    async with tx(o.ws) as t:
        a = await t.insert("agents", name="R", first_message="Hi"); v = await t.insert("conversations", agent_id=a["id"], channel="phone", contact_id=ct["id"])
        await t.insert("tasks", contact_id=ct["id"], title="Call back", kind="callback")
        await events.emit(t, "call.ended", conversation_id=v["id"], contact_id=ct["id"], lead_id=None, spoke=True)
        assert await t.val("select count(*) from follow_ups") == 0
        await t.run("update tasks set status='done'"); await events.emit(t, "call.ended", conversation_id=v["id"], contact_id=ct["id"], lead_id=None, spoke=True)
        assert await t.val("select purpose from follow_ups") == "after_call"


async def test_hours_and_limits_are_checked(workspace):
    o = await workspace()
    for bad in ({"max_attempts": 9}, {"gap_hours": 0}, {"from": "03:00"}, {"nope": 1}): await o.patch("/v1/workspace", {"settings": {"follow_up": bad}}, 422)
    await o.patch("/v1/workspace", {"settings": {"follow_up": {"max_attempts": 2, "enabled": False}}})
    w = {"timezone": "Asia/Kolkata", "country": "IN", "settings": {}}
    from datetime import datetime, timedelta
    from zoneinfo import ZoneInfo
    h = datetime.now(ZoneInfo("Asia/Kolkata")); shut = {"from": f"{(h + timedelta(hours=1)):%H:%M}", "to": "23:59"}
    if h.hour < 22: assert followup._open_hours(w, shut) and followup._open_hours(w, {"from": "00:00", "to": "23:59"}) is None
    assert rules.follow_up({"country": "IN", "settings": {}})["sms_fallback"] is False
