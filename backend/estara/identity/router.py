"""Workspaces, members, roles, teams, invitations, audit, support access, platform administration."""
from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from fastapi import APIRouter
from pydantic import BaseModel, EmailStr, Field

from ..crm import rules
from ..platform import events, security
from ..platform.config import settings
from ..platform.db import tx
from ..platform.errors import Problem
from ..platform.region import COUNTRIES
from ..platform.web import ALL_PERMISSIONS, ROLES, WS, Ctx, Me

router = APIRouter(prefix="/v1", tags=["workspace"])


class WorkspaceIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    country: Literal["IN", "US", "AE", "GB", "AU"] = "IN"
    timezone: str = ""
    currency: str = Field("", pattern="^([A-Z]{3})?$")


@router.post("/workspaces")
async def create_workspace(b: WorkspaceIn, c: Me) -> dict[str, Any]:
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
    _, zone, cur = COUNTRIES[b.country]
    b.timezone, b.currency = b.timezone or zone, b.currency or cur
    try:
        ZoneInfo(b.timezone)
    except (ZoneInfoNotFoundError, ValueError):
        raise Problem(422, "Unknown time zone") from None
    async with tx() as t:
        if settings().deployment_mode == "dedicated" and not c.user["is_platform_admin"] and await t.all("select app_workspaces_active()"):
            raise Problem(403, "This is a dedicated installation: ask its administrator for a workspace")
        slug = re.sub(r"[^a-z0-9]+", "-", b.name.lower()).strip("-")[:40] or "workspace"
        ws = await t.val("select app_create_estara_workspace(%(u)s,%(n)s,%(s)s,%(k)s,%(i)s,%(z)s,%(c)s,false)", u=c.user["id"], n=b.name, s=f"{slug}-{uuid.uuid4().hex[:6]}",
                         k=security.new_data_key(), i=b.country, z=b.timezone, c=b.currency)
    async with tx(ws) as t:
        await events.setup_workspace(t)
    return {"id": ws}


EDITABLE = {"visit_hours", "retention", "company", "compliance", "follow_up"}


class WorkspacePatch(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=120)
    settings: dict[str, Any] | None = None


@router.get("/workspace")
async def workspace(c: WS) -> dict[str, Any]:
    async with c.tx() as t:
        w = await t.one("select id,name,slug,country,is_demo,timezone,currency,settings,created_at from workspaces where id=vos_ws()")
    return {**(w or {}), "role": c.role, "membership_id": c.membership_id, "permissions": sorted(c.perms), "mode": settings().deployment_mode}


@router.patch("/workspace")
async def patch_workspace(b: WorkspacePatch, c: WS) -> dict[str, Any]:
    c.need("settings.manage")
    if b.settings and (bad := set(b.settings) - EDITABLE):
        raise Problem(422, f"Unknown settings: {', '.join(sorted(bad))}")
    if b.settings:
        rules.check(b.settings)
    async with c.tx() as t:
        await t.run("update workspaces set name=coalesce(%(n)s,name), settings = settings || %(s)s, updated_at=now() where id=vos_ws()", n=b.name, s=b.settings or {})
        await c.audit(t, "workspace.update", settings=sorted(b.settings or {}))
    return {"ok": True}


@router.get("/roles")
async def roles(c: WS) -> dict[str, Any]:
    async with c.tx() as t:
        custom = await t.all("select id,key,label,permissions from roles order by label")
    return {"builtin": {k: sorted(v) for k, v in ROLES.items()}, "custom": custom, "permissions": ALL_PERMISSIONS}


class RoleIn(BaseModel):
    key: str = Field(pattern="^[a-z][a-z0-9_]{2,30}$")
    label: str = Field(min_length=1, max_length=60)
    permissions: list[str]


