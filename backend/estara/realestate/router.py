from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, UploadFile
from pydantic import BaseModel, Field

from ..crm import router as crm_router
from ..platform import storage
from ..platform.crud import VISIBLE_CONTACT, fetch, register
from ..platform.db import Tx
from ..platform.errors import Problem
from ..platform.web import WS, Ctx
from . import service

router = APIRouter(prefix="/v1/realestate", tags=["real estate"])
UNIT = "project_id code title city locality property_type listing bedrooms bathrooms area_sqft floor facing furnishing parking has_lift price currency availability construction possession_date amenities nearby limitations"


async def _unit_before(t: Tx, c: Ctx, b: dict[str, Any], old: dict[str, Any] | None) -> None:
    if not old and not b.get("currency"):
        b["currency"] = await t.val("select currency from workspaces where id=vos_ws()")
    n = b.get("nearby")
    if n is not None and not (isinstance(n, dict) and all(isinstance(v, int | float) and v >= 0 for v in n.values())):
        raise Problem(422, "Nearby places need a distance in km")


async def _unit_after(t: Tx, c: Ctx, row: dict[str, Any], old: dict[str, Any] | None) -> None:
    await service.unit_changed(t, row, old, c.actor)


async def _slot_before(t: Tx, c: Ctx, b: dict[str, Any], old: dict[str, Any] | None) -> None:
    if old and set(b) - {"capacity", "closed"}:
        raise Problem(422, "Close this time and add another instead")
    if not old:
        crm_router.aware(datetime.fromisoformat(str(b["starts_at"]).replace("Z", "+00:00")))
        if not await t.one("select 1 x from re_projects where id=%(p)s union all select 1 from re_units where id=%(p)s and project_id is null", p=b["place_id"]):
            raise Problem(404, "Project not found")


register("developers", "re_developers", "inventory.read", "inventory.write", "name description", required="name", search="name", order="name", delete="inventory.write")
register("projects", "re_projects", "inventory.read", "inventory.write", "developer_id name city locality address rera_number latitude longitude amenities description possession_date construction", required="name city", search="name city locality", filters="city developer_id construction", order="name", delete="inventory.write",
         select="(select name from re_developers d where d.id=re_projects.developer_id) developer, (select count(*) from re_units u where u.project_id=re_projects.id) units, (select count(*) from re_units u where u.project_id=re_projects.id and u.availability='available') available_units")
register("units", "re_units", "inventory.read", "inventory.write", UNIT, required="code title city property_type price", search="code title locality city", filters="project_id city availability listing bedrooms property_type construction", order="updated_at desc", delete="inventory.write",
         select="(select name from re_projects p where p.id=re_units.project_id) project", before_write=_unit_before, after_write=_unit_after)
register("unit-prices", "re_unit_prices", "inventory.read", None, "", filters="unit_id")
register("unit-status", "re_unit_status", "inventory.read", None, "", filters="unit_id")
register("visit-slots", "re_visit_slots", "inventory.read", "inventory.write", "place_id starts_at capacity closed", required="place_id starts_at capacity", filters="place_id closed", order="starts_at", before_write=_slot_before, where="{t}.starts_at > now()-interval '1 day'",
         select="(select count(*) from re_site_visits v join meetings m on m.id=v.meeting_id and m.status in ('requested','confirmed','reschedule_requested') where v.slot_id=re_visit_slots.id or v.proposed_slot_id=re_visit_slots.id) taken, coalesce((select name from re_projects p where p.id=re_visit_slots.place_id),(select title from re_units u where u.id=re_visit_slots.place_id)) place")
register("requirements", "re_requirements", "crm.read", None, "", filters="lead_id listing bedrooms", order="updated_at desc", scope="exists (select 1 from leads l where l.id={t}.lead_id and (l.owner_id is null or l.owner_id=%(_me)s))",
         select="(select c.full_name from leads l join contacts c on c.id=l.contact_id where l.id=re_requirements.lead_id) contact_name, (select l.contact_id from leads l where l.id=re_requirements.lead_id) contact_id, (select l.band from leads l where l.id=re_requirements.lead_id) band, (select l.status from leads l where l.id=re_requirements.lead_id) lead_status, (select count(*) from re_lead_units x where x.lead_id=re_requirements.lead_id and x.relation<>'rejected') matched, (select count(*) from re_lead_units x where x.lead_id=re_requirements.lead_id and x.relation='rejected') rejected")
