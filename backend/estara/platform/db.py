"""Database access. Every tenant query runs in a transaction that carries the workspace id, and the
API's database role cannot see a row of any other workspace (forced row-level security)."""
from __future__ import annotations

import contextlib
import uuid
from collections.abc import AsyncIterator, Iterable
from typing import Any

import psycopg
from psycopg import sql
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb, set_json_dumps
from psycopg.types.numeric import FloatLoader
from psycopg_pool import AsyncConnectionPool

from .config import settings


def _dumps(v: Any) -> str:
    import json
    return json.dumps(v, default=str, ensure_ascii=False)


set_json_dumps(_dumps)
psycopg.adapters.register_loader("numeric", FloatLoader)  # amounts reach the browser as numbers
_pool: AsyncConnectionPool | None = None


async def pool() -> AsyncConnectionPool:
    global _pool
    if _pool is None:
        s = settings()
        # Pass the URI explicitly as conninfo. Validate it before Psycopg parses it so a
        # Render value accidentally entered as "DATABASE_URL=postgresql://..." gets
        # a clear configuration error rather than a confusing pool timeout.
        if not s.database_url.startswith(("postgresql://", "postgres://")):
            raise RuntimeError(
                "Invalid DATABASE_URL: enter only the PostgreSQL connection URI "
                "(starting with postgresql:// or postgres://). Do not include "
                "the variable name or DATABASE_URL= prefix."
            )
        _pool = AsyncConnectionPool(
            conninfo=s.database_url,
            min_size=1,
            max_size=s.db_pool_max,
            open=False,
            timeout=15,
            kwargs={"row_factory": dict_row, "prepare_threshold": None},
            check=AsyncConnectionPool.check_connection,
        )
        # Wait for the initial connection now. Otherwise the service can report
        # startup success and fail later on /health with a PoolTimeout.
        await _pool.open(wait=True)
    return _pool


async def close() -> None:
    global _pool
    if _pool:
        await _pool.close()
    _pool = None


def _wrap(v: Any) -> Any:
    return Jsonb(v) if isinstance(v, dict | list) else v


class Tx:
    """A transaction. `ws` is the workspace it is confined to (None = only the app_* functions)."""

    def __init__(self, conn: psycopg.AsyncConnection, ws: uuid.UUID | None) -> None:
        self.conn, self.ws = conn, ws

    async def _exec(self, q: Any, p: dict[str, Any]) -> psycopg.AsyncCursor:
        return await self.conn.execute(q, {k: _wrap(v) for k, v in p.items()})

    async def all(self, q: Any, /, **p: Any) -> list[dict[str, Any]]:
        return await (await self._exec(q, p)).fetchall()

    async def one(self, q: Any, /, **p: Any) -> dict[str, Any] | None:
        return await (await self._exec(q, p)).fetchone()

    async def val(self, q: Any, /, **p: Any) -> Any:
        r = await self.one(q, **p)
        return next(iter(r.values())) if r else None

    async def run(self, q: Any, /, **p: Any) -> int:
        return (await self._exec(q, p)).rowcount

    async def insert(self, table: str, conflict: str = "", **v: Any) -> dict[str, Any] | None:
        """Insert into a tenant table. With `conflict` (e.g. "do nothing") may return None."""
        v = {"workspace_id": self.ws, **v}
        q = sql.SQL("insert into {} ({}) values ({}) {} returning *").format(
            sql.Identifier(table), sql.SQL(",").join(map(sql.Identifier, v)),
            sql.SQL(",").join(map(sql.Placeholder, v)), sql.SQL("on conflict " + conflict if conflict else ""))
        return await self.one(q, **v)

    async def update(self, table: str, id: Any, **v: Any) -> dict[str, Any] | None:
        q = sql.SQL("update {} set {} where id = %(_id)s returning *").format(
            sql.Identifier(table), sql.SQL(",").join(
                sql.SQL("{}={}").format(sql.Identifier(k), sql.Placeholder(k)) for k in v))
        return await self.one(q, _id=id, **v)

    async def get(self, table: str, id: Any, lock: bool = False) -> dict[str, Any] | None:
        return await self.one(sql.SQL("select * from {} where id = %(id)s" + (" for update" if lock else ""))
                              .format(sql.Identifier(table)), id=id)

    @contextlib.asynccontextmanager
    async def savepoint(self) -> AsyncIterator[None]:
        async with self.conn.transaction():
            yield


@contextlib.asynccontextmanager
async def tx(ws: uuid.UUID | str | None = None, user: Any = None) -> AsyncIterator[Tx]:
    p = await pool()
    async with p.connection() as conn, conn.transaction():
        # Transaction-local, so a pooled connection can never carry it into another request.
        # `user` is set only for a signed-in person: the database lets nobody else confirm a visit.
        await conn.execute("select set_config('app.workspace_id', %s, true), set_config('app.user_id', %s, true)", (str(ws or ""), str(user or "")))
        yield Tx(conn, uuid.UUID(str(ws)) if ws else None)


def pick(row: dict[str, Any], keys: Iterable[str]) -> dict[str, Any]:
    return {k: row.get(k) for k in keys}
