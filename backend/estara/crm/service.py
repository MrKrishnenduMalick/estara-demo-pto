"""CRM rules shared by the dashboard, imports and the voice agent: one path for all."""
from __future__ import annotations

import re
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import phonenumbers

from ..platform import events
from ..platform.db import Tx
from ..platform.errors import Problem
from ..platform.region import REGION


def phone(raw: str | None, region: str | None = None) -> str | None:
    """E.164, or None when it cannot be a phone number. Numbers without a country code are read as the workspace's own."""
    if not raw:
        return None
    try:
        n = phonenumbers.parse(raw, region or REGION.get())
    except phonenumbers.NumberParseException:
        return None
    return phonenumbers.format_number(n, phonenumbers.PhoneNumberFormat.E164) if phonenumbers.is_possible_number(n) else None


def email(raw: str | None) -> str | None:
    v = (raw or "").strip().lower()
    return v if re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", v) else None


async def activity(t: Tx, contact_id: Any, kind: str, summary: str, actor: str = "system", lead_id: Any = None, deal_id: Any = None, **detail: Any) -> None:
    await t.insert("activities", contact_id=contact_id, lead_id=lead_id, deal_id=deal_id, kind=kind, summary=summary[:500], actor=actor, detail=detail)
    if contact_id:
        await t.run("update contacts set last_activity_at=now() where id=%(i)s", i=contact_id)


async def link_point(t: Tx, contact_id: Any, kind: str, value: str, verified: bool = False) -> None:
    await t.insert("contact_points", "(workspace_id,kind,value) do nothing", kind=kind, value=value)
    pid = await t.val("select id from contact_points where kind=%(k)s and value=%(v)s", k=kind, v=value)
    await t.insert("contact_point_links", "(workspace_id,contact_id,point_id) do update set verified_at=coalesce(contact_point_links.verified_at,excluded.verified_at)",
                   contact_id=contact_id, point_id=pid, verified_at=datetime.now(UTC) if verified else None)


async def contacts_at(t: Tx, kind: str, value: str) -> list[dict[str, Any]]:
    """Everyone reachable at a number or address. Families and offices share them, so this is a list."""
    return await t.all("select c.* from contact_points p join contact_point_links l on l.point_id=p.id join contacts c on c.id=l.contact_id"
                       " where p.kind=%(k)s and p.value=%(v)s and c.deleted_at is null and c.merged_into_id is null order by c.last_activity_at desc nulls last", k=kind, v=value)


def _same(a: str, b: str) -> bool:
    x, y = a.lower().split(), b.lower().split()
    return bool(x and y) and (x == y or (x[0] == y[0] and (len(x) == 1 or len(y) == 1)))


async def find_or_create(t: Tx, *, name: str = "", phone_: str | None = None, email_: str | None = None, actor: str = "system", **fields: Any) -> tuple[dict[str, Any], bool]:
    """Returns (contact, created). Locks the number/address so two simultaneous arrivals make one contact."""
    if not (phone_ or email_ or name.strip()):
        raise Problem(422, "Give a name, a phone number or an email")
    for v in sorted(filter(None, (phone_, email_))):
        await t.run("select pg_advisory_xact_lock(hashtextextended(%(k)s, 0))", k=f"{t.ws}:{v}")
    found = (await contacts_at(t, "phone", phone_) if phone_ else []) or (await contacts_at(t, "email", email_) if email_ else [])
    named = [c for c in found if c["full_name"] and _same(c["full_name"], name)] if name.strip() else []
    # An unnamed record at this number is the same caller; a differently named person is not.
    match = (named or [c for c in found if not c["full_name"]] or [None])[0] if name.strip() else (found[0] if len(found) == 1 else None)
    created = match is None
    if match is None:
        match = await t.insert("contacts", full_name=name.strip()[:200], last_activity_at=datetime.now(UTC), **fields)
    else:
        fill = {k: v for k, v in {"full_name": name.strip()[:200], **fields}.items() if v and not match.get(k)}
        if fill:
            match = await t.update("contacts", match["id"], **fill)
    assert match
    for kind, v in (("phone", phone_), ("email", email_)):
        if v:
            await link_point(t, match["id"], kind, v)
    if created:
        await activity(t, match["id"], "contact.created", "Contact created", actor)
    return match, created


