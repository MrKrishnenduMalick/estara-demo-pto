"""Follow-up after a call, by message only and never without end.

Each follow-up is one row with a fixed number of attempts. Every attempt needs an approved template, a connected provider,
the person's recorded consent for that channel, and an address that has not opted out. When nothing (more) can be
sent, or nobody replies, it stops and a salesperson gets a task. The first call stays the main thing: this only
picks up what the call left open."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import re
import uuid
from datetime import UTC, datetime, time, timedelta
from html import escape
from typing import Any
from urllib.parse import parse_qsl
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Request, Response

from ..platform import events, jobs, security
from ..platform.config import settings
from ..platform.crud import REG, VISIBLE_CONTACT, fetch, register
from ..platform.db import Tx, tx
from ..platform.errors import Problem
from ..platform.web import WS, Ctx, client_ip, limit
from . import router as crm_router
from . import rules, service
from .messaging import PROVIDER, fields, queue, render

log = logging.getLogger("estara.followup")
router = APIRouter(prefix="/v1", tags=["follow-up"])
public = APIRouter(prefix="/v1", tags=["public"])
ONCE = {"visit_confirmed", "visit_reminder"}  # information about an agreed visit: one message, no chasing
LABEL = {"missed_call": "a missed call", "after_call": "a call", "visit_confirmed": "a confirmed visit", "visit_reminder": "an upcoming visit", "no_show": "a missed visit"}
WHO = "(select full_name from contacts _n where _n.id=follow_ups.contact_id) contact_name"
register("follow-ups", "follow_ups", "crm.read", None, "", filters="contact_id lead_id status purpose", scope=VISIBLE_CONTACT, order="created_at desc",
         select=WHO + ", (select coalesce(jsonb_agg(jsonb_build_object('no',a.attempt_no,'channel',a.channel,'outcome',a.outcome,'detail',a.detail,'at',a.created_at) order by a.attempt_no),'[]') from follow_up_attempts a where a.follow_up_id=follow_ups.id) attempts")


# ---------------------------------------------------------------- templates
async def _template(t: Tx, c: Ctx, b: dict[str, Any], old: dict[str, Any] | None) -> None:
    x = {**(old or {}), **b}
    if bad := set(fields(x.get("body") or "")) - {"name", "company", "property", "time", "city"}:
        raise Problem(422, f"Unknown placeholders: {', '.join(sorted(bad))}")
    if x["channel"] == "whatsapp" and not x.get("provider_template"):
        raise Problem(422, "WhatsApp needs the name of the template Meta approved")
    if x["channel"] == "email" and not x.get("subject"):
        raise Problem(422, "An email needs a subject")
    if old:  # changed wording has to be approved again
        b["approved_at"] = b["approved_by_user_id"] = None


assert crm_router  # registers "templates"
REG["templates"].before_write = _template


@router.post("/templates/{id}/approve")
async def approve(id: uuid.UUID, c: WS) -> dict[str, Any]:
    c.need("settings.manage")
    async with c.tx() as t:
        await fetch(t, c, "templates", id)
        await t.update("message_templates", id, approved_by_user_id=c.user["id"], approved_at=datetime.now(UTC))
        await c.audit(t, "templates.approve", "templates", id)
        return await fetch(t, c, "templates", id)


# ---------------------------------------------------------------- when one starts and stops
async def begin(t: Tx, purpose: str, key: str, contact_id: Any, *, lead_id: Any = None, meeting_id: Any = None, at: datetime | None = None) -> None:
    w = await t.one("select country, timezone, settings from workspaces where id=vos_ws()")
    assert w
    f = rules.follow_up(w)
    if not f["enabled"] or not contact_id:
        return
    now = datetime.now(UTC)
    await t.insert("follow_ups", "(workspace_id,dedupe_key) do nothing", contact_id=contact_id, lead_id=lead_id, meeting_id=meeting_id, purpose=purpose, dedupe_key=f"{purpose}:{key}",
                   max_attempts=2 if purpose in ONCE else int(f["max_attempts"]), next_at=at or now + timedelta(minutes=0 if purpose == "visit_confirmed" else 10 if purpose == "missed_call" else 60))


async def stop(t: Tx, contact_id: Any, why: str, *, meeting_id: Any = None, only: set[str] | None = None) -> int:
    return await t.run("update follow_ups set status='stopped', outcome=%(w)s, finished_at=now() where status='active' and contact_id=%(c)s and (%(m)s::uuid is null or meeting_id=%(m)s) and (%(o)s::text[] is null or purpose=any(%(o)s::text[]))",
                       w=why, c=contact_id, m=meeting_id, o="{" + ",".join(sorted(only)) + "}" if only else None)


@events.on_event
async def _listen(t: Tx, name: str, d: dict[str, Any]) -> None:
    cid, chase = d.get("contact_id"), {"missed_call", "after_call", "no_show"}
    if name == "call.missed":
        await begin(t, "missed_call", str(d["call_id"]), cid, lead_id=d.get("lead_id"))
    elif name == "call.ended" and d.get("spoke") and cid:
        await stop(t, cid, "they called", only={"missed_call", "after_call", "no_show"})
        # Something already arranged on the call (a visit, a colleague, a call back) needs no chasing.
        if not await t.one("select 1 x from meetings where contact_id=%(c)s and status in ('requested','confirmed','reschedule_requested') union all select 1 from handovers where contact_id=%(c)s and conversation_id=%(v)s"
                           " union all select 1 from tasks where contact_id=%(c)s and kind in ('callback','handover') and status in ('open','in_progress') limit 1", c=cid, v=d["conversation_id"]):
            await begin(t, "after_call", str(d["conversation_id"]), cid, lead_id=d.get("lead_id"))
    elif name == "meeting.requested":
        await stop(t, cid, "a visit was requested", only=chase)
    elif name in ("meeting.confirmed", "meeting.reschedule_requested", "meeting.cancelled", "meeting.completed", "meeting.no_show"):
        await stop(t, cid, name.removeprefix("meeting.").replace("_", " "), meeting_id=d["meeting_id"])
        m = await t.get("meetings", d["meeting_id"])
        if not m or m["kind"] != "site_visit":
            return
        if name == "meeting.confirmed":
            w = await t.one("select country, timezone, settings from workspaces where id=vos_ws()")
            assert w
            key = f"{m['id']}:{m['starts_at'].timestamp():.0f}"
            await begin(t, "visit_confirmed", key, cid, lead_id=m["lead_id"], meeting_id=m["id"])
            due = m["starts_at"] - timedelta(hours=float(rules.follow_up(w)["reminder_hours"]))
            if due > datetime.now(UTC) + timedelta(hours=1):
                await begin(t, "visit_reminder", key, cid, lead_id=m["lead_id"], meeting_id=m["id"], at=due)
        elif name == "meeting.no_show":
            await begin(t, "no_show", str(m["id"]), cid, lead_id=m["lead_id"], meeting_id=m["id"])


# ---------------------------------------------------------------- the worker's part
def _open_hours(w: dict[str, Any], f: dict[str, Any]) -> datetime | None:
    """None when messages may go out now, otherwise when they next may."""
    now = datetime.now(ZoneInfo(w["timezone"]))
    a, b = time.fromisoformat(f["from"]), time.fromisoformat(f["to"])
    if a <= now.time() < b:
        return None
    d = now.date() if now.time() < a else now.date() + timedelta(days=1)
    return datetime.combine(d, a, now.tzinfo).astimezone(UTC)


async def ways(t: Tx, fu: dict[str, Any], w: dict[str, Any], f: dict[str, Any], used: set[str]) -> tuple[list[tuple[str, str, dict[str, Any]]], list[str]]:
    """The channels this person may be written to on now, best first, and why the others are out."""
    out: list[tuple[str, str, dict[str, Any]]] = []
    why: list[str] = []
    lang = await t.val("select coalesce((select language from conversations where contact_id=%(c)s order by created_at desc limit 1),(select language from contacts where id=%(c)s),'en')", c=fu["contact_id"])
    for ch in ("whatsapp", "email", "sms"):
        if ch in used:
            why.append(f"{ch}: did not go through")
            continue
        if ch == "sms" and (out or not f["sms_fallback"]):
            continue  # SMS is only the fallback, only in the US and Australia
        to = await t.val("select p.value from contact_point_links l join contact_points p on p.id=l.point_id and p.kind=%(k)s where l.contact_id=%(c)s order by l.created_at limit 1", k="email" if ch == "email" else "phone", c=fu["contact_id"])
        if not to:
            why.append(f"{ch}: no address")
        elif ch == "sms" and not rules.sms_ok(to):
            why.append("sms: number is not in the US or Australia")
        elif await service.suppressed(t, to, ch):
            why.append(f"{ch}: they opted out")
        elif not await service.consented(t, fu["contact_id"], ch):
            why.append(f"{ch}: no consent")
        elif not await t.one("select 1 x from integrations where provider=%(p)s and status<>'disabled'", p=PROVIDER[ch]):
            why.append(f"{ch}: not connected")
        elif not (tpl := await t.one("select * from message_templates where channel=%(h)s and purpose=%(p)s and approved_at is not null and language=any(%(l)s::text[]) order by language=%(g)s desc limit 1", h=ch, p=fu["purpose"], l="{en," + re.sub(r"[^a-z]", "", str(lang)) + "}", g=lang)):
            why.append(f"{ch}: no approved template")
        else:
            out.append((ch, to, tpl))
    return out, why


async def _values(t: Tx, fu: dict[str, Any], w: dict[str, Any]) -> dict[str, Any]:
    c = await t.get("contacts", fu["contact_id"]) or {}
    m = await t.get("meetings", fu["meeting_id"]) if fu["meeting_id"] else None
    when = m["starts_at"].astimezone(ZoneInfo(w["timezone"])) if m else None
    return {"name": c.get("full_name") or "there", "city": c.get("city") or "", "company": (w["settings"].get("company") or {}).get("name") or w["name"], "property": (m or {}).get("title", "").removeprefix("Site visit: ") or "your property search",
            "time": f"{when:%A} {when.day} {when:%B}, {when:%I:%M %p}" if when else ""}


async def _give_to_person(t: Tx, fu: dict[str, Any], status: str, outcome: str) -> None:
    """The end of the line for a machine: a salesperson decides what happens next."""
    lead = await t.get("leads", fu["lead_id"]) if fu["lead_id"] else None
    owner = (lead or {}).get("owner_id") or await t.val("select owner_id from contacts where id=%(c)s", c=fu["contact_id"])
    x = await t.insert("tasks", contact_id=fu["contact_id"], lead_id=fu["lead_id"], title=f"Follow up personally after {LABEL[fu['purpose']]}", kind="follow_up", due_at=datetime.now(UTC) + timedelta(hours=4), created_by="follow-up", assignee_id=owner, note=outcome[:500])
    assert x
    await t.update("follow_ups", fu["id"], status=status, outcome=outcome[:500], finished_at=datetime.now(UTC), task_id=x["id"])
    await service.notify(t, "task", x["title"], outcome, f"/tasks?id={x['id']}", owner)


async def step(t: Tx, fu: dict[str, Any], w: dict[str, Any]) -> None:
    """Moves one follow-up forward by at most one message."""
    f, now = rules.follow_up(w), datetime.now(UTC)
    if not f["enabled"]:
        await t.update("follow_ups", fu["id"], status="stopped", outcome="switched off", finished_at=now)
        return
    if fu["meeting_id"] and fu["purpose"] in ONCE and not await t.one("select 1 x from meetings where id=%(m)s and status='confirmed' and starts_at>now()", m=fu["meeting_id"]):
        await t.update("follow_ups", fu["id"], status="stopped", outcome="the visit is no longer ahead", finished_at=now)
        return
    tries = await t.all("select a.*, m.status message_status, m.error message_error from follow_up_attempts a left join messages m on m.id=a.message_id where a.follow_up_id=%(i)s order by attempt_no", i=fu["id"])
    last = tries[-1] if tries else None
    if last and last["outcome"] == "queued":
        if last["message_status"] == "queued":
            if last["created_at"] > now - timedelta(hours=1):
                await t.update("follow_ups", fu["id"], next_at=now + timedelta(minutes=2))
                return
            await t.run("update messages set status='failed', error='Not sent in time' where id=%(m)s and status='queued'", m=last["message_id"])
            last |= {"message_status": "failed", "message_error": "Not sent in time"}
        ok = last["message_status"] in ("sent", "delivered")
        await t.update("follow_up_attempts", last["id"], outcome="sent" if ok else "failed", detail=last["message_error"])
        last["outcome"] = "sent" if ok else "failed"
        if ok:
            if fu["purpose"] in ONCE:
                await t.update("follow_ups", fu["id"], status="done", outcome="sent", finished_at=now)
            else:
                await t.update("follow_ups", fu["id"], next_at=last["created_at"] + timedelta(hours=float(f["gap_hours"])))
            return
    if len(tries) >= fu["max_attempts"]:
        n = sum(x["outcome"] == "sent" for x in tries)
        await _give_to_person(t, fu, "done" if n else "failed", f"No reply after {n} message(s)" if n else f"No message went through in {len(tries)} attempt(s)")
        return
    if wait := _open_hours(w, f):
        await t.update("follow_ups", fu["id"], next_at=wait)
        return
    can, why = await ways(t, fu, w, f, {x["channel"] for x in tries if x["outcome"] == "failed"})
    if not can:
        await _give_to_person(t, fu, "failed", "No message can be sent. " + "; ".join(why))
        return
    ch, to, tpl = can[0]
    v = await _values(t, fu, w)
    no = len(tries) + 1
    m = await queue(t, ch, to, render(tpl["body"], v), subject=render(tpl["subject"] or "", v) or None, contact_id=fu["contact_id"], key=f"fu:{fu['id']}:{no}", template={"name": tpl["provider_template"], "language": tpl["language"], "values": [str(v.get(k) or "") for k in fields(tpl["body"])]} if ch == "whatsapp" else None)
    await t.insert("follow_up_attempts", follow_up_id=fu["id"], attempt_no=no, channel=ch, message_id=m["id"] if m else None, outcome="queued")
    await t.update("follow_ups", fu["id"], next_at=now + timedelta(minutes=1))


@jobs.job("followup.tick", every=60)
async def tick(ws: Any, _p: dict[str, Any]) -> None:
    async with tx(ws) as t:
        w = await t.one("select name, country, timezone, settings from workspaces where id=vos_ws()")
        due = [r["id"] for r in await t.all("select id from follow_ups where status='active' and next_at<=now() order by next_at limit 200")]
    assert w
    for i in due:
        try:
            async with tx(ws) as t:
                fu = await t.one("select * from follow_ups where id=%(i)s and status='active' and next_at<=now() for update skip locked", i=i)
                if fu:
                    await step(t, fu, w)
        except Exception:
            log.exception("follow-up")


@jobs.job("tasks.remind", every=300)
async def remind(ws: Any, _p: dict[str, Any]) -> None:
    async with tx(ws) as t:
        for r in await t.all("update tasks set reminded_at=now() where status in ('open','in_progress') and due_at < now() and reminded_at is null returning *"):
            await service.notify(t, "task", f"Overdue: {r['title']}", "", f"/tasks?id={r['id']}", r["assignee_id"])
        for m in await t.all("select m.* from meetings m where status='confirmed' and starts_at between now() and now()+interval '24 hours' and not exists (select 1 from notifications n where n.kind='meeting.reminder' and n.link like '%%?id='||m.id)"):
            page = "site-visits" if m["kind"] == "site_visit" else "meetings"
            await service.notify(t, "meeting.reminder", f"Coming up: {m['title']}", "", f"/{page}?id={m['id']}", m["host_id"])


# ---------------------------------------------------------------- replies and opting out
STOP = re.compile(r"^\W*(?:stop|stopall|unsubscribe|cancel|end|quit|opt ?out|remove me|mat bhejo|band karo|बंद करो|मत भेजो|बंद|रोको|বন্ধ করুন|বন্ধ|পাঠাবেন না)\W*$", re.I)


async def opt_out(t: Tx, value: str, channel: str, evidence: str) -> None:
    await t.insert("suppression_list", "do nothing", value=value, channel=channel, reason=evidence[:200])
    for c in await service.contacts_at(t, "email" if channel == "email" else "phone", value):
        await t.insert("consents", contact_id=c["id"], purpose=channel, granted=False, source=f"reply:{channel}", evidence=evidence[:300])
        await stop(t, c["id"], "they opted out")
        await service.activity(t, c["id"], "consent", f"Opted out of {channel}", "customer")


async def reply(ws: Any, channel: str, sender: str, text: str, ref: str) -> None:
    async with tx(ws) as t:
        await t.run("select pg_advisory_xact_lock(hashtextextended(%(k)s,0))", k=f"reply:{ws}:{ref}")
        if await t.one("select 1 x from activities where kind='message.received' and detail->>'ref'=%(r)s limit 1", r=ref):
            return  # providers deliver the same reply more than once
        people = await service.contacts_at(t, "phone", sender)
        for c in people:
            await service.activity(t, c["id"], "message.received", f"{channel.title()} reply: {text[:200]}", "customer", ref=ref)
        if STOP.match(text):
            await opt_out(t, sender, channel, f"Replied: {text[:80]}")
            return
        for c in people:
            if await stop(t, c["id"], "they replied"):
                await t.insert("tasks", contact_id=c["id"], title=f"Answer their {channel} reply", kind="follow_up", due_at=datetime.now(UTC) + timedelta(hours=2), created_by="follow-up", assignee_id=c["owner_id"], note=text[:500])
                await service.notify(t, "task", f"{c['full_name'] or 'A customer'} replied", text[:200], f"/contacts/{c['id']}", c["owner_id"])


async def _hook(token: str, name: str) -> tuple[Any, dict[str, Any], dict[str, Any]]:
    async with tx() as t:
        r = await t.one("select * from app_integration(%(t)s)", t=token)
    if not r or r["provider"] != name:
        raise Problem(404, "Not found")
    await limit(f"hook:{r['id']}", 1200, 60)
    async with tx(r["workspace_id"]) as t:
        i = await t.get("integrations", r["id"])
        assert i
        return r["workspace_id"], i, await security.unseal(t, i["secrets_enc"]) or {}


@public.get("/webhooks/whatsapp/{token}")
async def whatsapp_verify(token: str, request: Request) -> Response:
    """Meta checks the address once. The verify token to enter there is the last part of this address."""
    await _hook(token, "whatsapp_cloud")
    q = request.query_params
    if q.get("hub.mode") != "subscribe" or not hmac.compare_digest(q.get("hub.verify_token", ""), token):
        raise Problem(403, "Not verified")
    return Response(q.get("hub.challenge", "")[:200], media_type="text/plain")


@public.post("/webhooks/whatsapp/{token}")
async def whatsapp_in(token: str, request: Request) -> dict[str, Any]:
    ws, i, sec = await _hook(token, "whatsapp_cloud")
    body = await request.body()
    want = "sha256=" + hmac.new(sec.get("app_secret", "").encode(), body, hashlib.sha256).hexdigest()
    if not sec.get("app_secret") or not hmac.compare_digest(want, request.headers.get("x-hub-signature-256", "")):
        raise Problem(403, "Signature check failed")
    try:
        values = [c["value"] for e in json.loads(body).get("entry", []) for c in e.get("changes", [])]
    except (ValueError, KeyError, TypeError, AttributeError):
        raise Problem(400, "Not understood") from None
    for v in values:
        if str((v.get("metadata") or {}).get("phone_number_id")) != str(i["config"].get("phone_number_id")):
            continue
        for m in v.get("messages") or []:
            text = (m.get("text") or {}).get("body") or (m.get("button") or {}).get("text") or f"({m.get('type')})"
            await reply(ws, "whatsapp", service.phone("+" + str(m["from"]).lstrip("+")) or "", str(text), str(m["id"]))
        async with tx(ws) as t:
            for x in v.get("statuses") or []:
                if x.get("status") == "failed":
                    await t.run("update messages set status='failed', error=%(e)s where provider_id=%(p)s and status in ('sent','queued')", p=x["id"], e="WhatsApp could not deliver it: " + str(((x.get("errors") or [{}])[0]).get("title", ""))[:200])
                elif x.get("status") in ("delivered", "read"):
                    await t.run("update messages set status='delivered' where provider_id=%(p)s and status='sent'", p=x["id"])
    return {"ok": True}


@public.post("/webhooks/sms/{token}")
async def sms_in(token: str, request: Request) -> Response:
    ws, _i, sec = await _hook(token, "twilio_sms")
    form = dict(parse_qsl((await request.body()).decode("utf-8", "replace"), keep_blank_values=True))
    url = settings().public_api_url + request.url.path
    want = base64.b64encode(hmac.new(sec["auth_token"].encode(), (url + "".join(f"{k}{v}" for k, v in sorted(form.items()))).encode(), hashlib.sha1).digest()).decode()
    if not hmac.compare_digest(want, request.headers.get("x-twilio-signature", "")):
        raise Problem(403, "Signature check failed")
    await reply(ws, "sms", service.phone(form.get("From")) or "", form.get("Body", ""), form.get("MessageSid", ""))
    return Response("<Response/>", media_type="text/xml")


async def _unsubscribe(token: str, request: Request) -> tuple[Any, dict[str, Any]]:
    from .messaging import read_token
    await limit(f"unsub:{client_ip(request)}", 60, 600)
    ws, mid = read_token(token)
    async with tx(ws) as t:
        m = await t.get("messages", mid)
    if not m:
        raise Problem(404, "This link no longer works")
    return ws, m


PAGE = '<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>{0}</title><body style="font:18px system-ui;max-width:30rem;margin:15vh auto;padding:0 1rem"><h1 style="font-size:1.5rem">{0}</h1>{1}</body>'


@public.get("/unsubscribe/{token}")
async def unsubscribe_page(token: str, request: Request) -> Response:
    """Mail scanners open links, so opening it only asks."""
    _, m = await _unsubscribe(token, request)
    return Response(PAGE.format("Stop these emails?", f'<p>{escape(m["to_address"])} will get no more follow-up emails.</p><form method="post"><button style="font:inherit;padding:.6rem 1.2rem">Stop emails</button></form>'), media_type="text/html")


@public.post("/unsubscribe/{token}")
async def unsubscribe(token: str, request: Request) -> Response:
    ws, m = await _unsubscribe(token, request)
    async with tx(ws) as t:
        await opt_out(t, m["to_address"], "email", "Used the unsubscribe link")
    return Response(PAGE.format("Done", "<p>You will get no more follow-up emails.</p>"), media_type="text/html")
