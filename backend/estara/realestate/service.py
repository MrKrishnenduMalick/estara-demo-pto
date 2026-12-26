"""Property rules: one matching path and one visit path, for staff and for the agent."""
from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from ..crm import service as crm
from ..platform import jobs
from ..platform.db import Tx, tx
from ..platform.errors import Problem

HOLDING = "('requested','confirmed','reschedule_requested')"
HOURS = {"days": [0, 1, 2, 3, 4, 5, 6], "from": "11:00", "to": "18:00", "every_minutes": 60, "capacity": 2}


def money(v: Any, cur: str = "INR") -> str:
    v = float(v)
    if cur != "INR":
        return f"{cur} {v:,.0f}"
    for size, name in ((1e7, "crore"), (1e5, "lakh")):
        if v >= size:
            return f"{v / size:.2f}".rstrip("0").rstrip(".") + f" {name} rupees"
    return f"{v:,.0f} rupees"


def beds(n: Any, cur: str = "INR") -> str:
    """Homes in India are described by BHK; elsewhere by bedrooms."""
    return f"{n} BHK" if cur == "INR" else f"{n} bedroom{'' if n == 1 else 's'}"


def norm(s: Any) -> str:
    return " ".join(str(s or "").lower().replace("-", " ").split())


TYPE_WORDS = {"apartment": "apartment", "flat": "apartment", "condo": "apartment", "villa": "villa", "house": "house", "independent house": "house", "bungalow": "villa", "plot": "plot", "land": "plot", "penthouse": "penthouse", "studio": "studio", "office": "office", "shop": "shop"}
CITY = {"calcutta": "kolkata", "bangalore": "bengaluru", "bombay": "mumbai", "gurgaon": "gurugram", "madras": "chennai", "poona": "pune"}


def city(s: Any) -> str:
    n = norm(s)
    return CITY.get(n, n)


def ptype(s: Any) -> str:
    n = norm(s)
    return TYPE_WORDS.get(n) or TYPE_WORDS.get(n.rstrip("s"), n)


UNITS = "select u.*, p.name project, p.rera_number, p.address, p.latitude, p.longitude, p.amenities project_amenities, p.description project_description, d.name developer from re_units u left join re_projects p on p.id=u.project_id left join re_developers d on d.id=p.developer_id"