@router.post("/roles")
async def save_role(b: RoleIn, c: WS) -> dict[str, Any]:
    c.need("members.manage")
    if b.key in ROLES or b.key == "support":
        raise Problem(409, "That name belongs to a built-in role")
    if not set(b.permissions) <= c.perms:
        raise Problem(403, "You cannot grant a permission you do not have")
    async with c.tx() as t:
        r = await t.insert("roles", "(workspace_id,key) do update set label=excluded.label, permissions=excluded.permissions", **b.model_dump())
        await c.audit(t, "role.save", "role", b.key, permissions=b.permissions)
    return r or {}


@router.get("/members")
async def members(c: WS) -> list[dict[str, Any]]:
    async with c.tx() as t:
        return await t.all("select m.id, m.role, m.active, u.email, u.full_name, u.last_login_at from memberships m join users u on u.id=m.user_id order by u.full_name")


async def _role_ok(t: Any, c: Ctx, role: str) -> None:
    perms = ROLES.get(role) or await t.val("select permissions from roles where key=%(k)s", k=role)
    if perms is None:
        raise Problem(422, "Unknown role")
    if not set(perms) <= c.perms:
        raise Problem(403, "You cannot give someone more access than you have")


class MemberPatch(BaseModel):
    role: str | None = None
    active: bool | None = None


@router.patch("/members/{id}")
async def patch_member(id: uuid.UUID, b: MemberPatch, c: WS) -> dict[str, Any]:
    c.need("members.manage")
    async with c.tx() as t:
        await t.all("select id from memberships where role='owner' and active for update")
        m = await t.get("memberships", id)
        if not m:
            raise Problem(404, "Member not found")
        await _role_ok(t, c, m["role"])
        if b.role:
            await _role_ok(t, c, b.role)
        losing = m["role"] == "owner" and (b.active is False or (b.role and b.role != "owner"))
        if losing and await t.val("select count(*) from memberships where role='owner' and active") <= 1:
            raise Problem(409, "A workspace needs at least one owner")
        r = await t.update("memberships", id, **b.model_dump(exclude_none=True)) if b.model_dump(exclude_none=True) else m
        await c.audit(t, "member.update", "membership", id, **b.model_dump(exclude_none=True))
    return r or {}


class InviteIn(BaseModel):
    email: EmailStr
    role: str = "agent"


@router.post("/invitations")
async def invite(b: InviteIn, c: WS) -> dict[str, Any]:
    c.need("members.manage")
    tok = security.token()
    async with c.tx() as t:
        await _role_ok(t, c, b.role)
        await t.insert("invitations", email=b.email.lower(), role=b.role, token_hash=security.sha(tok), expires_at=datetime.now(UTC) + timedelta(days=7), invited_by=c.user["id"])
        await c.audit(t, "member.invite", "invitation", role=b.role)
        name = await t.val("select name from workspaces where id=vos_ws()")
        url = f"{settings().public_web_url}/invite?token={tok}"
        from ..crm.messaging import queue
        await queue(t, "email", b.email, f"{c.user['full_name'] or c.actor} invited you to {name} on ESTARA.\n\nJoin: {url}\n\nThe link works for 7 days.", subject=f"Join {name} on ESTARA", service=True)
    return {"url": url, "note": "Share this link if no email provider is connected."}


@router.get("/invitations")
async def invitations(c: WS) -> list[dict[str, Any]]:
    c.need("members.manage")
    async with c.tx() as t:
        return await t.all("select id,email,role,expires_at,accepted_at from invitations order by created_at desc limit 100")


class Accept(BaseModel):
    token: str


@router.post("/invitations/accept")
async def accept(b: Accept, c: Me) -> dict[str, Any]:
    async with tx() as t:
        i = await t.one("select * from app_invitation(%(h)s)", h=security.sha(b.token))
    if not i:
        raise Problem(404, "This invitation has expired or was already used")
    if i["email"] != c.user["email"]:
        raise Problem(403, f"This invitation is for {i['email']}. Sign in with that email.")
    async with tx(i["workspace_id"]) as t:
        if not await t.run("update invitations set accepted_at=now() where id=%(i)s and accepted_at is null", i=i["id"]):
            raise Problem(409, "This invitation was already used")
        await t.insert("memberships", "(workspace_id,user_id) do update set role=excluded.role, active=true", user_id=c.user["id"], role=i["role"])
        await c.audit(t, "member.join")
    return {"workspace_id": i["workspace_id"]}


