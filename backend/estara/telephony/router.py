from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter

from ..crm import service as crm
from ..platform import security
from ..platform.crud import REG, VISIBLE_CONTACT, fetch, register
from ..platform.db import Tx
from ..platform.errors import Problem
from ..platform.web import WS, Ctx
from . import service

router = APIRouter(prefix="/v1", tags=["calls"])
register("phone-numbers", "phone_numbers", "calls.read", "integrations.manage", "number integration_id agent_id label active", required="number integration_id", order="number", delete="integrations.manage", select="(select name from agents a where a.id=phone_numbers.agent_id) agent, (select provider from integrations i where i.id=phone_numbers.integration_id) provider")
register("routing-rules", "routing_rules", "calls.read", "integrations.manage", "phone_number_id position days from_time to_time action agent_id transfer_number", required="phone_number_id action", filters="phone_number_id", order="position", delete="integrations.manage")
register("calls", "calls", "calls.read", None, "", filters="status direction agent_id contact_id provider", scope="{t}.contact_id is null or " + VISIBLE_CONTACT, order="started_at desc", hide="stream_token_hash cost",
         select="(select full_name from contacts c where c.id=calls.contact_id) contact_name, (select name from agents a where a.id=calls.agent_id) agent, (select summary from conversations v where v.id=calls.conversation_id) summary, (select jsonb_build_object('status',r.status,'file_id',r.file_id,'seconds',r.seconds) from recordings r where r.call_id=calls.id) recording")


async def _number(t: Tx, c: Ctx, b: dict[str, Any], old: dict[str, Any] | None) -> None:
    if "number" in b:
        b["number"] = crm.phone(b["number"])
        if not b["number"]:
            raise Problem(422, "Write the number with its country code, e.g. +91…")


async def _rule(t: Tx, c: Ctx, b: dict[str, Any], old: dict[str, Any] | None) -> None:
    x = {**(old or {}), **b}
    if (x["action"] == "agent" and not x.get("agent_id")) or (x["action"] == "transfer" and not x.get("transfer_number")):
        raise Problem(422, "Choose where the call goes")
    if b.get("transfer_number"):
        b["transfer_number"] = crm.phone(b["transfer_number"]) or None
        if not b["transfer_number"]:
            raise Problem(422, "The transfer number is not valid")


REG["phone-numbers"].before_write = _number
REG["routing-rules"].before_write = _rule


@router.get("/calls/{id}/events")
async def events(id: uuid.UUID, c: WS) -> list[dict[str, Any]]:
    c.need("calls.read")
    async with c.tx() as t:
        await fetch(t, c, "calls", id)
        return await t.all("select kind, payload, created_at from call_events where call_id=%(i)s order by created_at", i=id)


@router.post("/agents/{id}/web-call")
async def web_call(id: uuid.UUID, c: WS) -> dict[str, Any]:
    """Talk to the agent from the browser: the same speech, models and tools as a phone call."""
    c.need("agents.write")
    async with c.tx() as t:
        a = await t.get("agents", id)
        if not a or not a["active"]:
            raise Problem(404, "This agent is not active")
        for p in ("deepgram", "rumik"):
            if not await t.one("select 1 x from integrations where provider=%(p)s and status<>'disabled'", p=p):
                raise Problem(409, f"Connect {p.title()} first")
        k = await t.insert("calls", provider="web", external_call_id=str(uuid.uuid4()), agent_id=id, direction="inbound", status="created")
        assert k
        if not await service.admit(t, k["id"]):
            raise Problem(409, "Every voice line is in use. Try again when a call has ended.")
        tok = security.token(24)
        await t.update("calls", k["id"], stream_token_hash=security.sha(tok))
    return {"url": service.ws_url(tok), "call_id": k["id"], "sample_rate": 16000}


@router.get("/voice-lines")
async def lines(c: WS) -> dict[str, Any]:
    """Calls speaking now, against what the speech plan allows."""
    c.need("calls.read")
    async with c.tx() as t:
        return {"in_use": await service.busy(t), "capacity": await service.capacity(t), "waiting": await t.val("select count(*) from calls where ended_at is null and admitted_at is null and hold_count>0 and updated_at>now()-interval '25 seconds'"),
                "set": bool(await t.one("select 1 x from integrations where provider='rumik' and status<>'disabled' and coalesce(config->>'max_concurrent','')<>''"))}