SOURCES = {"inbound_call": "Inbound call", "manual": "Added by staff"}  # the only two in V1; the database refuses others


async def source_id(t: Tx, key: str) -> Any:
    if key not in SOURCES:
        raise Problem(422, "A lead comes from an inbound call or is added by staff")
    await t.insert("lead_sources", "(workspace_id,key) do nothing", key=key, label=SOURCES[key])
    return await t.val("select id from lead_sources where key=%(k)s", k=key)


async def capture_lead(t: Tx, contact: dict[str, Any], source: str, *, title: str | None = None, actor: str = "system") -> tuple[dict[str, Any], bool]:
    """The contact's open lead, or a new one. Repeat enquiries never pile up duplicate leads."""
    sid = await source_id(t, source)
    await t.run("select 1 from contacts where id=%(i)s for update", i=contact["id"])
    lead = await t.one("select * from leads where contact_id=%(c)s and status in ('open','qualified') order by created_at desc limit 1", c=contact["id"])
    said = SOURCES[source].lower()
    if lead:
        await activity(t, contact["id"], "lead.repeat", f"Enquired again: {said}", actor, lead_id=lead["id"])
        return lead, False
    lead = await t.insert("leads", contact_id=contact["id"], source_id=sid, title=title or f"Enquiry from {contact['full_name'] or 'unknown caller'}", owner_id=contact.get("owner_id"))
    assert lead
    if not lead["owner_id"]:
        owner = await assign(t, contact, source)
        if owner:
            lead = await t.update("leads", lead["id"], owner_id=owner)
            await t.run("update contacts set owner_id=%(o)s where id=%(i)s and owner_id is null", o=owner, i=contact["id"])
    assert lead
    await activity(t, contact["id"], "lead.created", f"New lead: {said}", actor, lead_id=lead["id"])
    await notify(t, "lead", f"New lead: {contact['full_name'] or 'unknown caller'}", SOURCES[source], f"/leads/{lead['id']}", lead["owner_id"])
    await events.emit(t, "lead.created", lead_id=lead["id"], contact_id=contact["id"], source=source)
    lead = await rescore(t, lead["id"])
    return lead, True


async def assign(t: Tx, contact: dict[str, Any], source: str) -> Any:
    facts = {"city": contact.get("city"), "language": contact.get("language"), "source": source}
    for r in await t.all("select * from assignment_rules where active order by position, created_at"):
        if r["field"] != "any" and str(facts.get(r["field"]) or "").lower() != str(r["value"] or "").lower():
            continue
        if r["membership_id"]:
            ok = await t.val("select id from memberships where id=%(i)s and active", i=r["membership_id"])
        else:  # the team member with the fewest open leads
            ok = await t.val("select m.id from team_members tm join memberships m on m.id=tm.membership_id and m.active left join leads l on l.owner_id=m.id and l.status in ('open','qualified')"
                             " where tm.team_id=%(t)s group by m.id order by count(l.id), max(l.created_at) nulls first, m.id limit 1", t=r["team_id"])
        if ok:
            return ok
    return None


async def notify(t: Tx, kind: str, title: str, body: str = "", link: str = "", membership_id: Any = None) -> None:
    await t.insert("notifications", kind=kind, title=title[:200], body=body[:500], link=link, membership_id=membership_id)


# ---------------------------------------------------------------- scoring
Factor = Callable[[Tx, dict[str, Any]], Awaitable[tuple[float, str]]]
FACTORS: dict[str, Factor] = {}
DEFAULT_WEIGHTS: dict[str, int] = {}


def factor(key: str, weight: int) -> Callable[[Factor], Factor]:
    def wrap(fn: Factor) -> Factor:
        FACTORS[key], DEFAULT_WEIGHTS[key] = fn, weight
        return fn
    return wrap


@factor("reachable", 10)
async def _reachable(t: Tx, lead: dict[str, Any]) -> tuple[float, str]:
    n = await t.val("select count(distinct p.kind) from contact_point_links l join contact_points p on p.id=l.point_id where l.contact_id=%(c)s", c=lead["contact_id"])
    return min(n, 2) / 2, f"{n} way(s) to reach them"


