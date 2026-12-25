"""CRM API: configured records plus the actions that carry rules."""
from __future__ import annotations

import csv
import io
import uuid
from datetime import UTC, datetime
from typing import Any, Literal

from fastapi import APIRouter, Response, UploadFile
from pydantic import BaseModel, Field

from ..platform import events, jobs, storage
from ..platform.crud import VISIBLE_CONTACT, fetch, register
from ..platform.db import Tx, tx
from ..platform.errors import Problem
from ..platform.region import REGION
from ..platform.web import WS, Ctx
from . import service

router = APIRouter(prefix="/v1", tags=["crm"])
OWN = "{t}.owner_id is null or {t}.owner_id = %(_me)s"
CONTACT_NAME = "(select full_name from contacts _n where _n.id={t}.contact_id) contact_name"


def who(col: str, name: str) -> str:
    return f"(select u.full_name from memberships _m join users u on u.id=_m.user_id where _m.id={{t}}.{col}) {name}"


def reg(name: str, table: str, read: str, write: str | None, cols: str, **k: Any) -> None:
    if "select" in k:
        k["select"] = k["select"].replace("{t}", table)
    register(name, table, read, write, cols, **k)


async def _contact_owner(t: Tx, c: Ctx, b: dict[str, Any], old: dict[str, Any] | None) -> None:
    if "owner_id" in b and (b["owner_id"] or old) and not c.sees_all and str(b["owner_id"]) != str(c.membership_id):
        raise Problem(403, "Only a manager can assign records to someone else")
    if old is None and not c.sees_all and not b.get("owner_id"):
        b["owner_id"] = c.membership_id


async def _lead_before(t: Tx, c: Ctx, b: dict[str, Any], old: dict[str, Any] | None) -> None:
    await _contact_owner(t, c, b, old)
    if old is None:
        b["source_id"] = b.get("source_id") or await service.source_id(t, "manual")


async def _lead_after(t: Tx, c: Ctx, row: dict[str, Any], old: dict[str, Any] | None) -> None:
    if old is None:
        await service.activity(t, row["contact_id"], "lead.created", "Lead added by the team", c.actor, lead_id=row["id"])
        await events.emit(t, "lead.created", lead_id=row["id"], contact_id=row["contact_id"], source="manual")
    elif old["status"] != row["status"]:
        await service.activity(t, row["contact_id"], "lead.status", f"Lead marked {row['status']}", c.actor, lead_id=row["id"])
    await service.rescore(t, row["id"])


async def _task_before(t: Tx, c: Ctx, b: dict[str, Any], old: dict[str, Any] | None) -> None:
    if old is None:
        b["created_by"] = c.actor
    if b.get("status") in ("done", "cancelled"):
        b["completed_at"] = datetime.now(UTC)
    if "due_at" in b:
        b["reminded_at"] = None


PTS = "(select coalesce(jsonb_agg(jsonb_build_object('kind',p.kind,'value',p.value,'verified',l.verified_at is not null)),'[]') from contact_point_links l join contact_points p on p.id=l.point_id where l.contact_id={t}.id) points"
reg("contacts", "contacts", "crm.read", "crm.write", "full_name company language city notes owner_id", scope=OWN, where="{t}.deleted_at is null and {t}.merged_into_id is null", order="last_activity_at desc nulls last",
    search=["full_name", "company", "exists (select 1 from contact_point_links l join contact_points p on p.id=l.point_id where l.contact_id=contacts.id and p.value ilike %(q)s)"], filters="owner_id language city",
    select=PTS + ", " + who("owner_id", "owner_name"), before_write=_contact_owner)
reg("leads", "leads", "crm.read", "crm.write", "contact_id source_id title status owner_id disqualified_reason", required="contact_id", scope=OWN, search=["title", "exists (select 1 from contacts c where c.id=leads.contact_id and c.full_name ilike %(q)s)"],
    filters="status band owner_id source_id contact_id", order="updated_at desc", select=CONTACT_NAME + ", " + who("owner_id", "owner_name") + ", (select label from lead_sources s where s.id={t}.source_id) source",
    before_write=_lead_before, after_write=_lead_after)
