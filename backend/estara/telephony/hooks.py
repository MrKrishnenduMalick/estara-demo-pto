"""Addresses the telephony providers call. Each integration has its own secret address; providers that sign
their requests are also checked by signature."""
from __future__ import annotations

import json
import logging
import uuid
from typing import Any
from urllib.parse import parse_qsl

from fastapi import APIRouter, Request, Response

from ..agents.runtime import ensure_contact
from ..crm import service as crm
from ..platform.config import settings
from ..platform.db import tx
from ..platform.errors import Problem
from ..platform.web import limit
from . import service
from .providers import PROVIDERS, Provider

log = logging.getLogger("estara.hooks")
router = APIRouter(prefix="/hooks", tags=["telephony"])


async def _open(token: str, request: Request) -> tuple[Any, dict[str, Any], Provider, dict[str, Any]]:
    async with tx() as t:
        r = await t.one("select * from app_integration(%(t)s)", t=token)
    if not r or r["provider"] not in PROVIDERS:
        raise Problem(404, "Not found")
    await limit(f"hook:{r['id']}", 1200, 60)
    body = await request.body()
    if len(body) > 200_000:
        raise Problem(413, "Too large")
    if "json" in request.headers.get("content-type", "") or body[:1] == b"{":
        try:
            params = json.loads(body)
        except ValueError:
            raise Problem(400, "Not valid JSON") from None
        form = {}
    else:
        form = params = dict(parse_qsl(body.decode("utf-8", "replace"), keep_blank_values=True))
    async with tx(r["workspace_id"]) as t:
        p, i = await service.adapter(t, r["id"])
    # The address the provider called, not the one behind our proxy.
    url = settings().public_voice_url + request.url.path + (f"?{request.url.query}" if request.url.query else "")
    if not p.verify(url, {k.lower(): v for k, v in request.headers.items()}, form, body):
        log.warning("bad signature from %s", r["provider"])
        raise Problem(403, "Signature check failed")
    return r["workspace_id"], i, p, {**{k: v for k, v in request.query_params.items() if k not in ("call", "h")}, **params}


@router.api_route("/{token}/answer", methods=["GET", "POST"])
async def answer(token: str, request: Request) -> Response:
    ws, i, p, d = await _open(token, request)
    e = p.event(d)
    if not e.call_id:
        raise Problem(422, "No call id")
    return Response(await service.answer(ws, i, e), media_type=p.media)


@router.api_route("/{token}/status", methods=["GET", "POST"])
async def status(token: str, request: Request) -> dict[str, Any]:
    ws, i, p, d = await _open(token, request)
    await service.on_event(ws, i, p.event(d))
    return {"ok": True}


@router.api_route("/{token}/transfer", methods=["GET", "POST"])
async def transfer(token: str, request: Request, call: uuid.UUID | None = None, h: uuid.UUID | None = None) -> Response:
    """Asked by the provider once we moved the call here: ring the colleague."""
    ws, i, p, d = await _open(token, request)
    async with tx(ws) as t:
        c = await t.get("calls", call) if call else await t.one("select * from calls where provider=%(p)s and external_call_id=%(e)s", p=i["provider"], e=p.event(d).call_id)
        if not c:
            raise Problem(404, "Call not found")
        to = await t.val("select transfer_number from agents where id=%(a)s", a=c["agent_id"])
        ho = await t.get("handovers", h) if h else await t.one("select * from handovers where conversation_id=%(c)s order by created_at desc limit 1", c=c["conversation_id"])
        if not to or (p.name == "exotel" and c["status"] != "transferring"):
            return Response(p.reject(), media_type=p.media)
        if ho:
            await t.update("handovers", ho["id"], status="transferring")
        await t.update("calls", c["id"], status="transferring")
        cid = c["to_number"]
    return Response(p.bridge(to, cid or "", service.hook(i, "bridged", call=c["id"], **({"h": ho["id"]} if ho else {}))), media_type=p.media)


@router.api_route("/{token}/bridged", methods=["GET", "POST"])
async def bridged(token: str, request: Request, call: uuid.UUID, h: uuid.UUID | None = None) -> Response:
    """The colleague answered, or did not. If not, the caller goes back to the agent, never to silence."""
    ws, i, p, d = await _open(token, request)
    ok = p.bridged(d)
    async with tx(ws) as t:
        c = await t.get("calls", call, lock=True)
        if not c:
            raise Problem(404, "Call not found")
        ho = await t.get("handovers", h) if h else None
        if ok:
            if ho:
                await t.update("handovers", ho["id"], status="connected")
            return Response(p.reject(), media_type=p.media)
        if ho:
            task = await t.insert("tasks", contact_id=c["contact_id"], title=f"Call back: {ho['reason']}"[:200], kind="handover", created_by="phone", assignee_id=ho["assignee_id"])
            await t.update("handovers", ho["id"], status="failed", task_id=task["id"] if task else None)
            await crm.notify(t, "handover", "Nobody answered a transfer", ho["reason"], f"/handovers?id={ho['id']}", ho["assignee_id"])
        conv = await t.get("conversations", c["conversation_id"]) if c["conversation_id"] else None
        if not conv:  # passed straight to a colleague because every line was busy, and nobody picked up
            await service.finish(t, {**c, "status": "in_progress"}, "failed", None, "all lines busy")
            return Response(p.goodbye(service.BUSY_TEXT), media_type=p.media)
        if conv["status"] != "active":
            return Response(p.reject(), media_type=p.media)
        await ensure_contact(t, conv)
        c = await t.update("calls", c["id"], status="in_progress", hold_count=0) or c
        return Response(await service.connect(t, p, i, c), media_type=p.media)


@router.api_route("/{token}/hold", methods=["GET", "POST"])
async def hold(token: str, request: Request, call: uuid.UUID) -> Response:
    """The carrier asks again for a caller who is waiting for a free line."""
    ws, i, p, _ = await _open(token, request)
    async with tx(ws) as t:
        c = await t.get("calls", call, lock=True)
        if not c:
            raise Problem(404, "Call not found")
        return Response(await service.resume(t, p, i, c), media_type=p.media)


@router.api_route("/{token}/sorry", methods=["GET", "POST"])
async def sorry(token: str, request: Request) -> Response:
    """Our speech service failed: the carrier's own voice says so before the call ends."""
    _ws, _i, p, _ = await _open(token, request)
    return Response(p.goodbye(service.SORRY_TEXT), media_type=p.media)