@factor("meeting", 30)
async def _meeting(t: Tx, lead: dict[str, Any]) -> tuple[float, str]:
    s = {r["status"] for r in await t.all("select distinct status from meetings where contact_id=%(c)s", c=lead["contact_id"])}
    if "completed" in s:
        return 1, "Met the team"
    if s & {"confirmed", "requested", "reschedule_requested"}:
        return .8, "Asked for a meeting"
    return 0, "No meeting yet"


@factor("details", 25)
async def _details(t: Tx, lead: dict[str, Any]) -> tuple[float, str]:
    n = await t.val("select count(distinct key) from memory_items where contact_id=%(c)s and status='active' and origin='stated'", c=lead["contact_id"])
    return min(n, 5) / 5, f"{n} requirement(s) stated"


@factor("urgency", 20)
async def _urgency(t: Tx, lead: dict[str, Any]) -> tuple[float, str]:
    v = await t.val("select value from memory_items where contact_id=%(c)s and status='active' and key='timeline_months' order by created_at desc limit 1", c=lead["contact_id"])
    if not isinstance(v, int | float):
        return 0, "Timeline unknown"
    return (1 if v <= 1 else .7 if v <= 3 else .3 if v <= 6 else 0), f"Wants it within {v:g} month(s)"


@factor("engagement", 15)
async def _engagement(t: Tx, lead: dict[str, Any]) -> tuple[float, str]:
    n = await t.val("select count(*) from activities where contact_id=%(c)s and kind in ('lead.repeat','call.ended','message.received') and occurred_at > now()-interval '30 days'", c=lead["contact_id"])
    return min(n, 3) / 3, f"{n} recent interaction(s)"


async def rescore(t: Tx, lead_id: Any) -> dict[str, Any]:
    lead = await t.get("leads", lead_id)
    if not lead:
        raise Problem(404, "Lead not found")
    m = await t.one("select * from score_models where active") or {"version": 0, "weights": DEFAULT_WEIGHTS, "thresholds": {"hot": 60, "warm": 30}}
    parts = []
    for k, w in m["weights"].items():
        if k in FACTORS and w:
            f, why = await FACTORS[k](t, lead)
            parts.append({"key": k, "points": round(f * w), "of": w, "reason": why})
    total, top = sum(p["points"] for p in parts), sum(p["of"] for p in parts) or 1
    pct = total * 100 / top
    band = "hot" if pct >= m["thresholds"]["hot"] else "warm" if pct >= m["thresholds"]["warm"] else "cold"
    last = await t.one("select score, band, factors from scores where lead_id=%(l)s order by created_at desc limit 1", l=lead_id)
    if not last or last["factors"] != parts:
        await t.insert("scores", lead_id=lead_id, score=total, maximum=top, band=band, factors=parts, model_version=m["version"])
        lead = await t.update("leads", lead_id, score=round(pct), band=band)
        if band == "hot" and last and last["band"] != "hot":
            await events.emit(t, "lead.hot", lead_id=lead_id, contact_id=lead["contact_id"] if lead else None)
    assert lead
    return lead


# ---------------------------------------------------------------- deals
async def default_pipeline(t: Tx) -> Any:
    return await t.val("select id from pipelines order by is_default desc, created_at limit 1")


async def create_deal(t: Tx, actor: str, *, contact_id: Any, title: str, lead_id: Any = None, pipeline_id: Any = None, stage_id: Any = None, **f: Any) -> dict[str, Any]:
    pid = pipeline_id or await default_pipeline(t)
    st = await t.one("select * from stages where pipeline_id=%(p)s and (%(s)s::uuid is null or id=%(s)s) order by position limit 1", p=pid, s=stage_id)
    if not st:
        raise Problem(422, "Choose a stage in this pipeline")
    f.setdefault("currency", await t.val("select currency from workspaces where id=vos_ws()"))
    d = await t.insert("deals", contact_id=contact_id, lead_id=lead_id, pipeline_id=pid, stage_id=st["id"], title=title, closed_at=None if st["kind"] == "open" else datetime.now(UTC), **f)
    assert d
    await t.insert("stage_history", deal_id=d["id"], to_stage_id=st["id"], actor=actor)
    if lead_id:
        await t.run("update leads set status='converted' where id=%(l)s", l=lead_id)
    await activity(t, contact_id, "deal.created", f"Deal created: {title}", actor, deal_id=d["id"], lead_id=lead_id)
    return d