reg("deals", "deals", "crm.read", "crm.write", "title value currency owner_id expected_close", scope=OWN, search="title", filters="pipeline_id stage_id owner_id contact_id lead_id", select=CONTACT_NAME + ", " + who("owner_id", "owner_name") + ", (select name from stages s where s.id={t}.stage_id) stage, (select kind from stages s where s.id={t}.stage_id) stage_kind",
    before_write=_contact_owner, order="updated_at desc")
reg("tasks", "tasks", "crm.read", "crm.write", "contact_id lead_id title kind status due_at assignee_id note completed_at reminded_at created_by", required="title", search="title", filters="status assignee_id contact_id lead_id kind", order="due_at nulls last",
    scope="{t}.assignee_id = %(_me)s or ({t}.assignee_id is null and ({t}.contact_id is null or " + VISIBLE_CONTACT + "))", select=CONTACT_NAME + ", " + who("assignee_id", "assignee_name"), delete="crm.write", before_write=_task_before)
reg("meetings", "meetings", "crm.read", "crm.write", "title location host_id notes", scope="{t}.host_id = %(_me)s or " + VISIBLE_CONTACT, search="title", filters="status kind contact_id host_id lead_id", order="starts_at", select=CONTACT_NAME + ", " + who("host_id", "host_name"))
reg("activities", "activities", "crm.read", None, "", scope="{t}.contact_id is null or " + VISIBLE_CONTACT, filters="contact_id lead_id deal_id kind", order="occurred_at desc", select=CONTACT_NAME)
reg("notes", "notes", "crm.read", "crm.write", "contact_id body author", required="contact_id body", scope=VISIBLE_CONTACT, filters="contact_id", delete="crm.write")
reg("messages", "messages", "crm.read", None, "", scope="{t}.contact_id is not null and " + VISIBLE_CONTACT, filters="contact_id status channel", select=CONTACT_NAME)
reg("sources", "lead_sources", "crm.read", None, "", order="label", where="{t}.key in ('inbound_call','manual')")
reg("pipelines", "pipelines", "crm.read", "settings.manage", "name is_default", required="name")
reg("stages", "stages", "crm.read", "settings.manage", "pipeline_id name position kind", required="pipeline_id name position", filters="pipeline_id", order="position", delete="settings.manage")
reg("assignment-rules", "assignment_rules", "crm.read", "settings.manage", "name position field value membership_id team_id active", required="name field", order="position", delete="settings.manage")
reg("templates", "message_templates", "crm.read", "settings.manage", "name channel subject body provider_template purpose language", required="name channel body purpose", filters="channel purpose language", select="(select full_name from users u where u.id=message_templates.approved_by_user_id) approved_by", order="name", delete="settings.manage")
reg("suppression", "suppression_list", "privacy.manage", "privacy.manage", "value channel reason", required="value", search="value", delete="privacy.manage")
reg("consents", "consents", "crm.read", None, "", scope=VISIBLE_CONTACT, filters="contact_id purpose")
reg("imports", "imports", "crm.all", None, "")
reg("import-rows", "import_rows", "crm.all", None, "", filters="import_id status", order="row_number")


async def _note_author(t: Tx, c: Ctx, b: dict[str, Any], old: dict[str, Any] | None) -> None:
    b["author"] = c.user["full_name"] or c.actor


async def _suppress_norm(t: Tx, c: Ctx, b: dict[str, Any], old: dict[str, Any] | None) -> None:
    if v := b.get("value"):
        b["value"] = service.email(v) or service.phone(v) or v


from ..platform.crud import REG

REG["notes"].before_write = _note_author
REG["suppression"].before_write = _suppress_norm


@events.on_setup
async def setup(t: Tx) -> None:
    p = await t.insert("pipelines", name="Sales", is_default=True)
    assert p
    for i, (n, k) in enumerate([("New enquiry", "open"), ("Qualified", "open"), ("Site visit", "open"), ("Negotiation", "open"), ("Booking", "open"), ("Won", "won"), ("Lost", "lost")]):
        await t.insert("stages", pipeline_id=p["id"], name=n, position=i, kind=k)
    for key in service.SOURCES:
        await service.source_id(t, key)


class ContactIn(BaseModel):
    full_name: str = Field("", max_length=200)
    phone: str = ""
    email: str = ""
    company: str | None = None
    language: str | None = None
    city: str | None = None
    owner_id: uuid.UUID | None = None
    source: Literal["inbound_call", "manual"] | None = None


