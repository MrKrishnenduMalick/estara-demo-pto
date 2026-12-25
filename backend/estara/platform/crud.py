"""Configured list/create/edit/delete screens over tenant tables, with search, filters and record scope.
A table is reachable only when a module registers it, and only its listed columns can be written."""
from __future__ import annotations

import csv
import io
import json
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from fastapi import APIRouter, Request, Response
from psycopg import sql

from .db import Tx
from .errors import Problem
from .web import WS, Ctx

router = APIRouter(prefix="/v1/r", tags=["records"])

VISIBLE_CONTACT = "exists (select 1 from contacts _c where _c.id = {t}.contact_id and (_c.owner_id is null or _c.owner_id = %(_me)s))"


@dataclass
class Resource:
    table: str
    read: str
    write: str | None                       # None: read-only here
    columns: list[str]                      # writable
    required: list[str] = field(default_factory=list)
    search: list[str] = field(default_factory=list)
    filters: list[str] = field(default_factory=list)
    select: str = ""                        # extra expressions, e.g. names of linked records
    scope: str = ""                         # what someone without crm.all may see
    where: str = ""
    order: str = "created_at desc"
    delete: str | None = None               # permission, or None: not deletable
    hide: list[str] = field(default_factory=list)
    before_write: Callable[[Tx, Ctx, dict[str, Any], dict[str, Any] | None], Awaitable[None]] | None = None
    after_write: Callable[[Tx, Ctx, dict[str, Any], dict[str, Any] | None], Awaitable[None]] | None = None


REG: dict[str, Resource] = {}


def register(name: str, table: str, read: str, write: str | None, columns: str, **kw: Any) -> None:
    lists = {k: v.split() if isinstance(v, str) else v for k, v in kw.items() if k in ("required", "search", "filters", "hide")}
    REG[name] = Resource(table, read, write, columns.split(), **{**kw, **lists})


def _res(name: str) -> Resource:
    if name not in REG:
        raise Problem(404, "Not found")
    return REG[name]


def _from(r: Resource, c: Ctx, extra: str = "") -> tuple[str, dict[str, Any]]:
    cond = [x for x in (r.where, extra, "" if c.sees_all else r.scope) if x]
    q = f"select {r.table}.*{', ' + r.select if r.select else ''} from {r.table} where {' and '.join('(' + x.replace('{t}', r.table) + ')' for x in cond) or 'true'}"
    return q, {"_me": c.membership_id}


async def fetch(t: Tx, c: Ctx, name: str, id: Any) -> dict[str, Any]:
    r = _res(name)
    q, p = _from(r, c, f"{r.table}.id = %(_id)s")
    row = await t.one(q, **p, _id=id)
    if not row:
        raise Problem(404, "Not found, or not yours to see")
    return {k: v for k, v in row.items() if k not in r.hide}


async def search(t: Tx, c: Ctx, name: str, q: str = "", filters: dict[str, str] | None = None, limit: int = 50, offset: int = 0, order: str = "") -> dict[str, Any]:
    r = _res(name)
    cond, p = [], {}
    if q and r.search:
        cond.append("(" + " or ".join((x if "%(q)s" in x else f"{r.table}.{x} ilike %(q)s") for x in r.search) + ")")
        p["q"] = f"%{q}%"
    for i, (k, v) in enumerate((filters or {}).items()):
        if k not in r.filters:
            raise Problem(422, f"Cannot filter by {k}")
        cond.append(f"{r.table}.{k} is null" if v == "none" else f"{r.table}.{k}::text = %(f{i})s")
        p[f"f{i}"] = v
    base, me = _from(r, c, " and ".join(cond))
    col, _, way = order.partition(" ")
    if order and (col not in {*r.columns, "created_at", "updated_at", "score", "starts_at"} or way not in ("", "asc", "desc")):
        raise Problem(422, "Cannot sort by that")
    by = order or r.order
    p |= me
    rows = await t.all(f"{base} order by {', '.join(r.table + '.' + x.strip() for x in by.split(','))} limit {min(max(limit, 1), 500)} offset {max(offset, 0)}", **p)
    total = await t.val(f"select count(*) from ({base}) x", **p) if len(rows) >= limit or offset else len(rows)
    return {"items": [{k: v for k, v in x.items() if k not in r.hide} for x in rows], "total": total}