@router.get("/teams")
async def teams(c: WS) -> list[dict[str, Any]]:
    async with c.tx() as t:
        return await t.all("select t.id,t.name,coalesce(jsonb_agg(tm.membership_id) filter (where tm.id is not null),'[]') members from teams t left join team_members tm on tm.team_id=t.id group by t.id order by t.name")


class TeamIn(BaseModel):
    id: uuid.UUID | None = None
    name: str = Field(min_length=1, max_length=80)
    members: list[uuid.UUID] = []


@router.post("/teams")
async def save_team(b: TeamIn, c: WS) -> dict[str, Any]:
    c.need("members.manage")
    async with c.tx() as t:
        row = await t.update("teams", b.id, name=b.name) if b.id else await t.insert("teams", name=b.name)
        if not row:
            raise Problem(404, "Team not found")
        await t.run("delete from team_members where team_id=%(i)s", i=row["id"])
        for m in set(b.members):
            await t.insert("team_members", team_id=row["id"], membership_id=m)
        await c.audit(t, "team.save", "team", row["id"])
    return row


@router.get("/audit")
async def audit_log(c: WS, action: str = "", before: datetime | None = None, limit: int = 100) -> list[dict[str, Any]]:
    c.need("audit.read")
    async with c.tx() as t:
        return await t.all("select created_at,actor,action,entity,entity_id,detail,ip from audit_log where (%(a)s='' or action like %(a)s||'%%') and (%(b)s::timestamptz is null or created_at<%(b)s) order by created_at desc limit %(n)s", a=action, b=before, n=min(limit, 500))


class SupportIn(BaseModel):
    email: EmailStr
    reason: str = Field(min_length=10, max_length=300)
    hours: int = Field(4, ge=1, le=72)


@router.post("/support-access")
async def grant_support(b: SupportIn, c: WS) -> dict[str, Any]:
    """The workspace, not the platform, opens the door: read-only, time-limited and logged."""
    c.need("settings.manage")
    async with c.tx() as t:
        u = await t.one("select id,is_platform_admin,email from app_user_by_email(%(e)s)", e=b.email)
        # In Supabase mode, only an explicit persisted platform-admin flag is
        # sufficient here: allowlist membership alone does not prove the target
        # account's trusted email-confirmation state. Local auth has no separate
        # email-confirmation provider, so its password-authenticated allowlisted
        # account remains a valid support account.
        admins = {e.strip().lower() for e in settings().platform_admin_emails.split(",") if e.strip()}
        local_allowlisted = settings().auth_provider == "local" and b.email.strip().lower() in admins
        if not u or not (u["is_platform_admin"] or local_allowlisted):
            raise Problem(404, "That is not a platform support account")
        await t.insert("support_access", admin_user_id=u["id"], reason=b.reason, expires_at=datetime.now(UTC) + timedelta(hours=b.hours))
        await c.audit(t, "support.grant", reason=b.reason, hours=b.hours)
    return {"ok": True}


def _platform(c: Ctx) -> None:
    if not c.user["is_platform_admin"]:
        raise Problem(403, "Platform administrators only")


@router.get("/platform/workspaces")
async def platform_workspaces(c: Me) -> list[dict[str, Any]]:
    _platform(c)
    async with tx() as t:
        return [{k: v for k, v in r.items() if k not in ("industry", "usage_30d")} for r in await t.all("select * from app_platform_workspaces()")]


class StatusIn(BaseModel):
    status: Literal["active", "suspended", "closed"]


@router.patch("/platform/workspaces/{id}")
async def platform_status(id: uuid.UUID, b: StatusIn, c: Me) -> dict[str, Any]:
    _platform(c)
    async with tx(id) as t:
        await t.run("select app_set_workspace_status(%(i)s,%(s)s)", i=id, s=b.status)
        await c.audit(t, "platform.workspace_status", status=b.status)
    return {"ok": True}