@router.post("/contacts")
async def create_contact(b: ContactIn, c: WS) -> dict[str, Any]:
    c.need("crm.write")
    ph, em = service.phone(b.phone), service.email(b.email)
    if b.phone and not ph:
        raise Problem(422, "That phone number is not valid", fields=["phone"])
    if b.email and not em:
        raise Problem(422, "That email is not valid", fields=["email"])
    own = b.model_dump(include={"owner_id"})
    async with c.tx() as t:
        await _contact_owner(t, c, own, None)
        row, created = await service.find_or_create(t, name=b.full_name, phone_=ph, email_=em, actor=c.actor, company=b.company, language=b.language, city=b.city, owner_id=own["owner_id"])
        if not created and not c.sees_all and row["owner_id"] not in (None, c.membership_id):
            raise Problem(409, "This person is already a colleague's contact. Ask a manager.")
        if b.source:
            await service.capture_lead(t, row, b.source, actor=c.actor)
        await c.audit(t, "contacts.create", "contacts", row["id"], created=created)
        return {**await fetch(t, c, "contacts", row["id"]), "created": created}


@router.get("/contacts/{id}/profile")
async def profile(id: uuid.UUID, c: WS) -> dict[str, Any]:
    """Everything about one customer on one page."""
    c.need("crm.read")
    async with c.tx() as t:
        row = await fetch(t, c, "contacts", id)
        q = {"leads": "select l.*, s.label source from leads l left join lead_sources s on s.id=l.source_id where l.contact_id=%(i)s order by l.created_at desc",
             "deals": "select d.*, s.name stage from deals d join stages s on s.id=d.stage_id where d.contact_id=%(i)s order by d.created_at desc",
             "timeline": "select * from activities where contact_id=%(i)s order by occurred_at desc limit 100", "tasks": "select * from tasks where contact_id=%(i)s order by status, due_at nulls last limit 50",
             "meetings": "select * from meetings where contact_id=%(i)s order by starts_at desc limit 50", "notes": "select * from notes where contact_id=%(i)s order by created_at desc limit 50",
             "memory": "select * from memory_items where contact_id=%(i)s order by (status='active') desc, created_at desc limit 100", "concerns": "select * from concerns where contact_id=%(i)s order by created_at desc limit 50",
             "conversations": "select id, channel, language, status, summary, outcome, created_at, ended_at from conversations where contact_id=%(i)s order by created_at desc limit 30",
             "consents": "select distinct on (purpose) purpose, granted, source, evidence, created_at from consents where contact_id=%(i)s order by purpose, created_at desc",
             "files": "select a.id attachment_id, f.id, f.name, f.size, f.created_at from attachments a join files f on f.id=a.file_id where a.contact_id=%(i)s order by f.created_at desc",
             "messages": "select id, channel, status, error, subject, body, created_at from messages where contact_id=%(i)s order by created_at desc limit 30",
             "follow_ups": "select f.*, (select coalesce(jsonb_agg(jsonb_build_object('no',a.attempt_no,'channel',a.channel,'outcome',a.outcome,'detail',a.detail,'at',a.created_at) order by a.attempt_no),'[]') from follow_up_attempts a where a.follow_up_id=f.id) attempts from follow_ups f where contact_id=%(i)s order by created_at desc limit 20",
             "calls": "select id, status, started_at, duration_seconds, conversation_id, end_reason from calls where contact_id=%(i)s order by started_at desc limit 30"}
        return {"contact": row, **{k: await t.all(s, i=id) for k, s in q.items()}}


class PointIn(BaseModel):
    kind: Literal["phone", "email"]
    value: str


@router.post("/contacts/{id}/points")
async def add_point(id: uuid.UUID, b: PointIn, c: WS) -> dict[str, Any]:
    c.need("crm.write")
    v = service.phone(b.value) if b.kind == "phone" else service.email(b.value)
    if not v:
        raise Problem(422, f"That {b.kind} is not valid")
    async with c.tx() as t:
        await fetch(t, c, "contacts", id)
        await service.link_point(t, id, b.kind, v)
        await c.audit(t, "contact.point_add", "contacts", id, kind=b.kind)
    return {"value": v}


