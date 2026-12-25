"""What the voice agent knows how to do with property."""
from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from ..agents import claims, prompt
from ..agents.tools import KEYS, MEMORY_HOOKS, Call, Key, find_meeting, tool
from ..platform.db import Tx
from ..platform.errors import Problem
from . import service as re_

KEYS.update({"listing": Key("Buy or rent", help="sale or rent"), "budget": Key("Budget", "number", "the most they want to pay, in the currency of the listing"), "budget_flexibility": Key("Budget flexibility", "number", "percent over budget they allow; 0 if strict"),
             "city": Key("City", "list"), "localities": Key("Areas", "list"), "property_type": Key("Type", "list", "apartment, villa, plot..."), "bedrooms": Key("Bedrooms", "number"), "ready_to_move": Key("Ready to move", "bool"),
             "possession_by": Key("Possession by", help="ISO date"), "amenities": Key("Must have", "list", "lift, parking, garden..."), "near": Key("Near", help="place and km, e.g. 'school 2'"), "financing": Key("Financing", help="loan or own funds")})


async def _sync(t: Tx, _contact: Any, lead_id: Any, key: str, v: Any) -> None:
    if not lead_id:
        return
    r = await re_.requirement(t, lead_id)
    f: dict[str, Any] = {}
    if key == "budget":
        f = {"budget": v, "budget_currency": await t.val("select currency from workspaces where id=vos_ws()") if v else None}
    elif key == "budget_flexibility":
        f = {"budget_type": "flexible" if v else "strict", "stretch_pct": min(int(v), 50) if v else None}
    elif key in ("city", "localities", "property_type"):
        f = {{"city": "cities", "localities": "localities", "property_type": "property_types"}[key]: v or []}
    elif key == "listing":
        f = {"listing": "rent" if v and "rent" in str(v).lower() else "sale"}
    elif key == "possession_by":
        try:
            f = {"possession_by": date.fromisoformat(str(v)[:10]) if v else None}
        except ValueError:
            return
    elif key == "near":
        d = {m[1].strip().lower(): float(m[2]) for m in re.finditer(r"([a-z ]+?)\s*(?:within|:)?\s*(\d+(?:\.\d+)?)", str(v or ""), re.I)}
        f = {"near": d}
    elif key in ("bedrooms", "ready_to_move", "financing", "purpose"):
        f = {key: v}
    elif key == "timeline_months":
        f = {"timeline_months": int(v) if v is not None else None}
    if f:
        await t.update("re_requirements", r["id"], **f)


MEMORY_HOOKS.append(_sync)


def facts(u: dict[str, Any], full: bool = False) -> dict[str, Any]:
    """Only what is recorded. A missing value stays missing."""
    f = {"id": u["code"], "title": u["title"], "project": u["project"], "area": ", ".join(x for x in (u["locality"], u["city"]) if x), "type": u["property_type"], "size": re_.beds(u["bedrooms"], u["currency"]) if u["bedrooms"] else None,
         "price": re_.money(u["price"], u["currency"]) + (" per month" if u["listing"] == "rent" else ""), "built_area": f"{float(u['area_sqft']):g} sq ft" if u["area_sqft"] else None, "floor": f"{u['floor']} floor" if u["floor"] is not None else None, "status": "available" if u["availability"] == "available" else u["availability"],
         "possession": "ready to move in" if u["construction"] == "ready" else (f"possession {u['possession_date']:%B %Y}" if u["possession_date"] else "under construction, date not recorded")}
    if full:
        f |= {"bathrooms": f"{u['bathrooms']} bathrooms" if u["bathrooms"] else None, "facing": u["facing"], "furnishing": u["furnishing"], "parking": f"{u['parking']} parking space(s)" if u["parking"] else None, "lift": "has a lift" if u["has_lift"] else ("no lift" if u["has_lift"] is False else None),
              "amenities": sorted({*(u["amenities"] or []), *(u["project_amenities"] or [])}) or None, "nearby": [f"{k} {v} km" for k, v in (u["nearby"] or {}).items()] or None, "known_drawbacks": u["limitations"] or None, "rera_number": u["rera_number"], "developer": u["developer"], "address": u["address"],
              "about": u["project_description"], "price_per_sq_ft": f"{float(u['price']) / float(u['area_sqft']):,.0f} rupees per sq ft" if u["area_sqft"] and u["currency"] == "INR" and u["listing"] == "sale" else None}
    return {k: v for k, v in f.items() if v is not None}


def names(u: dict[str, Any]) -> list[str]:
    return [x for x in (u["code"], u["title"], u["project"]) if x]


def live(r: dict[str, Any]) -> set[str]:
    return {"available"} if any(x["facts"].get("status") == "available" for x in r.get("records") or []) else set()