register("site-visits", "meetings", "crm.read", "meetings.confirm", "host_id notes", filters="status contact_id host_id lead_id", search="title", order="starts_at", where="{t}.kind='site_visit'", scope="{t}.host_id = %(_me)s or " + VISIBLE_CONTACT,
         select="(select full_name from contacts _n where _n.id=meetings.contact_id) contact_name, (select u.full_name from memberships m join users u on u.id=m.user_id where m.id=meetings.host_id) host_name, (select full_name from users u where u.id=meetings.confirmed_by_user_id) confirmed_by_name, (select jsonb_build_object('id',u.id,'code',u.code,'title',u.title,'project',(select name from re_projects p where p.id=u.project_id)) from re_site_visits v join re_units u on u.id=v.unit_id where v.meeting_id=meetings.id) unit")
register("media", "re_media", "inventory.read", "inventory.write", "unit_id project_id url caption", filters="unit_id project_id", delete="inventory.write")

FIELDS = ["code", "title", "project", "city", "locality", "property_type", "listing", "bedrooms", "bathrooms", "area_sqft", "floor", "facing", "furnishing", "parking", "has_lift", "price", "currency", "availability", "construction", "possession_date", "amenities", "nearby", "limitations"]


def _num(v: str) -> float:
    from ..agents.claims import numbers
    n = numbers(v)
    if len(n) != 1:
        raise Problem(422, f"Not a number: {v[:30]}")
    return n[0].value


async def _import(t: Tx, r: dict[str, str], actor: str) -> tuple[Any, bool]:
    f: dict[str, Any] = {k: v for k, v in r.items() if k in FIELDS and k != "project"}
    for k in ("bedrooms", "bathrooms", "floor", "parking"):
        if k in f:
            f[k] = int(_num(f[k]))
    for k in ("price", "area_sqft"):
        if k in f:
            f[k] = _num(f[k])
    if "has_lift" in f:
        f["has_lift"] = f["has_lift"].lower() in ("yes", "true", "1", "y")
    for k in ("amenities", "limitations"):
        if k in f:
            f[k] = [x.strip() for x in f[k].replace(";", ",").split(",") if x.strip()]
    if "nearby" in f:
        f["nearby"] = {p.rsplit(" ", 1)[0].strip(): float(p.rsplit(" ", 1)[1]) for p in map(str.strip, f["nearby"].replace(";", ",").replace("km", "").split(",")) if p}
    for k in ("listing", "availability", "construction"):
        if k in f:
            f[k] = f[k].lower().replace(" ", "_")
    f["property_type"] = service.ptype(f.get("property_type"))
    f["currency"] = (f.get("currency") or await t.val("select currency from re_units where code=%(c)s", c=f["code"]) or await t.val("select currency from workspaces where id=vos_ws()")).upper()
    if r.get("project"):
        await t.insert("re_projects", "do nothing", name=r["project"], city=r["city"], locality=r.get("locality"))
        f["project_id"] = await t.val("select id from re_projects where name=%(n)s and city=%(c)s", n=r["project"], c=r["city"])
    old = await t.one("select * from re_units where code=%(c)s for update", c=f["code"])
    row = await t.update("re_units", old["id"], **f) if old else await t.insert("re_units", **f)
    assert row
    await service.unit_changed(t, row, old, actor)
    return row["id"], not old


crm_router.IMPORTERS["units"] = (FIELDS, ["code", "title", "city", "property_type", "price"], _import)
crm_router.ALIASES.update({"unit": "code", "unit_code": "code", "unit_no": "code", "bhk": "bedrooms", "area": "area_sqft", "carpet_area": "area_sqft", "type": "property_type", "location": "locality", "project_name": "project", "status": "availability"})


class Requirement(BaseModel):
    listing: Literal["sale", "rent"] = "sale"
    cities: list[str] = []
    localities: list[str] = []
    property_types: list[str] = []
    bedrooms: int | None = Field(None, ge=0, le=20)
    budget: float | None = Field(None, gt=0)
    budget_type: Literal["strict", "flexible"] = "strict"
    stretch_pct: int | None = Field(None, ge=0, le=50)
    ready_to_move: bool | None = None
    possession_by: str | None = None
    purpose: str | None = None
    financing: str | None = None
    must: list[str] = []
    near: dict[str, float] = {}