@router.delete("/contacts/{id}/points")
async def remove_point(id: uuid.UUID, kind: str, value: str, c: WS) -> dict[str, Any]:
    c.need("crm.write")
    async with c.tx() as t:
        await fetch(t, c, "contacts", id)
        await t.run("delete from contact_point_links l using contact_points p where p.id=l.point_id and l.contact_id=%(i)s and p.kind=%(k)s and p.value=%(v)s", i=id, k=kind, v=value)
        await c.audit(t, "contact.point_remove", "contacts", id, kind=kind)
    return {"ok": True}


@router.get("/duplicates")
async def duplicates(c: WS) -> list[dict[str, Any]]:
    c.need("crm.all")
    async with c.tx() as t:
        return await service.duplicates(t)


class MergeIn(BaseModel):
    keep: uuid.UUID
    drop: uuid.UUID


@router.post("/contacts/merge")
async def merge(b: MergeIn, c: WS) -> dict[str, Any]:
    c.need("crm.delete")
    async with c.tx() as t:
        r = await service.merge(t, b.keep, b.drop, c.actor)
        await c.audit(t, "contact.merge", "contacts", b.keep, merged=str(b.drop))
    return r


class DealIn(BaseModel):
    contact_id: uuid.UUID
    title: str = Field(min_length=1, max_length=200)
    lead_id: uuid.UUID | None = None
    pipeline_id: uuid.UUID | None = None
    stage_id: uuid.UUID | None = None
    value: float | None = Field(None, ge=0)
    expected_close: str | None = None


@router.post("/deals")
async def create_deal(b: DealIn, c: WS) -> dict[str, Any]:
    c.need("crm.write")
    async with c.tx() as t:
        ct = await fetch(t, c, "contacts", b.contact_id)
        if b.lead_id and (await fetch(t, c, "leads", b.lead_id))["contact_id"] != b.contact_id:
            raise Problem(422, "That lead belongs to another contact")
        d = await service.create_deal(t, c.actor, owner_id=ct["owner_id"] or c.membership_id, **b.model_dump())
        await c.audit(t, "deals.create", "deals", d["id"])
        return d


class MoveIn(BaseModel):
    stage_id: uuid.UUID
    lost_reason: str | None = None


@router.post("/deals/{id}/move")
async def move_deal(id: uuid.UUID, b: MoveIn, c: WS) -> dict[str, Any]:
    c.need("crm.write")
    async with c.tx() as t:
        await fetch(t, c, "deals", id)
        r = await service.move_deal(t, id, b.stage_id, c.actor, b.lost_reason)
        await c.audit(t, "deals.move", "deals", id)
        return r


@router.get("/leads/{id}/detail")
async def lead_detail(id: uuid.UUID, c: WS) -> dict[str, Any]:
    c.need("crm.read")
    async with c.tx() as t:
        return {"lead": await fetch(t, c, "leads", id), "scores": await t.all("select score, maximum, band, factors, model_version, created_at from scores where lead_id=%(i)s order by created_at desc limit 20", i=id)}


@router.get("/score-model")
async def score_model(c: WS) -> dict[str, Any]:
    async with c.tx() as t:
        m = await t.one("select version, weights, thresholds from score_models where active")
    return {**(m or {"version": 0, "weights": service.DEFAULT_WEIGHTS, "thresholds": {"hot": 60, "warm": 30}}), "available": sorted(service.FACTORS)}


class ScoreIn(BaseModel):
    weights: dict[str, int]
    hot: int = Field(60, ge=1, le=100)
    warm: int = Field(30, ge=0, le=99)


@router.put("/score-model")
async def save_score(b: ScoreIn, c: WS) -> dict[str, Any]:
    c.need("settings.manage")
    if set(b.weights) - set(service.FACTORS) or any(v < 0 or v > 100 for v in b.weights.values()) or not sum(b.weights.values()) or b.warm >= b.hot:
        raise Problem(422, "Weights are 0 to 100, and warm must be below hot")
    async with c.tx() as t:
        v = (await t.val("select coalesce(max(version),0) from score_models")) + 1
        await t.run("update score_models set active=false where active")
        await t.insert("score_models", version=v, weights=b.weights, thresholds={"hot": b.hot, "warm": b.warm})
        await jobs.enqueue(t, "leads.rescore", {}, key=f"rescore:{v}")
        await c.audit(t, "score_model.save", version=v)
    return {"version": v}


