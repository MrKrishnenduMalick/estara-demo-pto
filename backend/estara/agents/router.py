"""Agents, their versions, conversations and the text console that uses the very same agent core as calls."""
from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel, Field

from ..crm import service as crm
from ..platform.crud import VISIBLE_CONTACT, fetch, register
from ..platform.db import Tx
from ..platform.errors import Problem
from ..platform.web import WS, Ctx, limit
from . import runtime
from .prompt import LANG
from .tools import TOOLS

router = APIRouter(prefix="/v1", tags=["agents"])
FIELDS = "name persona first_message goal instructions base_language languages voice stt tools transfer_number recording_enabled max_minutes call_policy active"
NAME = "(select full_name from contacts _n where _n.id={t}.contact_id) contact_name"


async def _before(t: Tx, c: Ctx, b: dict[str, Any], old: dict[str, Any] | None) -> None:
    if bad := set(b.get("tools") or []) - set(TOOLS):
        raise Problem(422, f"Unknown tools: {', '.join(sorted(bad))}")
    if bad := set(b.get("languages") or []) - set(LANG):
        raise Problem(422, f"Unsupported languages: {', '.join(sorted(bad))}")
    if n := b.get("transfer_number"):
        b["transfer_number"] = crm.phone(n)
        if not b["transfer_number"]:
            raise Problem(422, "The transfer number is not valid")
    lo = b.get("max_minutes")
    if lo is not None and not 15 <= int(lo) <= 30:
        raise Problem(422, "The longest call is 15 to 30 minutes")
    pol = {**runtime.POLICY, **(b.get("call_policy") or (old or {}).get("call_policy") or {})}
    try:
        ok = set(pol) == set(runtime.POLICY) and 3 <= float(pol["target_minutes"]) <= 8 and 10 <= float(pol["offer_minutes"]) < float(pol["close_minutes"]) < float(lo or (old or {}).get("max_minutes") or 15)
    except (TypeError, ValueError):
        ok = False
    if not ok:
        raise Problem(422, "Call lengths: aim for 3 to 8 minutes, offer a colleague from minute 10 or later, and close after that but before the longest call")
    if old:
        b["version"] = old["version"] + 1


async def _after(t: Tx, c: Ctx, row: dict[str, Any], old: dict[str, Any] | None) -> None:
    await t.insert("agent_versions", agent_id=row["id"], version=row["version"], config={k: row[k] for k in FIELDS.split()}, actor=c.actor)


register("agents", "agents", "agents.read", "agents.write", FIELDS, required="name first_message", order="name", before_write=_before, after_write=_after)
register("agent-versions", "agent_versions", "agents.read", None, "", filters="agent_id", order="version desc")
register("conversations", "conversations", "calls.read", None, "", filters="agent_id contact_id channel status language", scope="{t}.contact_id is null or " + VISIBLE_CONTACT, select=NAME.replace("{t}", "conversations") + ", (select name from agents a where a.id=conversations.agent_id) agent_name", hide="state")
register("concerns", "concerns", "calls.read", "crm.write", "resolved", filters="contact_id conversation_id resolved topic", scope=VISIBLE_CONTACT, select=NAME.replace("{t}", "concerns"))
register("handovers", "handovers", "calls.read", "crm.write", "status assignee_id", filters="status assignee_id", scope="{t}.contact_id is null or " + VISIBLE_CONTACT, select=NAME.replace("{t}", "handovers"))
register("memory", "memory_items", "crm.read", None, "", filters="contact_id status key", scope=VISIBLE_CONTACT)


@router.get("/agent-options")
async def options(c: WS) -> dict[str, Any]:
    return {"languages": LANG, "tools": [{"name": x.name, "description": x.description, "kind": x.kind} for x in TOOLS.values()]}


class StartIn(BaseModel):
    contact_id: uuid.UUID | None = None


@router.post("/agents/{id}/conversations")
async def start(id: uuid.UUID, b: StartIn, c: WS) -> dict[str, Any]:
    c.need("agents.write")
    if b.contact_id:
        async with c.tx() as t:
            await fetch(t, c, "contacts", b.contact_id)
    conv, hello = await runtime.start(c.ws, id, "text", contact_id=b.contact_id)
    return {"id": conv["id"], "message": hello}


class SayIn(BaseModel):
    text: str = Field(min_length=1, max_length=2000)


async def collect(ws: Any, id: uuid.UUID, text: str) -> dict[str, Any]:
    out: dict[str, Any] = {"sentences": [], "control": None, "stats": None}
    async for o in runtime.turn(ws, id, text):
        if o.kind == "say":
            out["sentences"].append(o.text)
        elif o.kind == "control":
            out["control"] = o.data
        else:
            out["stats"] = o.data
    if (out["control"] or {}).get("type") == "end":
        await runtime.end(ws, id)
    return out


@router.post("/conversations/{id}/say")
async def say(id: uuid.UUID, b: SayIn, c: WS) -> dict[str, Any]:
    c.need("agents.write")
    await limit(f"say:{c.ws}", 120, 60)
    async with c.tx() as t:
        if (await fetch(t, c, "conversations", id))["channel"] != "text":
            raise Problem(409, "This is a live call")
    return await collect(c.ws, id, b.text)


@router.post("/conversations/{id}/end")
async def end(id: uuid.UUID, c: WS) -> dict[str, Any]:
    c.need("agents.write")
    async with c.tx() as t:
        await fetch(t, c, "conversations", id)
    await runtime.end(c.ws, id)
    return {"ok": True}


@router.get("/conversations/{id}/detail")
async def detail(id: uuid.UUID, c: WS) -> dict[str, Any]:
    c.need("calls.read")
    async with c.tx() as t:
        conv = await fetch(t, c, "conversations", id)
        q = {"turns": "select turn_no,role,text,language,interrupted,metrics,created_at from turns where conversation_id=%(i)s order by turn_no, role desc", "tools": "select turn_no,tool,class,arguments,status,result,error,ms from tool_executions where conversation_id=%(i)s order by created_at",
             "evidence": "select turn_no,kind,source,content,score from evidence where conversation_id=%(i)s order by created_at", "blocked": "select turn_no,sentence,claims from claim_checks where conversation_id=%(i)s and verdict='blocked' order by created_at",
             "memory": "select * from memory_items where conversation_id=%(i)s order by created_at", "concerns": "select * from concerns where conversation_id=%(i)s order by created_at", "handovers": "select * from handovers where conversation_id=%(i)s",
             "models": "select turn_no,provider,model,outcome,error_kind,first_token_ms,total_ms,tokens_in,tokens_out,purpose from llm_requests where conversation_id=%(i)s order by created_at"}
        return {"conversation": conv, **{k: await t.all(s, i=id) for k, s in q.items()}}


