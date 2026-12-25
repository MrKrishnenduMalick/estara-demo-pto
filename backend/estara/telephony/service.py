"""Incoming calls: recorded on arrival, admitted while there is speech capacity, updated by events in any order.
There is no code here, and no right in the database, to place a call."""
from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from ..agents import runtime
from ..crm import service as crm
from ..platform import events, jobs, security
from ..platform.config import settings
from ..platform.db import Tx, tx
from ..platform.errors import Problem
from .providers import PROVIDERS, Event, Provider

log = logging.getLogger("estara.telephony")
HOLDS, HOLD_SECONDS = 4, 8                 # how often, and how long each time, a caller waits for a free line
LIVE = "interval '90 seconds'"            # a call that is really running renews its place every 30 seconds
WAIT_TEXT = "Thank you for calling. All our lines are busy. Please hold, and we will be with you shortly."
BUSY_TEXT = "We are sorry to keep you waiting. All our lines are still busy, so a colleague will call you back. Goodbye."
SORRY_TEXT = "We are sorry, we have a problem on our side. A colleague will call you back shortly. Goodbye."
RANK = {"created": 0, "ringing": 1, "in_progress": 2, "transferring": 3, "ended": 9, "failed": 9, "no_answer": 9, "busy": 9}


async def adapter(t: Tx, integration_id: Any) -> tuple[Provider, dict[str, Any]]:
    i = await t.get("integrations", integration_id)
    if not i or i["provider"] not in PROVIDERS:
        raise Problem(404, "Telephony provider not found")
    return PROVIDERS[i["provider"]](await security.unseal(t, i["secrets_enc"]) or {}, i["config"]), i


def hook(i: dict[str, Any], what: str, **q: Any) -> str:
    from urllib.parse import urlencode
    return f"{settings().public_voice_url}/hooks/{i['webhook_token']}/{what}" + ("?" + urlencode(q) if q else "")


def ws_url(token: str, kind: str = "stream") -> str:
    return f"{settings().public_voice_url.replace('http', 'ws', 1)}/{kind}/{token}"


async def new_stream(t: Tx, call_id: Any) -> str:
    """A single-use address for this call's audio."""
    tok = security.token(24)
    await t.update("calls", call_id, stream_token_hash=security.sha(tok))
    return ws_url(tok)


async def arrive(ws: Any, i: dict[str, Any], e: Event) -> dict[str, Any]:
    """The call and its contact are saved before anything else happens, so a caller who hangs up is still there."""
    if e.outbound:
        raise Problem(409, "ESTARA answers calls; it does not place them")
    ours, theirs = crm.phone(e.to), crm.phone(e.from_)
    async with tx(ws) as t:
        await t.run("select pg_advisory_xact_lock(hashtextextended(%(k)s,0))", k=f"call:{ws}:{e.call_id}")
        c = await t.one("select * from calls where provider=%(p)s and external_call_id=%(e)s", p=i["provider"], e=e.call_id)
        if c:
            return c
        n = await t.one("select * from phone_numbers where number=%(n)s and integration_id=%(i)s", n=ours or e.to, i=i["id"])
        c = await t.insert("calls", provider=i["provider"], external_call_id=e.call_id, integration_id=i["id"], phone_number_id=n["id"] if n else None, agent_id=n["agent_id"] if n else None, direction="inbound", from_number=crm.phone(e.from_) or e.from_ or None, to_number=crm.phone(e.to) or e.to or None, status="ringing")
        assert c
        try:
            async with t.savepoint():
                if theirs:
                    people = await crm.contacts_at(t, "phone", theirs)
                    # One person known at this number: link them. Several: a fresh record until they say their name.
                    ct = people[0] if len(people) == 1 else (await crm.find_or_create(t, name="", phone_=theirs, actor="phone"))[0] if not people else await _unknown(t, theirs)
                    lead, _ = await crm.capture_lead(t, ct, "inbound_call", actor="phone")
                    c = await t.update("calls", c["id"], contact_id=ct["id"]) or c
                    c["lead_id"] = lead["id"]
                    await crm.activity(t, ct["id"], "call.started", "Incoming call", "phone", lead_id=lead["id"], call_id=str(c["id"]))
        except Exception:
            log.exception("contact for call")  # the call must still be answered
        return c