@jobs.job("leads.rescore")
async def rescore_all(ws: Any, _p: dict[str, Any]) -> None:
    async with tx(ws) as t:
        ids = [r["id"] for r in await t.all("select id from leads where status in ('open','qualified')")]
    for i in ids:
        async with tx(ws) as t:
            await service.rescore(t, i)


class MeetingIn(BaseModel):
    contact_id: uuid.UUID
    lead_id: uuid.UUID | None = None
    title: str = Field(min_length=1, max_length=200)
    kind: str = Field("meeting", max_length=40)
    starts_at: datetime
    minutes: int = Field(45, ge=5, le=600)
    location: str | None = None
    host_id: uuid.UUID | None = None
    notes: str | None = None


def aware(d: datetime) -> datetime:
    if d.tzinfo is None:
        raise Problem(422, "The time needs a time zone")
    return d


@router.post("/meetings")
async def create_meeting(b: MeetingIn, c: WS) -> dict[str, Any]:
    c.need("crm.write")
    if b.kind == "site_visit":
        raise Problem(422, "Ask for site visits on the site-visit page")
    aware(b.starts_at)
    async with c.tx() as t:
        await fetch(t, c, "contacts", b.contact_id)
        m = await service.request_meeting(t, c.actor, **b.model_dump())
        await c.audit(t, "meetings.create", "meetings", m["id"])
        return m


class MeetingMove(BaseModel):
    status: Literal["confirmed", "reschedule_requested", "completed", "no_show", "cancelled"]
    starts_at: datetime | None = None
    reason: str | None = Field(None, max_length=500)
    feedback: dict[str, Any] | None = None
    rating: int | None = Field(None, ge=1, le=5)


@router.post("/meetings/{id}/status")
async def meeting_status(id: uuid.UUID, b: MeetingMove, c: WS) -> dict[str, Any]:
    c.need("meetings.confirm")
    async with c.tx() as t:
        await fetch(t, c, "meetings", id)
        m = await service.move_meeting(t, id, b.status, c.actor, user_id=c.user["id"], starts_at=aware(b.starts_at) if b.starts_at else None, reason=b.reason, feedback=b.feedback, rating=b.rating)
        await c.audit(t, "meetings.status", "meetings", id, status=b.status)
        return m


@router.get("/meetings/{id}/history")
async def meeting_history(id: uuid.UUID, c: WS) -> list[dict[str, Any]]:
    async with c.tx() as t:
        await fetch(t, c, "meetings", id)
        return await t.all("select from_status,to_status,actor,reason,created_at from meeting_status_history where meeting_id=%(i)s order by created_at", i=id)


class ConsentIn(BaseModel):
    purpose: Literal["call", "recording", "transcription", "whatsapp", "email", "sms"]
    granted: bool
    evidence: str = Field(min_length=3, max_length=500)


@router.post("/contacts/{id}/consents")
async def add_consent(id: uuid.UUID, b: ConsentIn, c: WS) -> dict[str, Any]:
    c.need("crm.write")
    async with c.tx() as t:
        await fetch(t, c, "contacts", id)
        await t.insert("consents", contact_id=id, source=f"staff:{c.actor}", **b.model_dump())
        await service.activity(t, id, "consent", f"Consent for {b.purpose} {'given' if b.granted else 'withdrawn'}", c.actor)
    return {"ok": True}


class MessageIn(BaseModel):
    contact_id: uuid.UUID
    channel: Literal["email", "whatsapp"]
    subject: str | None = Field(None, max_length=200)
    body: str = Field("", max_length=4000)
    template_id: uuid.UUID | None = None