async def match(t: Tx, req: dict[str, Any], *, limit: int = 5, exclude: list[str] | None = None) -> dict[str, Any]:
    """Fits first. When nothing fits, the closest units with exactly what each one misses."""
    ex = {str(x) for x in exclude or []}
    rows = [u for u in await t.all(UNITS + " where u.availability='available' and u.listing=%(l)s", l=req.get("listing") or "sale") if str(u["id"]) not in ex]
    budget = float(req["budget"]) if req.get("budget") else None
    ceiling = budget * (1 + (req.get("stretch_pct") if req.get("stretch_pct") is not None else 10) / 100) if budget and req.get("budget_type") == "flexible" else budget
    must = {str(x) for x in req.get("must") or []}
    out = []
    for u in rows:
        fit: list[str] = []
        miss: list[str] = []
        pts = 0.0
        hard = False
        if req.get("cities"):
            if city(u["city"]) in {city(c) for c in req["cities"]}:
                pts += 2
            else:
                continue  # another city is never an alternative
        if req.get("localities"):
            if any(norm(x) in norm(f"{u['locality']} {u['address']}") for x in req["localities"]):
                fit.append(f"in {u['locality']}")
                pts += 3
            else:
                miss.append(f"it is in {u['locality'] or u['city']}, not {' or '.join(req['localities'])}")
                hard |= "localities" in must
        if budget:
            p = float(u["price"])
            if u["currency"] != (req.get("budget_currency") or u["currency"]):
                miss.append("priced in another currency")
                hard = True
            elif p <= budget:
                fit.append("within budget")
                pts += 3 + min(p / budget, 1)
            elif ceiling and p <= ceiling:
                miss.append(f"{money(p - budget, u['currency'])} over the budget, inside the stretch they allowed")
                pts += 1.5
            else:
                miss.append(f"{money(p - budget, u['currency'])} over the budget")
                hard = True
        if req.get("bedrooms") is not None:
            if u["bedrooms"] == req["bedrooms"]:
                fit.append(beds(u["bedrooms"], u["currency"]))
                pts += 3
            elif u["bedrooms"] is None:
                miss.append("number of bedrooms not recorded")
                hard = True
            else:
                miss.append(f"{beds(u['bedrooms'], u['currency'])}, not {req['bedrooms']}")
                hard = True
        if req.get("property_types"):
            if ptype(u["property_type"]) in {ptype(x) for x in req["property_types"]}:
                pts += 2
            else:
                miss.append(f"it is a {u['property_type']}")
                hard = True
        when = u["possession_date"]
        if req.get("ready_to_move"):
            if u["construction"] == "ready":
                fit.append("ready to move in")
                pts += 2
            else:
                miss.append("not ready yet" + (f", possession {when:%B %Y}" if when else ""))
                hard = True
        elif req.get("possession_by") and u["construction"] != "ready":
            want = req["possession_by"] if isinstance(req["possession_by"], date) else date.fromisoformat(str(req["possession_by"]))
            if when and when <= want:
                fit.append(f"possession {when:%B %Y}")
                pts += 2
            else:
                miss.append(f"possession {when:%B %Y}" if when else "possession date not recorded")
                hard = True
        have = {norm(a) for a in [*(u["amenities"] or []), *(u["project_amenities"] or [])]}
        if u["has_lift"]:
            have.add("lift")
        if u["parking"]:
            have.add("parking")
        for w in req.get("amenities") or []:
            if any(norm(w) in h or h in norm(w) for h in have):
                fit.append(norm(w))
                pts += 1
            else:
                miss.append(f"{norm(w)} is not listed")
                hard |= "amenities" in must
        for w, km in (req.get("near") or {}).items():
            d = next((v for k, v in (u["nearby"] or {}).items() if norm(w) in norm(k)), None)
            if d is not None and float(d) <= float(km):
                fit.append(f"{w} {d} km away")
                pts += 1.5
            else:
                miss.append(f"{w} is {d} km away" if d is not None else f"distance to {w} is not recorded")
        out.append({"unit": u, "fit": fit, "miss": miss, "score": round(pts - .75 * len(miss), 2), "exact": not hard})
    good = sorted((x for x in out if x["exact"]), key=lambda x: (-x["score"], float(x["unit"]["price"])))
    near = sorted((x for x in out if not x["exact"]), key=lambda x: (len(x["miss"]), -x["score"]))
    return {"exact": good[:limit], "near": [] if good else near[:3], "total": len(good)}


async def requirement(t: Tx, lead_id: Any) -> dict[str, Any]:
    return await t.one("select * from re_requirements where lead_id=%(l)s", l=lead_id) or await t.insert("re_requirements", lead_id=lead_id) or {}


async def rejected(t: Tx, lead_id: Any) -> list[str]:
    return [str(r["unit_id"]) for r in await t.all("select unit_id from re_lead_units where lead_id=%(l)s and relation='rejected'", l=lead_id)]


async def unit_changed(t: Tx, row: dict[str, Any], old: dict[str, Any] | None, actor: str) -> None:
    """Every price and availability a unit ever had, with who changed it."""
    if not old or (old["price"], old["currency"]) != (row["price"], row["currency"]):
        await t.insert("re_unit_prices", unit_id=row["id"], price=row["price"], currency=row["currency"], actor=actor)
    if not old or old["availability"] != row["availability"]:
        await t.insert("re_unit_status", unit_id=row["id"], availability=row["availability"], actor=actor)