async def _unknown(t: Tx, phone: str) -> dict[str, Any]:
    ct = await t.insert("contacts", full_name="", last_activity_at=datetime.now(UTC), notes="Shared phone number: the caller has not given a name yet")
    assert ct
    await crm.link_point(t, ct["id"], "phone", phone)
    return ct


async def route(t: Tx, call: dict[str, Any]) -> tuple[str, Any]:
    """agent + id, transfer + number, or reject + reason."""
    if not call["phone_number_id"]:
        return "reject", "number not set up"
    n = await t.get("phone_numbers", call["phone_number_id"])
    if not n or not n["active"]:
        return "reject", "number switched off"
    tz = ZoneInfo(await t.val("select timezone from workspaces where id=vos_ws()"))
    now = datetime.now(tz)
    action, target = "agent", n["agent_id"]
    for r in await t.all("select * from routing_rules where phone_number_id=%(n)s order by position", n=n["id"]):
        a, b, x = r["from_time"], r["to_time"], now.time()
        if now.weekday() in r["days"] and (a <= x <= b if a <= b else x >= a or x <= b):
            action, target = r["action"], r["agent_id"] if r["action"] == "agent" else r["transfer_number"]
            break
    if action == "agent":
        ag = await t.get("agents", target) if target else None
        if not ag or not ag["active"]:
            return "reject", "no active agent"
    return action, target


async def capacity(t: Tx) -> int:
    """How many calls may speak at once: what the workspace entered from its Rumik (and Deepgram) plan. One until it does."""
    caps = {"rumik": 1}
    for i in await t.all("select provider, config from integrations where provider in ('rumik','deepgram') and status<>'disabled' order by created_at"):
        if n := i["config"].get("max_concurrent"):
            caps[i["provider"]] = int(n)
    return min(caps.values())


async def busy(t: Tx) -> int:
    return await t.val(f"select count(*) from calls where ended_at is null and admitted_at > now()-{LIVE}")


async def admit(t: Tx, call_id: Any) -> bool:
    """Gives this call one of the places, or not. One decision at a time, and whoever has waited longest goes first."""
    await t.run("select pg_advisory_xact_lock(hashtextextended('admit:'||vos_ws()::text,0))")
    n = await t.val(f"""select count(*) from calls c, (select started_at from calls where id=%(i)s) me where c.id<>%(i)s and c.ended_at is null
      and (c.admitted_at > now()-{LIVE} or (c.admitted_at is null and c.hold_count>0 and c.status<>'transferring' and c.updated_at > now()-make_interval(secs=>%(s)s) and c.started_at < me.started_at))""", i=call_id, s=HOLD_SECONDS + 15)
    if n >= await capacity(t):
        return False
    await t.update("calls", call_id, admitted_at=datetime.now(UTC))
    return True


async def connect(t: Tx, p: Provider, i: dict[str, Any], call: dict[str, Any]) -> str:
    """The agent if there is a place; otherwise wait a little, then a colleague, then a promise to call back."""
    if await admit(t, call["id"]):
        return p.stream(await new_stream(t, call["id"]))
    if call["hold_count"] < HOLDS:
        await t.update("calls", call["id"], hold_count=call["hold_count"] + 1)
        return p.hold(WAIT_TEXT, hook(i, "hold", call=call["id"]), HOLD_SECONDS)
    return await no_line(t, p, i, call)


async def no_line(t: Tx, p: Provider, i: dict[str, Any], call: dict[str, Any]) -> str:
    to = await t.val("select transfer_number from agents where id=%(a)s", a=call["agent_id"])
    if to and call["status"] != "transferring" and not call["conversation_id"]:
        await t.update("calls", call["id"], status="transferring", answered_at=call["answered_at"] or datetime.now(UTC))
        return p.bridge(to, call["to_number"] or "", hook(i, "bridged", call=call["id"]))
    await finish(t, call, "failed", None, "all lines busy")
    return p.goodbye(BUSY_TEXT)