@router.post("/messages")
async def send_message(b: MessageIn, c: WS) -> dict[str, Any]:
    """One message from a colleague to one customer. WhatsApp goes out only as an approved template."""
    c.need("crm.write")
    from .messaging import fields, queue, render
    async with c.tx() as t:
        ct = await fetch(t, c, "contacts", b.contact_id)
        to = next((p["value"] for p in ct["points"] if p["kind"] == ("email" if b.channel == "email" else "phone")), None)
        if not to:
            raise Problem(422, f"This contact has no {'email' if b.channel == 'email' else 'phone number'}")
        tpl = await t.get("message_templates", b.template_id) if b.template_id else None
        if tpl and (tpl["channel"] != b.channel or not tpl["approved_at"]):
            raise Problem(409, "That template is not approved for this channel")
        if b.channel == "whatsapp" and not tpl:
            raise Problem(422, "Choose an approved WhatsApp template")
        if not tpl and not b.body.strip():
            raise Problem(422, "Write a message")
        w = await t.one("select name from workspaces where id=vos_ws()")
        v = {"name": ct["full_name"] or "there", "city": ct["city"] or "", "company": w and w["name"], "property": "your property search", "time": ""}
        text = tpl["body"] if tpl else b.body
        if tpl and "time" in fields(text):
            raise Problem(422, "That template is for a booked visit and is sent by itself")
        m = await queue(t, b.channel, to, render(text, v), subject=render((tpl or {}).get("subject") or b.subject or "", v) or None, contact_id=b.contact_id, template={"name": tpl["provider_template"], "language": tpl["language"], "values": [str(v[k]) for k in fields(text)]} if tpl and b.channel == "whatsapp" else None)
        await c.audit(t, "messages.send", "contacts", b.contact_id, channel=b.channel)
        return m or {}


@router.post("/contacts/{id}/files")
async def upload(id: uuid.UUID, file: UploadFile, c: WS) -> dict[str, Any]:
    c.need("crm.write")
    data = await file.read()
    storage.check_upload(file.filename or "", data, {"pdf", "docx", "xlsx", "csv", "txt", "png", "jpg", "jpeg"})
    async with c.tx() as t:
        await fetch(t, c, "contacts", id)
        f = await storage.save(t, file.filename or "file", data, file.content_type or "application/octet-stream", "contact", c.user["id"])
        await t.insert("attachments", contact_id=id, file_id=f["id"])
        await service.activity(t, id, "file.added", f"File added: {f['name']}", c.actor)
    return f


@router.get("/files/{id}")
async def download(id: uuid.UUID, c: WS) -> Response:
    async with c.tx() as t:
        f = await t.get("files", id)
        if not f:
            raise Problem(404, "File not found")
        need = {"contact": "crm.read", "knowledge": "knowledge.read", "recording": "calls.manage", "import": "crm.all", "media": "inventory.read"}.get(f["purpose"], "settings.manage")
        c.need(need)
        if f["purpose"] == "contact":
            await fetch(t, c, "contacts", await t.val("select contact_id from attachments where file_id=%(i)s", i=id))
        await c.audit(t, "file.download", "files", id)
    from urllib.parse import quote
    return Response(await storage.read(f), media_type="audio/wav" if f["purpose"] == "recording" else "application/octet-stream", headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(f['name'])}", "X-Content-Type-Options": "nosniff"})


# ---------------------------------------------------------------- imports
Importer = Any  # async (t, row, ctx) -> (entity_id, created)
IMPORTERS: dict[str, tuple[list[str], list[str], Importer]] = {}


async def _import_contact(t: Tx, r: dict[str, str], actor: str) -> tuple[Any, bool]:
    ph, em = service.phone(r.get("phone")), service.email(r.get("email"))
    if r.get("phone") and not ph:
        raise Problem(422, f"Phone number not valid: {r['phone'][:4]}…")
    if not (ph or em):
        raise Problem(422, "Needs a phone number or an email")
    ct, created = await service.find_or_create(t, name=r.get("full_name", ""), phone_=ph, email_=em, actor=actor, company=r.get("company"), city=r.get("city"), language=r.get("language"))
    await service.capture_lead(t, ct, "manual", actor=actor)
    return ct["id"], created


IMPORTERS["contacts"] = (["full_name", "phone", "email", "company", "city", "language"], [], _import_contact)
ALIASES = {"name": "full_name", "mobile": "phone", "phone_number": "phone", "mobile_number": "phone", "e_mail": "email"}