async def relate(t: Tx, lead_id: Any, unit_id: Any, relation: str, reason: str | None = None, *, fit: list[str] | None = None, miss: list[str] | None = None, conversation_id: Any = None) -> None:
    keep = " where re_lead_units.relation <> 'rejected'" if relation == "recommended" else ""
    await t.insert("re_lead_units", f"(workspace_id,lead_id,unit_id) do update set relation=case when re_lead_units.relation='shortlisted' and excluded.relation='recommended' then 'shortlisted' else excluded.relation end, reason=coalesce(excluded.reason, re_lead_units.reason), fit=case when excluded.fit='[]' then re_lead_units.fit else excluded.fit end, miss=case when excluded.fit='[]' then re_lead_units.miss else excluded.miss end, conversation_id=coalesce(excluded.conversation_id, re_lead_units.conversation_id){keep}",
                   lead_id=lead_id, unit_id=unit_id, relation=relation, reason=reason, fit=fit or [], miss=miss or [], conversation_id=conversation_id)


# ---------------------------------------------------------------- visits
SLOTS = f"""select s.*, s.capacity - (select count(*) from re_site_visits v join meetings m on m.id=v.meeting_id and m.status in {HOLDING}
  where v.slot_id=s.id or v.proposed_slot_id=s.id) free from re_visit_slots s"""


async def place(t: Tx, unit_id: Any) -> tuple[dict[str, Any], Any]:
    """Visits belong to the project, or to the unit itself when it has none."""
    u = await t.one(UNITS + " where u.id=%(i)s", i=unit_id)
    if not u:
        raise Problem(404, "Property not found")
    return u, u["project_id"] or u["id"]


async def open_slots(t: Tx, unit_id: Any, *, after: datetime | None = None, days: int = 14) -> list[dict[str, Any]]:
    _, p = await place(t, unit_id)
    if not await t.one("select 1 x from re_visit_slots where place_id=%(p)s and starts_at>now() limit 1", p=p):
        await make_slots(t, p)
    a = max(after or datetime.now(UTC), datetime.now(UTC) + timedelta(hours=2))
    return [s for s in await t.all(SLOTS + " where place_id=%(p)s and not closed and starts_at>=%(a)s and starts_at<%(b)s order by starts_at", p=p, a=a, b=datetime.now(UTC) + timedelta(days=days)) if s["free"] > 0]


async def make_slots(t: Tx, place_id: Any, days: int = 14) -> None:
    w = await t.one("select timezone, settings from workspaces where id=vos_ws()")
    assert w
    h = {**HOURS, **(w["settings"].get("visit_hours") or {})}
    tz = ZoneInfo(w["timezone"])
    a, b = time.fromisoformat(h["from"]), time.fromisoformat(h["to"])
    today = datetime.now(tz).date()
    for i in range(days + 1):
        d = today + timedelta(days=i)
        if d.weekday() not in h["days"]:
            continue
        x = datetime.combine(d, a, tz)
        while x < datetime.combine(d, b, tz):
            await t.insert("re_visit_slots", "do nothing", place_id=place_id, starts_at=x, capacity=h["capacity"])
            x += timedelta(minutes=max(15, int(h["every_minutes"])))


@jobs.job("realestate.slots", every=43200)
async def slots_job(ws: Any, _p: dict[str, Any]) -> None:
    async with tx(ws) as t:
        for r in await t.all("select distinct coalesce(project_id,id) p from re_units where availability in ('available','held')"):
            await make_slots(t, r["p"])
        await t.run("delete from re_visit_slots s where starts_at < now()-interval '90 days' and not exists (select 1 from re_site_visits v where v.slot_id=s.id or v.proposed_slot_id=s.id)")


async def _take(t: Tx, unit_id: Any, starts_at: datetime) -> tuple[dict[str, Any], dict[str, Any]]:
    u, p = await place(t, unit_id)
    s = await t.one("select * from re_visit_slots where place_id=%(p)s and starts_at=%(s)s for update", p=p, s=starts_at)
    if not s or s["closed"] or starts_at <= datetime.now(UTC):
        raise Problem(409, "There is no visit at that time")
    if (await t.val(f"select free from ({SLOTS} where s.id=%(i)s) x", i=s["id"])) <= 0:
        raise Problem(409, "That time has just filled up")
    return u, s