@router.get("/leads/{id}")
async def lead(id: uuid.UUID, c: WS) -> dict[str, Any]:
    c.need("inventory.read")
    async with c.tx() as t:
        await fetch(t, c, "leads", id)
        req = await t.one("select * from re_requirements where lead_id=%(i)s", i=id) or {}
        m = await service.match(t, req, limit=10, exclude=await service.rejected(t, id)) if req else {"exact": [], "near": [], "total": 0}
        return {"requirement": req, "matches": m, "units": await t.all("select r.*, u.code, u.title, u.price, u.currency, u.availability from re_lead_units r join re_units u on u.id=r.unit_id where r.lead_id=%(i)s order by r.updated_at desc", i=id),
                "evidence": await t.all("select e.conversation_id, e.turn_no, e.kind, e.source, e.content, e.created_at from evidence e join conversations v on v.id=e.conversation_id where v.lead_id=%(i)s and e.kind='record' order by e.created_at desc limit 50", i=id)}


@router.put("/leads/{id}")
async def save_requirement(id: uuid.UUID, b: Requirement, c: WS) -> dict[str, Any]:
    c.need("crm.write")
    async with c.tx() as t:
        await fetch(t, c, "leads", id)
        r = await service.requirement(t, id)
        cur = await t.val("select currency from workspaces where id=vos_ws()")
        await t.update("re_requirements", r["id"], **b.model_dump(), budget_currency=cur)
        from ..crm.service import rescore
        await rescore(t, id)
        await c.audit(t, "requirement.save", "leads", id)
    return await lead(id, c)


class Relation(BaseModel):
    unit_id: uuid.UUID
    relation: Literal["shortlisted", "rejected"]
    reason: str | None = None


@router.post("/leads/{id}/units")
async def relate(id: uuid.UUID, b: Relation, c: WS) -> dict[str, Any]:
    c.need("crm.write")
    async with c.tx() as t:
        await fetch(t, c, "leads", id)
        await service.relate(t, id, b.unit_id, b.relation, b.reason)
    return {"ok": True}


@router.get("/units/{id}/slots")
async def slots(id: uuid.UUID, c: WS) -> list[dict[str, Any]]:
    c.need("inventory.read")
    async with c.tx() as t:
        return await service.open_slots(t, id)


class VisitIn(BaseModel):
    lead_id: uuid.UUID
    unit_id: uuid.UUID
    starts_at: datetime


@router.post("/visits")
async def book(b: VisitIn, c: WS) -> dict[str, Any]:
    c.need("crm.write")
    async with c.tx() as t:
        ld = await fetch(t, c, "leads", b.lead_id)
        m = await service.request_visit(t, c.actor, ld["contact_id"], ld["id"], b.unit_id, crm_router.aware(b.starts_at))
        await c.audit(t, "visit.request", "meetings", m["id"])
        return m


class MoveIn(BaseModel):
    starts_at: datetime
    reason: str | None = None


@router.post("/visits/{id}/reschedule")
async def reschedule(id: uuid.UUID, b: MoveIn, c: WS) -> dict[str, Any]:
    c.need("crm.write")
    async with c.tx() as t:
        await fetch(t, c, "meetings", id)
        return await service.reschedule(t, c.actor, id, crm_router.aware(b.starts_at), b.reason)


@router.get("/visits/{id}")
async def visit(id: uuid.UUID, c: WS) -> dict[str, Any]:
    async with c.tx() as t:
        await fetch(t, c, "meetings", id)
        return await t.one("select v.*, u.code, u.title, u.price, u.currency from re_site_visits v join re_units u on u.id=v.unit_id where v.meeting_id=%(i)s", i=id) or {}


@router.post("/media")
async def upload(file: UploadFile, c: WS, unit_id: str = "", project_id: str = "", caption: str = "") -> dict[str, Any]:
    c.need("inventory.write")
    data = await file.read()
    storage.check_upload(file.filename or "", data, {"png", "jpg", "jpeg", "pdf"})
    async with c.tx() as t:
        f = await storage.save(t, file.filename or "photo", data, file.content_type or "", "media", c.user["id"])
        return await t.insert("re_media", unit_id=unit_id or None, project_id=project_id or None, file_id=f["id"], caption=caption or None) or {}