def parse_table(name: str, data: bytes) -> list[dict[str, str]]:
    ext = storage.check_upload(name, data, {"csv", "xlsx"})
    if ext == "csv":
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = data.decode("cp1252")
        rows = [list(map(str.strip, r)) for r in csv.reader(io.StringIO(text))]
    else:
        import openpyxl
        wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        rows = [["" if v is None else str(v).strip() for v in r] for r in wb.worksheets[0].iter_rows(values_only=True)]
    rows = [r for r in rows if any(r)]
    if len(rows) < 2:
        raise Problem(422, "The file needs a heading row and at least one record")
    if len(rows) > 20001:
        raise Problem(413, "Import up to 20,000 rows at a time")
    return [dict(zip(rows[0], r, strict=False)) for r in rows[1:]]


@router.post("/imports/{kind}")
async def import_preview(kind: str, file: UploadFile, c: WS) -> dict[str, Any]:
    c.need("crm.all")
    c.need("crm.write" if kind == "contacts" else "inventory.write")
    if kind not in IMPORTERS:
        raise Problem(404, "Nothing to import here")
    rows = parse_table(file.filename or "", await file.read())
    fields = IMPORTERS[kind][0]
    norm = {h: h.lower().strip().replace(" ", "_").replace("-", "_") for h in rows[0]}
    mapping = {h: (n if n in fields else ALIASES.get(n) if ALIASES.get(n) in fields else None) for h, n in norm.items()}
    async with c.tx() as t:
        imp = await t.insert("imports", kind=kind, file_name=(file.filename or "")[:200], mapping=mapping, total=len(rows), created_by=c.user["id"])
        assert imp
        async with t.conn.cursor() as cur:
            from psycopg.types.json import Jsonb
            await cur.executemany("insert into import_rows (workspace_id,import_id,row_number,data) values (%s,%s,%s,%s)", [(t.ws, imp["id"], i + 2, Jsonb(r)) for i, r in enumerate(rows)])
    return {**imp, "fields": fields, "required": IMPORTERS[kind][1], "sample": rows[:5]}


class CommitIn(BaseModel):
    mapping: dict[str, str | None]


@router.post("/imports/{id}/commit")
async def import_commit(id: uuid.UUID, b: CommitIn, c: WS) -> dict[str, Any]:
    c.need("crm.all")
    async with c.tx() as t:
        imp = await t.get("imports", id, lock=True)
        if not imp or imp["status"] != "previewed":
            raise Problem(409, "This import has already run")
        c.need("crm.write" if imp["kind"] == "contacts" else "inventory.write")
        used = [v for v in b.mapping.values() if v]
        if set(used) - set(IMPORTERS[imp["kind"]][0]) or len(used) != len(set(used)):
            raise Problem(422, "Each column must map to a different field")
        if miss := set(IMPORTERS[imp["kind"]][1]) - set(used):
            raise Problem(422, f"Map these columns first: {', '.join(sorted(miss))}")
        await t.update("imports", id, status="running", mapping=b.mapping)
        await jobs.enqueue(t, "import.run", {"id": str(id), "actor": c.actor}, key=f"import:{id}")
        await c.audit(t, "import.run", "imports", id, kind=imp["kind"], rows=imp["total"])
    return {"ok": True}


@jobs.job("import.run")
async def run_import(ws: Any, p: dict[str, Any]) -> None:
    async with tx(ws) as t:
        imp = await t.get("imports", p["id"])
        REGION.set(await t.val("select country from workspaces where id=vos_ws()"))
    assert imp
    fn = IMPORTERS[imp["kind"]][2]
    while True:
        async with tx(ws) as t:  # small batches: a restart continues with the rows still pending
            rows = await t.all("select * from import_rows where import_id=%(i)s and status='pending' order by row_number limit 100", i=imp["id"])
            if not rows:
                await t.run("update imports i set status='done', created_n=x.c, matched_n=x.m, failed_n=x.f from (select count(*) filter (where status='created') c, count(*) filter (where status='matched') m, count(*) filter (where status='failed') f from import_rows where import_id=%(i)s) x where i.id=%(i)s", i=imp["id"])
                return
            for r in rows:
                data = {imp["mapping"][h]: v for h, v in r["data"].items() if imp["mapping"].get(h) and v != ""}
                try:
                    async with t.savepoint():
                        eid, created = await fn(t, data, p["actor"])
                    await t.update("import_rows", r["id"], status="created" if created else "matched", entity_id=eid)
                except Exception as exc:
                    msg = exc.message if isinstance(exc, Problem) else "A value on this row is not valid"
                    await t.update("import_rows", r["id"], status="failed", error=msg[:300])