async def move_deal(t: Tx, deal_id: Any, stage_id: Any, actor: str, lost_reason: str | None = None) -> dict[str, Any]:
    d = await t.get("deals", deal_id, lock=True)
    st = await t.get("stages", stage_id)
    if not d or not st:
        raise Problem(404, "Deal or stage not found")
    if st["pipeline_id"] != d["pipeline_id"]:
        raise Problem(422, "That stage belongs to another pipeline")
    if st["id"] == d["stage_id"]:
        return d
    if st["kind"] == "lost" and not (lost_reason or "").strip():
        raise Problem(422, "Say why the deal was lost")
    row = await t.update("deals", deal_id, stage_id=stage_id, closed_at=None if st["kind"] == "open" else datetime.now(UTC), lost_reason=lost_reason if st["kind"] == "lost" else None)
    await t.insert("stage_history", deal_id=deal_id, from_stage_id=d["stage_id"], to_stage_id=stage_id, actor=actor)
    await activity(t, d["contact_id"], "stage.changed", f"Moved to {st['name']}", actor, deal_id=deal_id, lead_id=d["lead_id"])
    await events.emit(t, "stage.changed", deal_id=deal_id, contact_id=d["contact_id"], lead_id=d["lead_id"], stage=st["name"])
    assert row
    return row


# ---------------------------------------------------------------- meetings
MOVES: dict[str, set[str]] = {"requested": {"confirmed", "cancelled", "reschedule_requested"}, "confirmed": {"reschedule_requested", "completed", "no_show", "cancelled"},
                              "reschedule_requested": {"confirmed", "cancelled"}, "completed": set(), "no_show": {"reschedule_requested"}, "cancelled": set()}
MeetingHook = Callable[[Tx, dict[str, Any], str], Awaitable[None]]
MEETING_HOOKS: list[MeetingHook] = []  # packs keep their own records in step


async def request_meeting(t: Tx, actor: str, *, contact_id: Any, title: str, starts_at: datetime, minutes: int = 45, lead_id: Any = None, kind: str = "meeting", **f: Any) -> dict[str, Any]:
    if starts_at <= datetime.now(UTC):
        raise Problem(422, "That time has already passed")
    m = await t.insert("meetings", contact_id=contact_id, lead_id=lead_id, kind=kind, title=title, starts_at=starts_at, ends_at=starts_at + timedelta(minutes=minutes), requested_by=actor, **f)
    assert m
    await t.insert("meeting_status_history", meeting_id=m["id"], to_status="requested", actor=actor)
    await activity(t, contact_id, "meeting.requested", f"{title}: requested", actor, lead_id=lead_id, meeting_id=str(m["id"]))
    await notify(t, "meeting", f"Confirm: {title}", "A customer asked for this time.", f"/{'site-visits' if kind == 'site_visit' else 'meetings'}?id={m['id']}", f.get("host_id"))
    await events.emit(t, "meeting.requested", meeting_id=m["id"], contact_id=contact_id, lead_id=lead_id)
    if lead_id:
        await rescore(t, lead_id)
    return m


