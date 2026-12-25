"""Request plumbing: who is calling, in which workspace, with which permissions."""
from __future__ import annotations

import hmac
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Annotated, Any

from fastapi import Depends, Header, Request

from . import audit
from .config import settings
from .db import Tx, tx
from .errors import Problem
from .region import REGION

READ = ["crm.read", "calls.read", "knowledge.read", "inventory.read", "analytics.read", "agents.read"]
AGENT = [*READ, "crm.write", "meetings.confirm"]
MANAGER = [*AGENT, "crm.all", "crm.delete", "knowledge.write", "knowledge.verify", "inventory.write", "agents.write", "calls.manage", "team.read", "export"]
ADMIN = [*MANAGER, "members.manage", "integrations.manage", "llm.manage", "settings.manage", "audit.read", "privacy.manage"]
OWNER = [*ADMIN, "workspace.close"]
ROLES = {"owner": OWNER, "admin": ADMIN, "manager": MANAGER, "agent": AGENT, "viewer": [*READ, "crm.all"]}
ALL_PERMISSIONS = sorted(set(OWNER))


@dataclass
class Ctx:
    user: dict[str, Any]
    ws: uuid.UUID | None = None
    membership_id: uuid.UUID | None = None
    role: str = ""
    perms: set[str] = field(default_factory=set)
    ip: str = ""

    @property
    def actor(self) -> str:
        return self.user["email"]

    @property
    def sees_all(self) -> bool:
        return "crm.all" in self.perms

    def need(self, perm: str) -> None:
        if perm not in self.perms:
            raise Problem(403, "Your role cannot do this")

    @asynccontextmanager
    async def tx(self) -> AsyncIterator[Tx]:
        async with tx(self.ws, self.user["id"]) as t:
            yield t

    async def audit(self, t: Tx, action: str, entity: str | None = None, entity_id: Any = None, **d: Any) -> None:
        await audit.record(t, self.actor, action, entity, entity_id, actor_id=self.user["id"], ip=self.ip, **d)


def client_ip(request: Request) -> str:
    """The address our own proxy saw. Entries a caller adds to the header are further left: ignored."""
    secret = settings().web_proxy_secret.get_secret_value()
    if secret and hmac.compare_digest(request.headers.get("x-proxy-secret", ""), secret):
        return request.headers.get("x-client-ip", "")[:64] or "unknown"
    hops = [h.strip() for h in request.headers.get("x-forwarded-for", "").split(",") if h.strip()]
    n = settings().trusted_proxy_hops
    return hops[-n] if n and len(hops) >= n else (request.client.host if request.client else "unknown")


async def limit(bucket: str, n: int, window: int) -> None:
    async with tx() as t:
        if await t.val("select app_rate_hit(%(b)s, %(w)s)", b=bucket[:200], w=window) > n:
            raise Problem(429, "Too many requests. Please wait a moment and try again.")


async def signed_in(request: Request, authorization: Annotated[str, Header()] = "") -> Ctx:
    from ..identity.auth import verify
    if not authorization.lower().startswith("bearer "):
        raise Problem(401, "Sign in first")
    return Ctx(await verify(authorization[7:]), ip=client_ip(request))


async def in_workspace(c: Annotated[Ctx, Depends(signed_in)], x_workspace_id: Annotated[uuid.UUID | None, Header()] = None) -> Ctx:
    if x_workspace_id is None:
        raise Problem(400, "Choose a workspace")
    async with tx(x_workspace_id) as t:
        m = await t.one("select m.id, m.role, r.permissions, w.country from memberships m join workspaces w on w.id=m.workspace_id and w.status='active'"
                        " left join roles r on r.key=m.role where m.user_id=%(u)s and m.active", u=c.user["id"])
        if not m and c.user["is_platform_admin"]:
            g = await t.one("select reason from support_access where admin_user_id=%(u)s and expires_at>now() and revoked_at is null", u=c.user["id"])
            if g:
                await audit.record(t, c.actor, "support.access", actor_id=c.user["id"], ip=c.ip, reason=g["reason"])
                c.ws, c.role, c.perms = x_workspace_id, "support", {*READ, "crm.all", "audit.read"}
                return c
    if not m:
        raise Problem(403, "You are not a member of this workspace")
    c.ws, c.membership_id, c.role = x_workspace_id, m["id"], m["role"]
    REGION.set(m["country"])
    c.perms = set(ROLES.get(m["role"]) or m["permissions"] or [])
    if settings().require_mfa_for_admins and {"members.manage"} & c.perms and not c.user.get("mfa"):
        raise Problem(403, "Set up two-step sign-in to use an administrator role", code="mfa_required")
    return c


WS = Annotated[Ctx, Depends(in_workspace)]
Me = Annotated[Ctx, Depends(signed_in)]
