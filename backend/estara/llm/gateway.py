"""One door to every language model: up to ten keys per workspace, ordered by priority, with failover that
moves to a *different account* on rate limits and never repeats words the caller already heard."""
from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

from ..platform import security
from ..platform.db import Tx, tx

log = logging.getLogger("estara.llm")
BASE = {"groq": "https://api.groq.com/openai/v1", "openai": "https://api.openai.com/v1", "gemini": "https://generativelanguage.googleapis.com/v1beta/openai"}
TRANSPORT: httpx.AsyncBaseTransport | None = None
_http: httpx.AsyncClient | None = None
RETRYABLE = {"rate_limited", "unavailable", "timeout", "network", "context", "bad_reply", "tool_format"}
MAX_ATTEMPTS = 4


def http() -> httpx.AsyncClient:
    global _http
    if _http is None or _http.is_closed:
        _http = httpx.AsyncClient(transport=TRANSPORT, timeout=httpx.Timeout(15, connect=4), limits=httpx.Limits(max_keepalive_connections=20))
    return _http


async def close() -> None:
    global _http
    if _http:
        await _http.aclose()
    _http = None


class LLMError(Exception):
    def __init__(self, kind: str, message: str = "", retry_after: float | None = None) -> None:
        super().__init__(message or kind)
        self.kind, self.retry_after = kind, retry_after


@dataclass
class Reply:
    text: str = ""
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    tokens_in: int = 0
    tokens_out: int = 0
    provider: str = ""
    model: str = ""


@dataclass
class Event:
    """kind: text | tool_calls | reset (drop unspoken text and start again) | done"""
    kind: str
    text: str = ""
    reply: Reply | None = None


def base_url(slot: dict[str, Any]) -> str:
    return (slot["base_url"] or BASE.get(slot["provider"], "")).rstrip("/")


def _classify(status: int, body: str, headers: httpx.Headers) -> LLMError:
    try:
        err = json.loads(body).get("error") or {}
        err = err if isinstance(err, dict) else {"message": str(err)}
    except (ValueError, AttributeError):
        err = {}
    msg, code = str(err.get("message") or body)[:300], str(err.get("code") or err.get("type") or err.get("status") or "")
    low = (msg + " " + code).lower()
    if status in (401, 403):
        return LLMError("invalid_key", msg)
    if status == 429:
        if "insufficient_quota" in low or "billing" in low:
            return LLMError("quota", msg)
        ra = headers.get("retry-after", "")
        return LLMError("rate_limited", msg, float(ra) if ra.replace(".", "", 1).isdigit() else None)
    if status == 404 or "model_not_found" in low or "decommissioned" in low or "does not exist" in low:
        return LLMError("model_missing", msg)
    if status == 413 or "context_length" in low or "too large" in low:
        return LLMError("context", msg)
    if "tool_use_failed" in low or "failed to parse tool" in low:
        return LLMError("tool_format", msg)
    if status >= 500 or status == 408:
        return LLMError("unavailable", msg)
    return LLMError("bad_request", msg)


async def stream(slot: dict[str, Any], key: str, model: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None = None, *, temperature: float = 0.3, max_tokens: int = 500,
                 json_mode: bool = False, first_token_s: float = 6.0) -> AsyncIterator[Event]:
    """One attempt against one provider. All four provider kinds speak the OpenAI chat format."""
    body: dict[str, Any] = {"model": model, "messages": messages, "stream": True, "stream_options": {"include_usage": True}, "temperature": temperature,
                            ("max_completion_tokens" if slot["provider"] in ("openai", "groq") else "max_tokens"): max_tokens}
    if slot["provider"] == "openai" and model.startswith(("gpt-5", "o")):
        body.pop("temperature")
    if "gpt-oss" in model:
        body["reasoning_effort"] = "low"
        body["max_completion_tokens"] = max_tokens + 400  # its hidden reasoning counts as output
    if tools:
        body |= {"tools": tools, "tool_choice": "auto"}
    if json_mode:
        body["response_format"] = {"type": "json_object"}
    r = Reply(provider=slot["provider"], model=model)
    calls: dict[int, dict[str, Any]] = {}
    finish = None
    req = http().build_request("POST", f"{base_url(slot)}/chat/completions", json=body, headers={"Authorization": f"Bearer {key}"})
    try:
        resp = await asyncio.wait_for(http().send(req, stream=True), first_token_s)
        try:
            if resp.status_code >= 400:
                raise _classify(resp.status_code, (await resp.aread()).decode("utf-8", "replace"), resp.headers)
            lines = resp.aiter_lines()
            while True:
                try:
                    line = await asyncio.wait_for(anext(lines), first_token_s)
                except StopAsyncIteration:
                    break
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    finish = finish or "stop"
                    break
                chunk = json.loads(data)
                if chunk.get("error"):
                    raise _classify(int(chunk["error"].get("status_code") or 500), json.dumps(chunk), resp.headers)
                if u := (chunk.get("usage") or (chunk.get("x_groq") or {}).get("usage")):
                    r.tokens_in, r.tokens_out = u.get("prompt_tokens", 0), u.get("completion_tokens", 0)
                for ch in chunk.get("choices") or []:
                    d = ch.get("delta") or {}
                    finish = ch.get("finish_reason") or finish
                    if d.get("content"):
                        r.text += d["content"]
                        yield Event("text", d["content"])
                    for tc in d.get("tool_calls") or []:
                        i = tc.get("index", len(calls))
                        x = calls.setdefault(i, {"id": tc.get("id") or f"call_{i}", "name": "", "arguments": ""})
                        fn = tc.get("function") or {}
                        x["name"] += fn.get("name") or ""
                        x["arguments"] += fn.get("arguments") or ""
                        if ex := tc.get("extra_content"):
                            x["extra_content"] = ex  # Gemini needs its signature sent back
        finally:
            await resp.aclose()
    except TimeoutError:
        raise LLMError("timeout", "The model took too long") from None
    except httpx.HTTPError as exc:
        raise LLMError("timeout" if isinstance(exc, httpx.TimeoutException) else "network", type(exc).__name__) from None
    except ValueError:
        raise LLMError("bad_reply", "The model's reply could not be read") from None
    if finish is None:
        raise LLMError("network", "The reply was cut off")
    for x in calls.values():
        try:
            x["arguments"] = json.loads(x["arguments"] or "{}")
            if not isinstance(x["arguments"], dict):
                raise ValueError
        except ValueError:
            raise LLMError("bad_reply", "Tool arguments were not valid") from None
        r.tool_calls.append(x)
    if not r.text.strip() and not r.tool_calls:
        raise LLMError("bad_reply", "The reply was empty")
    if r.tool_calls:
        yield Event("tool_calls", reply=r)
    yield Event("done", reply=r)