async def answer(ws: Any, i: dict[str, Any], e: Event) -> str:
    """What to tell the provider when a call comes in."""
    if e.outbound:
        async with tx(ws) as t:
            return (await adapter(t, i["id"]))[0].reject()
    call = await arrive(ws, i, e)
    async with tx(ws) as t:
        p, _ = await adapter(t, i["id"])
        action, target = await route(t, call)
        if action == "reject":
            await finish(t, call, "failed", None, str(target))
            return p.reject()
        if action == "transfer":
            await t.update("calls", call["id"], status="transferring", answered_at=datetime.now(UTC))
            return p.bridge(target, call["to_number"] or "", hook(i, "bridged", call=call["id"]))
        return await connect(t, p, i, await t.update("calls", call["id"], agent_id=target) or call)


async def resume(t: Tx, p: Provider, i: dict[str, Any], call: dict[str, Any]) -> str:
    """The provider asks again for a caller who is waiting."""
    if call["ended_at"]:
        return p.reject()
    return await connect(t, p, i, call)


async def on_event(ws: Any, i: dict[str, Any], e: Event) -> None:
    async with tx(ws) as t:
        c = await t.one("select * from calls where provider=%(p)s and external_call_id=%(e)s for update", p=i["provider"], e=e.call_id)
        if not c:
            return
        if not await t.insert("call_events", "do nothing", call_id=c["id"], kind=e.status or "other", external_event_id=e.key or security.sha(str(e.raw))[:40], payload={k: v for k, v in e.raw.items() if k not in ("From", "To", "CallFrom", "CallTo", "from", "to")}):
            return
        # Events arrive late and out of order: a call only ever moves forward.
        if not e.status or RANK[e.status] < RANK[c["status"]] or (RANK[c["status"]] == 9 and c["duration_seconds"] is not None):
            return
        if RANK[e.status] == 9:
            await finish(t, c, e.status, e.seconds)
        elif e.status != c["status"]:
            await t.update("calls", c["id"], status=e.status, **({"answered_at": datetime.now(UTC)} if e.status == "in_progress" and not c["answered_at"] else {}))


async def finish(t: Tx, c: dict[str, Any], status: str, seconds: int | None, reason: str | None = None) -> None:
    now = datetime.now(UTC)
    if seconds is None and c["answered_at"]:
        seconds = int((now - c["answered_at"]).total_seconds())
    if status == "ended" and not c["answered_at"] and not seconds:
        status = "no_answer"
    first = c["ended_at"] is None
    await t.update("calls", c["id"], status=status, ended_at=c["ended_at"] or now, duration_seconds=seconds if seconds is not None else c["duration_seconds"], end_reason=reason or c["end_reason"], stream_token_hash=None, admitted_at=None)
    if first and c["contact_id"]:
        spoke = c["conversation_id"] and await t.val("select count(*) from turns where conversation_id=%(v)s and role='user'", v=c["conversation_id"])
        if not spoke and c["status"] != "transferring":
            await t.insert("tasks", contact_id=c["contact_id"], title="Call back: every line was busy" if reason == "all lines busy" else "Call back: missed or dropped call", kind="callback", due_at=now + timedelta(hours=1), created_by="phone", assignee_id=await t.val("select owner_id from contacts where id=%(i)s", i=c["contact_id"]))
            await crm.activity(t, c["contact_id"], "call.missed", "The caller hung up before speaking" if c["answered_at"] else "Missed call", "phone", call_id=str(c["id"]))
            lead = await t.val("select id from leads where contact_id=%(c)s and status in ('open','qualified') order by created_at desc limit 1", c=c["contact_id"])
            await events.emit(t, "call.missed", call_id=c["id"], contact_id=c["contact_id"], lead_id=lead)
    if c["conversation_id"]:
        await jobs.enqueue(t, "conversation.close", {"id": str(c["conversation_id"])}, key=f"close:{c['conversation_id']}")


@jobs.job("conversation.close")
async def _close(ws: Any, p: dict[str, Any]) -> None:
    await runtime.end(ws, p["id"])


@jobs.job("recordings.expire", every=21600)
async def expire(ws: Any, _p: dict[str, Any]) -> None:
    from ..platform import storage
    async with tx(ws) as t:
        for r in await t.all("select * from recordings where delete_after < now() and file_id is not null limit 200"):
            await storage.remove(t, r["file_id"])
            await t.update("recordings", r["id"], status="deleted", file_id=None)
        keep = await t.val("select (settings->'retention'->>'transcripts_days')::int from workspaces where id=vos_ws()")
        if keep:
            await t.run("delete from conversations where ended_at < now() - make_interval(days => %(d)s)", d=keep)
