"""Durable jobs in PostgreSQL. A job runs at least once, so handlers must be safe to repeat."""
from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from .db import Tx, tx

log = logging.getLogger("estara.jobs")
Handler = Callable[[Any, dict[str, Any]], Awaitable[Any]]
HANDLERS: dict[str, Handler] = {}
PERIODIC: list[tuple[str, int]] = []  # (kind, seconds): one job per workspace per period


class Later(Exception):
    """Raised by a handler to try again after `seconds` without counting as a failure."""

    def __init__(self, seconds: int) -> None:
        self.seconds = seconds


def job(kind: str, every: int | None = None) -> Callable[[Handler], Handler]:
    def wrap(fn: Handler) -> Handler:
        HANDLERS[kind] = fn
        if every:
            PERIODIC.append((kind, every))
        return fn
    return wrap


async def enqueue(t: Tx, kind: str, payload: dict[str, Any] | None = None, *, key: str | None = None,
                  run_at: datetime | None = None, max_attempts: int = 5) -> None:
    await t.insert("jobs", "(workspace_id, dedupe_key) do nothing", kind=kind, payload=payload or {},
                   dedupe_key=key, run_at=run_at or datetime.now(UTC), max_attempts=max_attempts)


async def run_once(limit: int = 10) -> int:
    async with tx() as t:
        rows = await t.all("select * from app_claim_jobs(%(n)s)", n=limit)
    await asyncio.gather(*(_run(r) for r in rows))
    return len(rows)


async def _run(r: dict[str, Any]) -> None:
    status, error, run_at = "done", None, None
    try:
        await HANDLERS[r["kind"]](r["workspace_id"], r["payload"])
    except Later as x:
        status, run_at = "queued", datetime.now(UTC) + timedelta(seconds=x.seconds)
    except Exception as exc:
        log.exception("job %s failed", r["kind"])
        error = f"{type(exc).__name__}: {exc}"[:500]
        status = "failed" if r["attempts"] >= r["max_attempts"] else "queued"
        run_at = datetime.now(UTC) + timedelta(seconds=min(3600, 15 * 2 ** r["attempts"]))
    async with tx(r["workspace_id"]) as t:
        await t.run("update jobs set status=%(s)s, last_error=%(e)s, run_at=coalesce(%(r)s, run_at), attempts = attempts - %(d)s,"
                    " finished_at = case when %(s)s in ('done','failed') then now() end where id=%(id)s",
                    s=status, e=error, r=run_at, id=r["id"], d=1 if status == "queued" and not error else 0)


async def schedule_periodic() -> None:
    now = int(datetime.now(UTC).timestamp())
    async with tx() as t:
        ids = [r["app_workspaces_active"] for r in await t.all("select app_workspaces_active()")]
    for ws in ids:
        async with tx(ws) as t:
            for kind, every in PERIODIC:
                await enqueue(t, kind, key=f"{kind}:{now // every}", max_attempts=2)
            await t.run("delete from jobs where status='done' and finished_at < now() - interval '3 days'")


async def forever() -> None:
    last = 0.0
    loop = asyncio.get_running_loop()
    while True:
        try:
            if loop.time() - last > 30:
                last = loop.time()
                await schedule_periodic()
            if not await run_once():
                await asyncio.sleep(1)
        except Exception:
            log.exception("worker loop")
            await asyncio.sleep(5)