def _filters(request: Request) -> dict[str, str]:
    return {k: v for k, v in request.query_params.items() if k not in ("q", "limit", "offset", "order") and v != ""}


@router.get("/{name}")
async def list_(name: str, c: WS, request: Request, q: str = "", limit: int = 50, offset: int = 0, order: str = "") -> dict[str, Any]:
    c.need(_res(name).read)
    async with c.tx() as t:
        return await search(t, c, name, q, _filters(request), limit, offset, order)


def _cell(v: Any) -> str:
    s = json.dumps(v, ensure_ascii=False, default=str) if isinstance(v, dict | list) else "" if v is None else str(v)
    return "'" + s if s[:1] in "=+-@\t\r" and not s.lstrip("+-").replace(".", "", 1).isdigit() else s  # spreadsheets run formulas


@router.get("/{name}/export.csv")
async def export(name: str, c: WS, request: Request, q: str = "") -> Response:
    c.need(_res(name).read)
    c.need("export")
    out = io.StringIO()
    w = csv.writer(out)
    async with c.tx() as t:
        off, head = 0, None
        while rows := (await search(t, c, name, q, _filters(request), 500, off))["items"]:
            if head is None:
                head = [k for k in rows[0] if k != "workspace_id"]
                w.writerow(head)
            w.writerows([[_cell(r[k]) for k in head] for r in rows])
            off += 500
            if len(rows) < 500 or off >= 50000:
                break
        await c.audit(t, "export", name, rows=off)
    return Response("\ufeff" + out.getvalue(), media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="{name}.csv"'})


@router.get("/{name}/{id}")
async def get(name: str, id: uuid.UUID, c: WS) -> dict[str, Any]:
    c.need(_res(name).read)
    async with c.tx() as t:
        return await fetch(t, c, name, id)


async def _write(name: str, c: Ctx, body: dict[str, Any], id: uuid.UUID | None) -> dict[str, Any]:
    r = _res(name)
    if not r.write:
        raise Problem(405, "This cannot be edited here")
    c.need(r.write)
    if bad := set(body) - set(r.columns):
        raise Problem(422, f"Unknown fields: {', '.join(sorted(bad))}")
    body = {k: (None if v == "" else v.strip() if isinstance(v, str) else v) for k, v in body.items()}
    need = [k for k in r.required if (k in body or id is None) and body.get(k) in (None, "")]
    if need:
        raise Problem(422, f"Fill in: {', '.join(k.removesuffix('_id').replace('_', ' ') for k in need)}", fields=need)
    async with c.tx() as t:
        old = await fetch(t, c, name, id) if id else None
        if body.get("contact_id") and not c.sees_all:
            await fetch(t, c, "contacts", body["contact_id"])
        if r.before_write:
            await r.before_write(t, c, body, old)
        body = {k: v for k, v in body.items() if v is not None or id}  # let defaults apply on create
        if id:
            row = await t.update(r.table, id, **body) if body else old
        else:
            row = await t.insert(r.table, **body)
        assert row
        if r.after_write:
            await r.after_write(t, c, row, old)
        await c.audit(t, f"{name}.{'update' if id else 'create'}", name, row["id"], fields=sorted(body))
        return await fetch(t, c, name, row["id"])


@router.post("/{name}")
async def create(name: str, body: dict[str, Any], c: WS) -> dict[str, Any]:
    return await _write(name, c, body, None)


@router.patch("/{name}/{id}")
async def patch(name: str, id: uuid.UUID, body: dict[str, Any], c: WS) -> dict[str, Any]:
    return await _write(name, c, body, id)


@router.delete("/{name}/{id}")
async def delete(name: str, id: uuid.UUID, c: WS) -> dict[str, Any]:
    r = _res(name)
    if not r.delete:
        raise Problem(405, "This cannot be deleted")
    c.need(r.delete)
    async with c.tx() as t:
        await fetch(t, c, name, id)
        await t.run(sql.SQL("delete from {} where id=%(i)s").format(sql.Identifier(r.table)), i=id)
        await c.audit(t, f"{name}.delete", name, id)
    return {"ok": True}