async def move_meeting(t: Tx, meeting_id: Any, to: str, actor: str, *, user_id: Any = None, starts_at: datetime | None = None, reason: str | None = None, feedback: dict[str, Any] | None = None, rating: int | None = None) -> dict[str, Any]:
    """`user_id` is the person signed in. Without one (the AI), a meeting can be requested, moved or cancelled, never confirmed."""
    m = await t.get("meetings", meeting_id, lock=True)
    if not m:
        raise Problem(404, "Meeting not found")
    if to not in MOVES[m["status"]] and not (to == m["status"] == "reschedule_requested"):
        raise Problem(409, f"A {m['status'].replace('_', ' ')} meeting cannot become {to.replace('_', ' ')}")
    now = datetime.now(UTC)
    f: dict[str, Any] = {"status": to}
    if to in ("confirmed", "completed", "no_show") and not user_id:
        raise Problem(403, "Only a person can confirm this")
    if to == "confirmed":
        start = m["proposed_starts_at"] or m["starts_at"]
        if start <= now:
            raise Problem(409, "That time has passed. Choose a new one.")
        f |= {"starts_at": start, "ends_at": start + (m["ends_at"] - m["starts_at"]), "proposed_starts_at": None, "confirmed_by_user_id": user_id, "confirmed_at": now}
    elif to == "reschedule_requested":
        if not starts_at or starts_at <= now:
            raise Problem(422, "Choose a future time")
        f |= {"proposed_starts_at": starts_at, "confirmed_by_user_id": None, "confirmed_at": None}
    elif to in ("completed", "no_show"):
        if m["starts_at"] > now:
            raise Problem(409, "This meeting has not happened yet")
        f |= {"feedback": feedback, "rating": rating}
    row = await t.update("meetings", meeting_id, **f)
    assert row
    await t.insert("meeting_status_history", meeting_id=meeting_id, from_status=m["status"], to_status=to, actor=actor, reason=reason)
    for hook in MEETING_HOOKS:
        await hook(t, row, to)
    await activity(t, m["contact_id"], f"meeting.{to}", f"{m['title']}: {to.replace('_', ' ')}", actor, lead_id=m["lead_id"], meeting_id=str(meeting_id))
    await events.emit(t, f"meeting.{to}", meeting_id=meeting_id, contact_id=m["contact_id"], lead_id=m["lead_id"])
    if m["lead_id"]:
        await rescore(t, m["lead_id"])
    return row


# ---------------------------------------------------------------- merge
async def merge(t: Tx, keep: Any, drop: Any, actor: str) -> dict[str, Any]:
    if str(keep) == str(drop):
        raise Problem(422, "Choose two different contacts")
    a, b = await t.get("contacts", min(str(keep), str(drop)), lock=True), await t.get("contacts", max(str(keep), str(drop)), lock=True)
    if not a or not b or a["merged_into_id"] or b["merged_into_id"] or a["deleted_at"] or b["deleted_at"]:
        raise Problem(404, "Contact not found")
    k, d = (a, b) if str(a["id"]) == str(keep) else (b, a)
    await t.run("insert into contact_point_links (workspace_id,contact_id,point_id,verified_at) select workspace_id,%(k)s,point_id,verified_at from contact_point_links where contact_id=%(d)s on conflict do nothing", k=keep, d=drop)
    await t.run("delete from contact_point_links where contact_id=%(d)s", d=drop)
    for table in ("leads", "deals", "activities", "tasks", "meetings", "notes", "attachments", "messages", "conversations", "memory_items", "concerns", "handovers", "calls", "follow_ups"):
        await t.run(f"update {table} set contact_id=%(k)s where contact_id=%(d)s", k=keep, d=drop)
    # Consent is append-only evidence: copy it, newest last, so a withdrawal still wins.
    await t.run("insert into consents (workspace_id,contact_id,purpose,granted,source,evidence,notice_version,created_at) select workspace_id,%(k)s,purpose,granted,source,evidence,notice_version,created_at from consents where contact_id=%(d)s", k=keep, d=drop)
    fill = {c: d[c] for c in ("full_name", "company", "language", "owner_id", "city", "notes") if d[c] and not k[c]}
    row = await t.update("contacts", keep, **fill) if fill else k
    await t.update("contacts", drop, merged_into_id=keep)
    await activity(t, keep, "contact.merged", f"Merged with {d['full_name'] or 'an unnamed contact'}", actor, merged=str(drop))
    assert row
    return row


async def duplicates(t: Tx) -> list[dict[str, Any]]:
    return await t.all("select p.kind, p.value, jsonb_agg(jsonb_build_object('id',c.id,'name',c.full_name) order by c.created_at) contacts from contact_points p join contact_point_links l on l.point_id=p.id"
                       " join contacts c on c.id=l.contact_id and c.deleted_at is null and c.merged_into_id is null group by p.id having count(*)>1 order by count(*) desc limit 100")


# ---------------------------------------------------------------- consent
async def consented(t: Tx, contact_id: Any, purpose: str) -> bool:
    """The most recent decision counts."""
    return bool(await t.val("select granted from consents where contact_id=%(c)s and purpose=%(p)s order by created_at desc limit 1", c=contact_id, p=purpose))


async def suppressed(t: Tx, value: str, channel: str) -> bool:
    return bool(await t.one("select 1 x from suppression_list where value=%(v)s and channel in ('all',%(c)s)", v=value, c=channel))
