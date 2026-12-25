"""The overview page's numbers. Every one is a count of real records; a salesperson sees only their own."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from fastapi import APIRouter

from ..platform.db import Tx
from ..platform.errors import Problem
from ..platform.web import WS

router = APIRouter(prefix="/v1/reports", tags=["overview"])


async def days(t: Tx, start: date | None, end: date | None) -> tuple[date, date]:
    b = end or datetime.now(ZoneInfo(await t.val("select timezone from workspaces where id=vos_ws()"))).date()
    a = start or b - timedelta(days=29)
    if a > b or (b - a).days > 366:
        raise Problem(422, "Choose up to a year, starting before it ends")
    return a, b


@router.get("/overview")
async def overview(c: WS, start: date | None = None, end: date | None = None) -> dict[str, Any]:
    c.need("analytics.read")
    async with c.tx() as t:
        a, b = await days(t, start, end)
        p = {"a": a, "b": b, "z": await t.val("select timezone from workspaces where id=vos_ws()"), "all": c.sees_all, "me": c.membership_id}
        own = "(%(all)s or x.owner_id is null or x.owner_id=%(me)s)"
        mine = "(%(all)s or exists (select 1 from contacts k where k.id=x.contact_id and (k.owner_id is null or k.owner_id=%(me)s)))"

        def d(col: str) -> str:
            return f"(x.{col} at time zone %(z)s)::date between %(a)s and %(b)s"
        now = await t.one(f"""select
          (select count(*) from calls x where {mine} and {d('started_at')}) calls, (select count(*) from calls x where {mine} and {d('started_at')} and answered_at is not null) answered,
          (select coalesce(round(avg(duration_seconds)),0) from calls x where {mine} and {d('started_at')} and duration_seconds>0) avg_seconds,
          (select count(*) from leads x where {own} and {d('created_at')}) leads, (select count(*) from leads x where {own} and x.status in ('open','qualified') and x.band='hot') hot,
          (select count(*) from meetings x where {mine} and x.kind='site_visit' and {d('created_at')}) visits_requested,
          (select count(*) from meetings x where {mine} and x.kind='site_visit' and x.status in ('requested','reschedule_requested')) to_confirm, (select count(*) from meetings x where {mine} and x.kind='site_visit' and x.status='confirmed' and x.starts_at>now()) upcoming,
          (select count(*) from tasks x where {mine} and x.status in ('open','in_progress') and x.due_at<now()) overdue, (select count(*) from handovers x where x.status in ('requested','callback','failed') and {mine}) handovers""", **p)
        daily = await t.all(f"""select g::date as day, (select count(*) from calls x where {mine} and (x.started_at at time zone %(z)s)::date=g::date) calls, (select count(*) from meetings x where {mine} and x.kind='site_visit' and (x.created_at at time zone %(z)s)::date=g::date) visits
          from generate_series(%(a)s::date, %(b)s::date, '1 day') g order by g""", **p)
        # Each step counts people who ever reached it, so finishing a step never removes someone from it.
        funnel = await t.one(f"""with x as (select * from leads x where {own} and {d('created_at')})
          select count(*) leads, count(*) filter (where exists (select 1 from re_requirements r where r.lead_id=x.id and (r.budget is not null or r.bedrooms is not null or r.cities<>'[]'))) requirements_known,
          count(*) filter (where exists (select 1 from re_lead_units u where u.lead_id=x.id)) matched, count(*) filter (where exists (select 1 from meetings m where m.contact_id=x.contact_id and m.kind='site_visit')) visit_requested,
          count(*) filter (where exists (select 1 from meetings m where m.contact_id=x.contact_id and m.kind='site_visit' and m.confirmed_by_user_id is not null)) visit_confirmed,
          count(*) filter (where exists (select 1 from meetings m where m.contact_id=x.contact_id and m.kind='site_visit' and m.status='completed')) visited from x""", **p)
        bands = await t.all(f"select band, count(*) n from leads x where {own} and status in ('open','qualified') group by band", **p)
    return {"start": a, "end": b, "now": now, "daily": daily, "funnel": funnel, "bands": {r["band"]: r["n"] for r in bands}}


@router.get("/calls")
async def calls(c: WS, start: date | None = None, end: date | None = None) -> dict[str, Any]:
    """How the voice desk performs, including where it falls short."""
    c.need("analytics.read")
    c.need("crm.all")
    async with c.tx() as t:
        a, b = await days(t, start, end)
        p = {"a": a, "b": b, "z": await t.val("select timezone from workspaces where id=vos_ws()")}
        w = "(created_at at time zone %(z)s)::date between %(a)s and %(b)s"
        spread = "percentile_cont(.5) within group (order by v) typical_ms, percentile_cont(.95) within group (order by v) slow_ms, count(*) n"
        return {"start": a, "end": b,
                "languages": await t.all(f"select language, count(*) n from conversations where {w} and channel='phone' group by 1 order by 2 desc", **p),
                "concerns": await t.all(f"select coalesce(nullif(lower(topic),''),'other') topic, count(*) n, count(*) filter (where resolved) resolved from concerns where {w} group by 1 order by 2 desc limit 15", **p),
                "gate": await t.one(f"select count(*) checked, count(*) filter (where verdict='blocked') blocked from claim_checks where {w}", **p),
                "speed": {k: await t.one(f"select {spread} from (select (x.value)::text::numeric v from conversations c cross join lateral jsonb_array_elements(coalesce(c.state->%(k)s,'[]')) x where {w.replace('created_at', 'c.created_at')}) y", k=k, **p) for k in ("latency_ms", "tts_ms", "audio_ms")},
                "lengths": await t.one(f"select count(*) filter (where duration_seconds<180) under_3, count(*) filter (where duration_seconds between 180 and 300) from_3_to_5, count(*) filter (where duration_seconds>300 and duration_seconds<=600) from_5_to_10, count(*) filter (where duration_seconds>600) over_10, count(*) filter (where hold_count>0) waited, count(*) filter (where end_reason='all lines busy') turned_away from calls where {w} and answered_at is not null", **p)}