async def _order(t: Tx) -> list[dict[str, Any]]:
    return await t.all("""
      select s.*, (select count(*) from llm_requests r where r.slot_id=s.id and r.created_at>now()-interval '60 seconds') rpm,
        (select coalesce(sum(tokens_in+tokens_out),0) from llm_requests r where r.slot_id=s.id and r.created_at>now()-interval '60 seconds') tpm
      from llm_slots s where enabled and health not in ('invalid','quota') order by (cooldown_until is not null and cooldown_until>now()), priority, slot_no""")


def _models(s: dict[str, Any]) -> list[str]:
    now = datetime.now(UTC).isoformat()
    return [m for m in s["models"] if s["unavailable_models"].get(m, "") < now]


async def _note(ws: Any, slot: dict[str, Any], model: str, purpose: str, conv: Any, turn: int | None, attempt: int, rep: Reply | None, err: LLMError | None, first: int | None, total: int) -> None:
    async with tx(ws) as t:
        await t.insert("llm_requests", slot_id=slot["id"], provider=slot["provider"], model=model, purpose=purpose, conversation_id=conv, turn_no=turn, attempt=attempt, outcome="ok" if err is None else "failed", error_kind=err.kind if err else None,
                             tokens_in=rep.tokens_in if rep else 0, tokens_out=rep.tokens_out if rep else 0, first_token_ms=first, total_ms=total)
        if err is None:
            await t.run("update llm_slots set health='ok', consecutive_failures=0, cooldown_until=null, last_error=null, last_used_at=now() where id=%(i)s", i=slot["id"])
            return
        f = {"last_error": f"{err.kind}: {err}"[:300]}
        if err.kind == "invalid_key":
            f["health"] = "invalid"
        elif err.kind == "quota":
            f["health"] = "quota"
        elif err.kind == "rate_limited":
            f |= {"health": "cooling", "cooldown_until": datetime.now(UTC) + timedelta(seconds=min(err.retry_after or 20, 300))}
            # Keys of one provider account share one limit, so its other slots would fail too.
            await t.run("update llm_slots set health='cooling', cooldown_until=%(u)s where provider=%(p)s and account_label=%(a)s and enabled and health<>'invalid'", u=f["cooldown_until"], p=slot["provider"], a=slot["account_label"])
        elif err.kind == "model_missing":
            await t.run("update llm_slots set unavailable_models = unavailable_models || jsonb_build_object(%(m)s::text, %(u)s::text) where id=%(i)s", m=model, u=(datetime.now(UTC) + timedelta(hours=6)).isoformat(), i=slot["id"])
        elif err.kind in ("unavailable", "timeout", "network"):
            f |= {"health": "failing", "cooldown_until": datetime.now(UTC) + timedelta(seconds=min(5 * 2 ** slot["consecutive_failures"], 120))}
            await t.run("update llm_slots set consecutive_failures=consecutive_failures+1 where id=%(i)s", i=slot["id"])
        await t.update("llm_slots", slot["id"], **f)