# ---------------------------------------------------------------- notifications, privacy
@router.get("/notifications")
async def notifications(c: WS) -> dict[str, Any]:
    async with c.tx() as t:
        rows = await t.all("select * from notifications where membership_id=%(m)s or (membership_id is null and %(a)s) order by created_at desc limit 50", m=c.membership_id, a=c.sees_all)
    return {"items": rows, "unread": sum(r["read_at"] is None for r in rows)}


@router.post("/notifications/read")
async def read_all(c: WS) -> dict[str, Any]:
    async with c.tx() as t:
        await t.run("update notifications set read_at=now() where read_at is null and (membership_id=%(m)s or (membership_id is null and %(a)s))", m=c.membership_id, a=c.sees_all)
    return {"ok": True}


@router.get("/contacts/{id}/data")
async def subject_access(id: uuid.UUID, c: WS) -> dict[str, Any]:
    """Everything held about a person, for a data-access request."""
    c.need("privacy.manage")
    p = await profile(id, c)
    async with c.tx() as t:
        p["turns"] = await t.all("select t.conversation_id,t.turn_no,t.role,t.text,t.created_at from turns t join conversations v on v.id=t.conversation_id where v.contact_id=%(i)s order by t.created_at", i=id)
        p["calls"] = await t.all("select started_at,direction,from_number,to_number,duration_seconds from calls where contact_id=%(i)s", i=id)
        await c.audit(t, "privacy.export", "contacts", id)
    return p


@router.post("/contacts/{id}/erase")
async def erase(id: uuid.UUID, c: WS) -> dict[str, Any]:
    c.need("privacy.manage")
    async with c.tx() as t:
        await fetch(t, c, "contacts", id)
        r = await t.insert("deletion_requests", contact_id=id, requested_by=c.actor)
        assert r
        await jobs.enqueue(t, "privacy.erase", {"id": str(r["id"])}, key=f"erase:{r['id']}")
        await c.audit(t, "privacy.erase", "contacts", id)
    return r


@jobs.job("privacy.erase")
async def run_erase(ws: Any, p: dict[str, Any]) -> None:
    async with tx(ws) as t:
        r = await t.get("deletion_requests", p["id"], lock=True)
        if not r or r["status"] == "done":
            return
        cid, rep = r["contact_id"], {}
        merged = [cid, *[x["id"] for x in await t.all("select id from contacts where merged_into_id=%(c)s", c=cid)]]
        for f in await t.all("select file_id from attachments where contact_id=any(%(c)s::uuid[]) union select r.file_id from recordings r join calls k on k.id=r.call_id where k.contact_id=any(%(c)s::uuid[]) and r.file_id is not null", c=tuple_uuid(merged)):
            await storage.remove(t, f["file_id"])
            rep["files"] = rep.get("files", 0) + 1
        points = await t.all("select point_id from contact_point_links where contact_id=any(%(c)s::uuid[])", c=tuple_uuid(merged))
        rep["conversations"] = await t.run("delete from conversations where contact_id=any(%(c)s::uuid[])", c=tuple_uuid(merged))
        rep["calls"] = await t.run("update calls set from_number=null, to_number=null, contact_id=null where contact_id=any(%(c)s::uuid[])", c=tuple_uuid(merged))
        await t.run("select app_erase_deferred(vos_ws(), %(c)s::uuid[])", c=tuple_uuid(merged))
        rep["contacts"] = await t.run("delete from contacts where id=any(%(c)s::uuid[])", c=tuple_uuid(merged))
        for x in points:  # a shared number stays for the other person
            await t.run("delete from contact_points where id=%(p)s and not exists (select 1 from contact_point_links where point_id=%(p)s)", p=x["point_id"])
        await t.update("deletion_requests", p["id"], status="done", contact_id=None, completed_at=datetime.now(UTC), report=rep)


def tuple_uuid(ids: list[Any]) -> str:
    return "{" + ",".join(str(i) for i in ids) + "}"


reg("deletion-requests", "deletion_requests", "privacy.manage", None, "")