async def request_visit(t: Tx, actor: str, contact_id: Any, lead_id: Any, unit_id: Any, starts_at: datetime) -> dict[str, Any]:
    # Lock and validate the slot first, but check idempotency before capacity.
    # A retry for the same buyer must return its existing request even when that
    # request consumed the final available place.
    u, p = await place(t, unit_id)
    s = await t.one("select * from re_visit_slots where place_id=%(p)s and starts_at=%(s)s for update", p=p, s=starts_at)
    if not s or s["closed"] or starts_at <= datetime.now(UTC):
        raise Problem(409, "There is no visit at that time")
    if u["availability"] not in ("available", "held"):
        raise Problem(409, "This property is no longer available")
    dup = await t.one(f"select m.* from re_site_visits v join meetings m on m.id=v.meeting_id and m.status in {HOLDING} where m.contact_id=%(c)s and v.slot_id=%(s)s", c=contact_id, s=s["id"])
    if dup:
        return dup
    if (await t.val(f"select free from ({SLOTS} where s.id=%(i)s) x", i=s["id"])) <= 0:
        raise Problem(409, "That time has just filled up")
    m = await crm.request_meeting(t, actor, contact_id=contact_id, lead_id=lead_id, title=f"Site visit: {u['title']}", starts_at=s["starts_at"], minutes=60, kind="site_visit", host_id=await t.val("select owner_id from leads where id=%(l)s", l=lead_id) if lead_id else None, location=u["address"] or ", ".join(x for x in (u["project"], u["locality"], u["city"]) if x))
    await t.insert("re_site_visits", meeting_id=m["id"], unit_id=unit_id, slot_id=s["id"])
    if lead_id:
        await relate(t, lead_id, unit_id, "shortlisted")
    return m


async def reschedule(t: Tx, actor: str, meeting_id: Any, starts_at: datetime, reason: str | None = None) -> dict[str, Any]:
    v = await t.one("select * from re_site_visits where meeting_id=%(m)s for update", m=meeting_id)
    if not v:
        raise Problem(404, "This is not a site visit")
    cur = await t.get("re_visit_slots", v["slot_id"])
    if cur and cur["starts_at"] == starts_at:
        raise Problem(409, "The visit is already at that time")
    await t.update("re_site_visits", v["id"], proposed_slot_id=None)  # a second change frees the first proposal
    _, s = await _take(t, v["unit_id"], starts_at)
    await t.update("re_site_visits", v["id"], proposed_slot_id=s["id"])
    return await crm.move_meeting(t, meeting_id, "reschedule_requested", actor, starts_at=starts_at, reason=reason)


async def _hook(t: Tx, m: dict[str, Any], to: str) -> None:
    if m["kind"] != "site_visit":
        return
    v = await t.one("select v.*, s.starts_at proposed_at from re_site_visits v left join re_visit_slots s on s.id=v.proposed_slot_id where v.meeting_id=%(m)s", m=m["id"])
    if not v:
        return
    if to == "reschedule_requested" and v["proposed_at"] != m["proposed_starts_at"]:
        raise Problem(422, "Choose one of the open visit times")
    if to == "confirmed" and v["proposed_slot_id"]:
        await t.update("re_site_visits", v["id"], slot_id=v["proposed_slot_id"], proposed_slot_id=None)
    if to == "cancelled":
        await t.update("re_site_visits", v["id"], proposed_slot_id=None)


crm.MEETING_HOOKS.append(_hook)


@crm.factor("property_fit", 20)
async def _fit(t: Tx, lead: dict[str, Any]) -> tuple[float, str]:
    r = await t.one("select * from re_requirements where lead_id=%(l)s", l=lead["id"])
    if not r or not (r["budget"] or r["bedrooms"] or r["cities"]):
        return 0, "No property requirement yet"
    n = (await match(t, {**r, "amenities": []}, limit=3))["total"]
    return min(n, 3) / 3, f"{n} propert{'y fits' if n == 1 else 'ies fit'}"