async def chat(ws: Any, messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None = None, *, purpose: str = "turn", conversation_id: Any = None, turn_no: int | None = None, spoken: Any = None, budget_s: float = 14.0, **kw: Any) -> AsyncIterator[Event]:
    """`spoken()` returns the words already said aloud. If a model dies mid-sentence after that point, the next
    one is asked to continue, never to start over."""
    start, attempt, last, limited = time.monotonic(), 0, LLMError("no_slots", "No language model key is set up"), set()
    async with tx(ws) as t:
        slots = await _order(t)
        keys = {s["id"]: await security.unseal(t, s["key_enc"]) for s in slots}
    for relaxed in (False, True):  # second pass: accept cooling slots rather than say nothing
        for s in slots:
            cooling = s["cooldown_until"] and s["cooldown_until"] > datetime.now(UTC)
            full = (s["rpm_limit"] and s["rpm"] >= s["rpm_limit"]) or (s["tpm_limit"] and s["tpm"] >= s["tpm_limit"])
            if (s["provider"], s["account_label"]) in limited or s.get("dead") or bool(cooling or full) != relaxed:
                continue
            for model in _models(s)[:2]:
                left = budget_s - (time.monotonic() - start)
                if attempt >= MAX_ATTEMPTS or left < 0.5:
                    raise last
                attempt += 1
                said = (spoken() if spoken else "") or ""
                msgs = messages
                if attempt > 1 and said:
                    msgs = [*messages, {"role": "assistant", "content": said}, {"role": "user", "content": "[Your last reply was cut off after the words above, which were already heard. Continue from there in the same language. Do not repeat them.]"}]
                began, first = time.monotonic(), None
                try:
                    async for e in stream(s, keys[s["id"]], model, msgs, tools, first_token_s=min(6.0, left), **kw):
                        first = first or int((time.monotonic() - began) * 1000)
                        if e.kind == "done":
                            await _note(ws, s, model, purpose, conversation_id, turn_no, attempt, e.reply, None, first, int((time.monotonic() - began) * 1000))
                        yield e
                    return
                except LLMError as exc:
                    last = exc
                    log.warning("model attempt failed: %s %s (%s)", s["provider"], model, exc.kind)
                    await _note(ws, s, model, purpose, conversation_id, turn_no, attempt, None, exc, first, int((time.monotonic() - began) * 1000))
                    yield Event("reset")
                    if exc.kind == "rate_limited":
                        limited.add((s["provider"], s["account_label"]))
                        break
                    if exc.kind in ("invalid_key", "quota", "network", "unavailable", "timeout"):
                        s["dead"] = exc.kind in ("invalid_key", "quota")
                        break
                    if exc.kind == "bad_request":
                        break
    raise last


async def complete(ws: Any, messages: list[dict[str, Any]], **kw: Any) -> Reply:
    rep = Reply()
    async for e in chat(ws, messages, **kw):
        if e.kind == "done" and e.reply:
            rep = e.reply
    return rep


EMBED_DIMS = 1536
EMBED_DEFAULT = {"openai": "text-embedding-3-small", "gemini": "gemini-embedding-001"}


async def embed(ws: Any, texts: list[str]) -> tuple[list[list[float]], str] | None:
    """None when no key can make embeddings: search then uses words only, and says so."""
    async with tx(ws) as t:
        slots = [s for s in await _order(t) if s["embedding_model"]]
        keys = {s["id"]: await security.unseal(t, s["key_enc"]) for s in slots}
        current = await t.val("select embedding_model from chunks where embedding is not null limit 1")
    # Vectors from different models cannot be compared, so stay with the model already in use.
    slots = [s for s in slots if not current or s["embedding_model"] == current]
    last: LLMError | None = None
    for s in slots:
        began = time.monotonic()
        try:
            out: list[list[float]] = []
            used = 0
            for i in range(0, len(texts), 64):
                r = await http().post(f"{base_url(s)}/embeddings", json={"model": s["embedding_model"], "input": texts[i:i + 64], "dimensions": EMBED_DIMS}, headers={"Authorization": f"Bearer {keys[s['id']]}"})
                if r.status_code >= 400:
                    raise _classify(r.status_code, r.text, r.headers)
                d = r.json()
                out += [x["embedding"] for x in sorted(d["data"], key=lambda x: x.get("index", 0))]
                used += (d.get("usage") or {}).get("total_tokens", 0)
            if any(len(v) != EMBED_DIMS for v in out) or len(out) != len(texts):
                raise LLMError("bad_reply", f"Embeddings must have {EMBED_DIMS} numbers")
            await _note(ws, s, s["embedding_model"], "embedding", None, None, 1, Reply(tokens_in=used), None, None, int((time.monotonic() - began) * 1000))
            return out, s["embedding_model"]
        except (httpx.HTTPError, ValueError, KeyError) as exc:
            last = LLMError("network", type(exc).__name__)
        except LLMError as exc:
            last = exc
        await _note(ws, s, s["embedding_model"], "embedding", None, None, 1, None, last, None, int((time.monotonic() - began) * 1000))
    if last:
        raise last
    return None
