"""The ten model slots: add, order, test, rotate, disable. Keys go in and never come out."""
from __future__ import annotations

import time
import uuid
from typing import Any, Literal

import httpx
from fastapi import APIRouter
from pydantic import BaseModel, Field

from ..platform import security
from ..platform.crud import register
from ..platform.errors import Problem
from ..platform.web import WS
from . import gateway

router = APIRouter(prefix="/v1/llm", tags=["llm"])
HIDE = "key_enc workspace_id price_in price_out base_url"
register("llm-requests", "llm_requests", "llm.manage", None, "", filters="slot_id outcome provider purpose")


class SlotIn(BaseModel):
    slot_no: int = Field(ge=1, le=10)
    provider: Literal["groq", "openai", "gemini"]
    label: str = Field(min_length=1, max_length=60)
    account_label: str = Field("default", min_length=1, max_length=60)
    api_key: str | None = Field(None, min_length=8, max_length=400)
    models: list[str] = Field(default_factory=list, max_length=6)
    embedding_model: str | None = None
    priority: int = Field(100, ge=0, le=1000)
    enabled: bool = True
    rpm_limit: int | None = Field(None, ge=1)
    tpm_limit: int | None = Field(None, ge=1)


def _out(s: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in s.items() if k not in HIDE.split()}


@router.get("/slots")
async def slots(c: WS) -> list[dict[str, Any]]:
    c.need("llm.manage")
    async with c.tx() as t:
        return [_out(s) for s in await t.all("select * from llm_slots order by priority, slot_no")]


@router.put("/slots")
async def save(b: SlotIn, c: WS) -> dict[str, Any]:
    c.need("llm.manage")
    if not b.models and not b.embedding_model:
        raise Problem(422, "Name at least one model")
    f = b.model_dump(exclude={"api_key"}) | {"base_url": None}
    async with c.tx() as t:
        old = await t.one("select * from llm_slots where slot_no=%(n)s", n=b.slot_no)
        if not old and not b.api_key:
            raise Problem(422, "Paste the API key")
        if old and not b.api_key and (old["provider"], old["base_url"]) != (b.provider, None):
            raise Problem(422, "Paste the key again when you change the provider")  # never send a key to a new address
        if b.api_key:
            f |= {"key_enc": await security.seal(t, b.api_key.strip()), "key_hint": security.hint(b.api_key.strip()), "health": "untested", "cooldown_until": None, "last_error": None, "consecutive_failures": 0}
        f["unavailable_models"] = {}
        s = await t.update("llm_slots", old["id"], **f) if old else await t.insert("llm_slots", **f)
        await c.audit(t, "llm.slot_save", "llm_slots", b.slot_no, provider=b.provider, key_changed=bool(b.api_key))
    assert s
    return _out(s)


@router.delete("/slots/{n}")
async def delete(n: int, c: WS) -> dict[str, Any]:
    c.need("llm.manage")
    async with c.tx() as t:
        await t.run("delete from llm_slots where slot_no=%(n)s", n=n)
        await c.audit(t, "llm.slot_delete", "llm_slots", n)
    return {"ok": True}


@router.post("/slots/{n}/test")
async def test(n: int, c: WS) -> dict[str, Any]:
    """A real request to the provider, reported as it happened."""
    c.need("llm.manage")
    async with c.tx() as t:
        s = await t.one("select * from llm_slots where slot_no=%(n)s", n=n)
        if not s:
            raise Problem(404, "This slot is empty")
        key = await security.unseal(t, s["key_enc"])
    out: list[dict[str, Any]] = []
    for m in s["models"]:
        began, first, err = time.monotonic(), None, None
        rep = None
        try:
            async for e in gateway.stream(s, key, m, [{"role": "user", "content": "Reply with the single word: ready"}], max_tokens=20, first_token_s=15):
                first = first or int((time.monotonic() - began) * 1000)
                rep = e.reply or rep
        except gateway.LLMError as exc:
            err = exc
        await gateway._note(c.ws, s, m, "test", None, None, 1, rep, err, first, int((time.monotonic() - began) * 1000))
        out.append({"model": m, "ok": err is None, "first_token_ms": first, "error": f"{err.kind}: {err}" if err else None})
        if err and err.kind in ("invalid_key", "quota"):
            break
    if s["embedding_model"]:
        try:
            r = await gateway.http().post(f"{gateway.base_url(s)}/embeddings", json={"model": s["embedding_model"], "input": ["ready"], "dimensions": gateway.EMBED_DIMS}, headers={"Authorization": f"Bearer {key}"})
            ok = r.status_code == 200 and len(r.json()["data"][0]["embedding"]) == gateway.EMBED_DIMS
            out.append({"model": s["embedding_model"], "ok": ok, "error": None if ok else f"HTTP {r.status_code}"})
        except (httpx.HTTPError, ValueError, KeyError) as exc:
            out.append({"model": s["embedding_model"], "ok": False, "error": type(exc).__name__})
    return {"results": out}


class Order(BaseModel):
    slot_ids: list[uuid.UUID]


@router.post("/order")
async def order(b: Order, c: WS) -> dict[str, Any]:
    c.need("llm.manage")
    async with c.tx() as t:
        for i, s in enumerate(b.slot_ids):
            await t.update("llm_slots", s, priority=(i + 1) * 10)
        await c.audit(t, "llm.reorder")
    return {"ok": True}