class FindArgs(BaseModel):
    """Leave everything empty to use the saved requirements. Fill something only to look wider."""
    city: str = ""
    locality: str = ""
    max_price: float | None = None
    bedrooms: int | None = None
    property_type: str = ""


@tool("search_properties", "Find available properties that fit the saved requirements. Save requirements with `remember` first. Returns why each fits and what it misses.", FindArgs, "read", live)
async def _find(t: Tx, c: Call, a: FindArgs) -> dict[str, Any]:
    r = dict(await re_.requirement(t, c.lead_id)) if c.lead_id else {}
    r["amenities"] = await t.val("select value from memory_items where contact_id=%(c)s and key='amenities' and status='active'", c=c.contact_id) or []
    for k, v in (("cities", [a.city] if a.city else None), ("localities", [a.locality] if a.locality else None), ("budget", a.max_price), ("bedrooms", a.bedrooms), ("property_types", [a.property_type] if a.property_type else None)):
        if v is not None:
            r[k] = v
    if not (r.get("cities") or r.get("localities") or r.get("budget") or r.get("bedrooms")):
        return {"records": [], "instructions": "You know too little to search. Ask where they are looking, or their budget."}
    m = await re_.match(t, r, limit=3, exclude=await re_.rejected(t, c.lead_id) if c.lead_id else [])
    pick = m["exact"] or m["near"]
    if c.lead_id:
        for x in m["exact"]:
            await re_.relate(t, c.lead_id, x["unit"]["id"], "recommended", ", ".join(x["fit"])[:300], fit=x["fit"], miss=x["miss"], conversation_id=c.conv["id"])
    out: dict[str, Any] = {"records": [{"names": names(x["unit"]), "facts": {**facts(x["unit"]), "why_it_fits": x["fit"] or None, "what_it_misses": x["miss"] or None}} for x in pick]}
    out["instructions"] = "Suggest the best one or two, with the reason it suits this person and its main drawback." if m["exact"] else ("Nothing fits exactly. Say so first, then offer the closest and exactly what it misses." if pick else "Nothing suitable is listed. Say so, and offer to have a colleague look.")
    return out


class UnitArgs(BaseModel):
    property_id: str = Field(description="The id from search_properties")


async def unit(t: Tx, code: str) -> dict[str, Any]:
    u = await t.one(re_.UNITS + " where lower(u.code)=lower(%(c)s)", c=code.strip())
    if not u:
        raise Problem(404, "There is no property with that id. Search first.")
    return u


@tool("property_details", "Everything recorded about one property, including its drawbacks. Use before answering questions about it.", UnitArgs, "read", live)
async def _details(t: Tx, _c: Call, a: UnitArgs) -> dict[str, Any]:
    u = await unit(t, a.property_id)
    return {"records": [{"names": names(u), "facts": facts(u, True)}], "instructions": "If what they asked is not here, search_knowledge may have it; otherwise it is not recorded."}


class SlotArgs(UnitArgs):
    day: str = Field("", description="ISO date they prefer, if any")


@tool("visit_times", "Open times to visit a property.", SlotArgs, "read", lambda r: {"available"} if r.get("times") else set())
async def _slots(t: Tx, c: Call, a: SlotArgs) -> dict[str, Any]:
    u = await unit(t, a.property_id)
    tz = ZoneInfo(c.timezone)
    after = None
    if a.day:
        try:
            after = datetime.combine(date.fromisoformat(a.day[:10]), datetime.min.time(), tz)
        except ValueError:
            pass
    s = await re_.open_slots(t, u["id"], after=after)
    same = [x for x in s if after and x["starts_at"].astimezone(tz).date() == after.date()]
    show = (same or s)[:: max(1, len(same or s) // 5)][:5] if same else s[:5]
    return {"times": [{"time": c.local(x["starts_at"]), "starts_at": x["starts_at"].astimezone(tz).isoformat()} for x in show], "asked_day_is_full": bool(after and not same), "instructions": "Offer two that suit what they said."}


class VisitArgs(UnitArgs):
    starts_at: str = Field(description="Exactly as given by visit_times")


def _when(c: Call, s: str) -> datetime:
    try:
        d = datetime.fromisoformat(s)
    except ValueError:
        raise Problem(422, "Use a time from visit_times") from None
    return d if d.tzinfo else d.replace(tzinfo=ZoneInfo(c.timezone))


@tool("request_visit", "Ask the team for a site visit at an open time the customer chose. The team confirms it afterwards.", VisitArgs, "write", lambda r: {"meeting_requested"} if r.get("requested") else set())
async def _visit(t: Tx, c: Call, a: VisitArgs) -> dict[str, Any]:
    u = await unit(t, a.property_id)
    m = await re_.request_visit(t, "ai", c.contact_id, c.lead_id, u["id"], _when(c, a.starts_at))
    return {"requested": True, "visit": str(m["id"])[:8], "property": u["title"], "time": c.local(m["starts_at"]), "status": "waiting for the team to confirm"}


class MoveArgs(BaseModel):
    visit: str = Field(description="The id from my_meetings")
    starts_at: str = Field(description="Exactly as given by visit_times")
    reason: str = ""


@tool("change_visit", "Ask to move an existing site visit to another open time. The old time is kept until the team confirms the new one.", MoveArgs, "write", lambda r: {"meeting_requested"} if r.get("requested") else set())
async def _move(t: Tx, c: Call, a: MoveArgs) -> dict[str, Any]:
    m = await find_meeting(t, c, a.visit)
    r = await re_.reschedule(t, "ai", m["id"], _when(c, a.starts_at), a.reason or None)
    return {"requested": True, "new_time": c.local(r["proposed_starts_at"]), "status": "waiting for the team to confirm the change"}


class RejectArgs(UnitArgs):
    reason: str = Field(description="Why it does not suit them, in their terms")


@tool("not_interested", "The customer does not want this property. It will not be suggested again.", RejectArgs, "write")
async def _reject(t: Tx, c: Call, a: RejectArgs) -> dict[str, Any]:
    u = await unit(t, a.property_id)
    if c.lead_id:
        await re_.relate(t, c.lead_id, u["id"], "rejected", a.reason[:300], conversation_id=c.conv["id"])
    return {"noted": True}


_ = claims._rx
claims.FEATURES.update({
    "pool": _(r"\b(?:swimming )?pool\b", "स्विमिंग पूल", "সুইমিং পুল"), "gym": _(r"\bgym(?:nasium)?\b", "जिम", "জিম"), "lift": _(r"\b(?:lift|elevator)s?\b", "लिफ्ट", "লিফট"), "parking": _(r"\bparking\b", "पार्किंग", "পার্কিং"),
    "power backup": _(r"\bpower back ?up|generator\b", "पावर बैकअप", "পাওয়ার ব্যাকআপ", "জেনারেটর"), "garden": _(r"\b(?:garden|park facing|landscaped)\b", "गार्डन", "बगीचा", "বাগান", "গার্ডেন"), "clubhouse": _(r"\bclub ?house\b", "क्लब ?हाउस", "ক্লাব ?হাউস"), "security": _(r"\b(?:24.?7 security|cctv|gated)\b", "सीसीटीवी", "সিসিটিভি"),
    "rera": _(r"\brera\b", "रेरा", "রেরা"), "loan": _(r"\b(?:loan (?:is |will be )?approved|approved (?:by|for) (?:sbi|hdfc|icici|banks?)|pre-?approved)\b", "लोन (?:अप्रूव|मंज़ूर|मंजूर)", "লোন (?:অ্যাপ্রুভ|মঞ্জুর)"), "vastu": _(r"\bva+stu\b", "वास्तु", "বাস্তু"),
    "nearby place": _(r"\b(?:close to|near(?: to| the)?|walking distance|next to|minutes from)\b.{0,40}\b(?:metro|school|hospital|station|airport|market|mall)\b", "(?:मेट्रो|स्कूल|अस्पताल|स्टेशन).{0,20}(?:पास|नज़दीक|करीब)", "(?:মেট্রো|স্কুল|হাসপাতাল|স্টেশন).{0,20}(?:কাছে|পাশে)"),
    "legal": _(r"\b(?:clear title|legally (?:clear|verified|safe)|no (?:legal )?dispute|occupancy certificate|completion certificate)\b", "क्लियर टाइटल", "ক্লিয়ার টাইটেল")})

prompt.BRIEF.append("""PROPERTY
You help people buy or rent homes. Understand the life behind the request: who will live there, daily travel, health, noise, work hours, money worries, who else decides. That is what makes a suggestion useful.
- One or two suggestions at a time, each tied to something they told you, with its honest drawback.
- When budget and wishes do not meet, say so and explore what matters most to them.
- The aim of a first call is a request for a site visit. As soon as a property interests them, suggest seeing it and offer two open times. If they say no, respect it, find out why, and suggest it again only if something changes.
- Legal title, loan approval, tax and future price are for approved documents or a colleague.""")


async def _context(t: Tx, conv: dict[str, Any]) -> str:
    if not conv["lead_id"]:
        return ""
    rows = await t.all("select u.code, u.title, r.relation, r.reason from re_lead_units r join re_units u on u.id=r.unit_id where r.lead_id=%(l)s and r.updated_at >= %(s)s order by r.updated_at desc limit 8", l=conv["lead_id"], s=conv["created_at"])
    return "Properties so far:\n" + "\n".join(f"- {r['code']} {r['title']}: {r['relation']}" + (f" ({r['reason']})" if r["reason"] else "") for r in rows) if rows else ""


prompt.CONTEXT.append(_context)
