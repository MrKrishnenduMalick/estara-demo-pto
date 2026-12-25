"""The BILEKSA demo: one fictional workspace that can be put back to its starting state at any time.

    python -m estara.demo reset   delete the demo workspace and build it again
    python -m estara.demo call    play one simulated incoming call, up to the site-visit request
    python -m estara.demo check   say what the demo holds

It runs only with DEMO_MODE=true, on a database that holds no other workspace, so it can never touch a client's data.
The simulated call uses the real CRM, matching, slot and claim-gate code. The words are scripted, and no telephone,
speech or language-model provider takes part."""
from __future__ import annotations

import asyncio
import csv
import hashlib
import os
import sys
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import psycopg

from . import modules  # noqa: F401
from .agents import runtime
from .agents.claims import Ledger, check
from .agents.tools import Call, execute, for_agent
from .crm import service as crm
from .identity import auth
from .knowledge import service as kb
from .platform import db, events, jobs, security, storage
from .platform.config import settings
from .platform.db import tx
from .realestate import service as property_
from .realestate.router import _import as import_unit
from .telephony import service as tel
from .telephony.providers import Event

SLUG = "estara-demo"
INVENTORY = Path(os.environ.get("DEMO_INVENTORY") or Path(__file__).parents[1] / "samples" / "demo-inventory.csv")
PEOPLE = [("owner", "Ananya Roy (demo)", "owner"), ("manager", "Debjit Pal (demo)", "manager"), ("sales1", "Farhan Ali (demo)", "agent"), ("sales2", "Meera Iyer (demo)", "agent")]
DOMAIN = os.environ.get("DEMO_EMAIL_DOMAIN", "demo.estara.example")
FACTS = """# Shorobor Residences: approved project information (fictional)

Shorobor Residences is a fictional project made for the ESTARA demo.

## Location
The project is in Action Area II, New Town, Kolkata. The nearest metro station is 1.8 km away and the nearest school is 0.9 km away.

## Possession
The planned possession date is 31 December 2027. This is a plan, not a guarantee.

## Booking
A booking is made only at the sales office, after a site visit, with a signed form. The voice assistant cannot book or hold a home.

## Parking
Every home has at least one covered parking space. Four-bedroom homes have two.

## Pets
Pets are allowed. They must be on a lead in shared areas.

## Site visits
A site visit takes about one hour. Visitors need a photo identity card. Children are welcome in the show flat but not on the construction floors.
"""


class Refuse(SystemExit):
    pass


def guard() -> str:
    if os.environ.get("DEMO_MODE", "").lower() != "true":
        raise Refuse("Refused: set DEMO_MODE=true, and only in the BILEKSA demo environment.")
    url = os.environ.get("MIGRATION_DATABASE_URL")
    if not url:
        raise Refuse("Refused: MIGRATION_DATABASE_URL is not set.")
    with psycopg.connect(url) as c:
        n = c.execute("select count(*) from workspaces where not is_demo").fetchone()
    if n and n[0]:
        raise Refuse(f"Refused: this database holds {n[0]} workspace(s) that are not the demo. The demo needs its own database.")
    return url


async def drain() -> None:
    for _ in range(60):
        if not await jobs.run_once(20):
            return


async def account(email: str, name: str, password: str) -> Any:
    """The person's account. In Supabase it is made by the admin API; the password is always the one from the environment."""
    s = settings()
    if s.auth_provider == "local":
        async with tx() as t:
            u = await t.one("select * from app_user_by_email(%(e)s)", e=email) or await t.one("select * from app_save_user(%(e)s,%(n)s,null,%(h)s)", e=email, n=name, h=auth._ph.hash(password))
            assert u
            await t.run("select app_set_password(%(i)s,%(h)s)", i=u["id"], h=auth._ph.hash(password))
            return u["id"]
    key = s.supabase_service_key.get_secret_value()
    async with httpx.AsyncClient(base_url=f"{s.supabase_url.rstrip('/')}/auth/v1/admin", headers={"apikey": key, "Authorization": f"Bearer {key}"}, timeout=20, transport=auth.TRANSPORT) as http:
        r = await http.get("/users", params={"per_page": 1000})
        r.raise_for_status()
        old = next((x for x in r.json()["users"] if x["email"] == email), None)
        r = await (http.put(f"/users/{old['id']}", json={"password": password}) if old else http.post("/users", json={"email": email, "password": password, "email_confirm": True, "user_metadata": {"full_name": name}}))
        r.raise_for_status()
    async with tx() as t:
        u = await t.one("select * from app_save_user(%(e)s,%(n)s,%(s)s,null)", e=email, n=name, s=r.json()["id"])
    assert u
    return u["id"]


async def clear(url: str) -> None:
    async with tx() as t:
        ids = [r["app_all_workspaces"] for r in await t.all("select app_all_workspaces()")]
    for ws in ids:  # guard() made sure these are demo workspaces
        async with tx(ws) as t:
            for f in await t.all("select id from files"):
                await storage.remove(t, f["id"])
    with psycopg.connect(url) as c:
        c.execute("delete from workspaces where is_demo")


async def reset() -> Any:
    url, password = guard(), os.environ.get("DEMO_PASSWORD", "")
    if len(password) < 12:
        raise Refuse("Refused: set DEMO_PASSWORD (12 characters or more) for the demo accounts.")
    await clear(url)
    ids = {k: await account(f"{k}@{DOMAIN}", n, password) for k, n, _ in PEOPLE}
    async with tx() as t:
        ws = await t.val("select app_create_estara_workspace(%(u)s,'Shorobor Homes (demo)',%(s)s,%(k)s,'IN','Asia/Kolkata','INR',true)", u=ids["owner"], s=SLUG, k=security.new_data_key())
    async with tx(ws, ids["manager"]) as t:
        await events.setup_workspace(t)
        for k, _, role in PEOPLE[1:]:
            await t.insert("memberships", user_id=ids[k], role=role)
        team = await t.insert("teams", name="Site sales")
        for k in ("sales1", "sales2"):
            await t.insert("team_members", team_id=team["id"] if team else None, membership_id=await t.val("select id from memberships where user_id=%(u)s", u=ids[k]))
        await t.insert("assignment_rules", name="Share new callers equally", position=0, field="any", team_id=team["id"] if team else None)
        await t.run("update workspaces set settings=%(s)s where id=vos_ws()", s={"company": {"name": "Shorobor Homes"}, "visit_hours": {"days": [0, 1, 2, 3, 4, 5, 6], "from": "11:00", "to": "18:00", "every_minutes": 60, "capacity": 2}})
        dev = await t.insert("re_developers", name="Shorobor Homes", description="A fictional developer for the ESTARA demo.")
        project = await t.insert("re_projects", developer_id=dev["id"] if dev else None, name="Shorobor Residences", city="Kolkata", locality="New Town", address="Action Area II, New Town, Kolkata (fictional)", construction="under_construction", possession_date=date(2027, 12, 31),
                                 amenities=["gym", "clubhouse", "power backup", "children's play area", "garden"], description="Forty fictional homes in one tower, for demonstration only.")
        assert project
        now = datetime.now(UTC)
        rows = list(csv.DictReader(INVENTORY.read_text(encoding="utf-8").splitlines()))
        for i, r in enumerate(rows):  # the same importer a client's CSV goes through
            uid, _ = await import_unit(t, {k: v for k, v in r.items() if v}, "Debjit Pal (demo)")
            u = await t.get("re_units", uid)
            assert u
            for back, share in ((120, .955), (60, .98)):
                await t.insert("re_unit_prices", unit_id=uid, price=round(u["price"] * share / 10000) * 10000, currency="INR", actor="Debjit Pal (demo)", created_at=now - timedelta(days=back + i % 7))
            path = {"available": ["available"], "held": ["available"], "sold": ["available", "held"]}[u["availability"]]
            for k, st in enumerate(path):
                await t.insert("re_unit_status", unit_id=uid, availability=st, actor="Debjit Pal (demo)", created_at=now - timedelta(days=120 - 70 * k + i % 7))
        await property_.make_slots(t, project["id"])
        doc = await t.insert("documents", title="Shorobor Residences: approved project information", category="Project", source_kind="text", project_id=project["id"])
        assert doc
        fl = await storage.save(t, "note.md", FACTS.encode(), "text/markdown", "knowledge", ids["manager"])
        v = await kb.add_version(t, doc, FACTS.encode(), file_id=fl["id"], by=ids["manager"])
        assert v
        a = await t.insert("agents", name="Riya", persona="Warm, patient and practical. You work for the site sales team.", first_message="Thank you for calling Shorobor Homes. How can I help you with your home search?", goal="understand what the caller needs, suggest homes that truly fit, and arrange a site visit on this call",
                           instructions="The project is Shorobor Residences in New Town, Kolkata.", base_language="en")
        assert a
        await t.insert("agent_versions", agent_id=a["id"], version=1, config={"name": "Riya"}, actor="demo")
        for name, purpose, subject, body in (("After a call", "after_call", "Your home search", "Hello {{name}},\n\nThank you for calling {{company}}. Would you like to see a home that fits what you told us? Reply to this email and we will arrange a time."),
                                             ("Missed call", "missed_call", "We missed your call", "Hello {{name}},\n\nSorry we missed you. Reply with a good time and we will call you."),
                                             ("Visit confirmed", "visit_confirmed", "Your site visit is confirmed", "Hello {{name}},\n\nYour visit to {{property}} is confirmed for {{time}}. Please bring a photo identity card."),
                                             ("Visit reminder", "visit_reminder", "Your site visit is coming up", "Hello {{name}},\n\nThis is a reminder of your visit to {{property}} on {{time}}."),
                                             ("Missed visit", "no_show", "Shall we find another time?", "Hello {{name}},\n\nWe missed you at {{property}}. Reply to this email if you would like another time.")):
            await t.insert("message_templates", name=name, channel="email", purpose=purpose, subject=subject, body=body, language="en", approved_by_user_id=ids["manager"], approved_at=now)
    await drain()
    async with tx(ws) as t:
        await kb.decide(t, doc["id"], v["id"], "verified", "Debjit Pal (demo)")
    await drain()
    done = await play(ws, 0)
    async with tx(ws, ids["manager"]) as t:
        await crm.move_meeting(t, done["visit"], "confirmed", f"manager@{DOMAIN}", user_id=ids["manager"])
    await play(ws, 1)
    await drain()
    return ws


# ---------------------------------------------------------------- one simulated call
SCRIPTS: list[dict[str, Any]] = [
    {"name": "Sourav Ghosh", "bhk": 3, "budget": 11000000, "words": "one crore ten lakh", "why": "My parents will live with us, so we need a lift.", "pick": 0},
    {"name": "Nandini Das", "bhk": 2, "budget": 8000000, "words": "eighty lakh", "why": "I work in Sector Five and want a short commute.", "pick": 1},
    {"name": "Imran Khan", "bhk": 4, "budget": 17500000, "words": "one crore seventy five lakh", "why": "We are a family of six and need space.", "pick": 0},
    {"name": "Priya Menon", "bhk": 3, "budget": 13000000, "words": "one crore thirty lakh", "why": "We are expecting our second child.", "pick": 2}]


async def play(ws: Any, n: int) -> dict[str, Any]:
    """Incoming call, qualification, matching and a site-visit request, through the code a real call uses."""
    s = SCRIPTS[n % len(SCRIPTS)]
    began = datetime.now(UTC) - timedelta(minutes=4, seconds=10)
    async with tx(ws) as t:
        k = await t.val("select count(*) from calls")
        a = await t.one("select * from agents where active order by created_at limit 1")
        w = await t.one("select * from workspaces where id=vos_ws()")
    assert a and w
    call = await tel.arrive(ws, {"provider": "demo", "id": None}, Event(f"simulated-{security.token(6)}", "ringing", f"+9190000{10000 + k:05d}", "+913300000000"))
    conv, _ = await runtime.start(ws, a["id"], "phone", contact_id=call["contact_id"], lead_id=call.get("lead_id"))
    async with tx(ws) as t:
        await t.run("update calls set agent_id=%(a)s, conversation_id=%(v)s, status='in_progress', started_at=%(s)s, answered_at=%(s)s, disclosed_at=%(s)s, disclosure_text=%(d)s where id=%(i)s", a=a["id"], v=conv["id"], s=began, d=conv["disclosure"], i=call["id"])
        conv = await t.get("conversations", conv["id"]) or conv
    led = Ledger(texts=[a["first_message"], a["instructions"], conv.get("disclosure", "")], said=[])
    said: list[str] = []
    no = [0]
    allowed = for_agent(a)

    async def turn(text: str, tools: list[tuple[str, dict[str, Any]]], reply: Callable[[list[dict[str, Any]]], str]) -> list[dict[str, Any]]:
        nonlocal conv
        no[0] += 1
        said.append(text)
        led.said.append(text)
        c = Call(ws, conv, a, no[0], led, w["timezone"], w["currency"], said)
        async with tx(ws) as t:
            await t.insert("turns", conversation_id=conv["id"], turn_no=no[0], role="user", text=text, language="en", metrics={"simulated": True})
        out = [await execute(c, name, args, allowed) for name, args in tools]
        if bad := [r for r in out if "error" in r]:
            raise RuntimeError(f"The simulated call could not go on: {bad[0]['error']}")
        conv = c.conv
        answer = reply(out)
        if wrong := check(answer, led):  # the script has to pass the same claim gate as the model
            raise RuntimeError(f"The claim gate stopped the script: {wrong}")
        async with tx(ws) as t:
            await t.insert("claim_checks", conversation_id=conv["id"], turn_no=no[0], sentence=answer, claims=[], verdict="supported")
            await t.insert("turns", conversation_id=conv["id"], turn_no=no[0], role="assistant", text=answer, language="en", metrics={"simulated": True})
        return out
    first = s["name"].split()[0]
    await turn(f"Hello, I am {s['name']}. I am looking for a {s['bhk']} bedroom flat in New Town, Kolkata.", [("save_caller_details", {"name": s["name"]}), ("remember", {"key": "city", "value": ["Kolkata"], "quote": "New Town, Kolkata"}), ("remember", {"key": "localities", "value": ["New Town"], "quote": "New Town"}), ("remember", {"key": "bedrooms", "value": s["bhk"], "quote": f"{s['bhk']} bedroom flat"})],
               lambda _r: f"Thank you, {first}. What budget do you have in mind, and what matters most to you?")
    found = await turn(f"My budget is {s['words']}. {s['why']}", [("remember", {"key": "budget", "value": s["budget"], "quote": s["words"]}), ("search_properties", {})],
                       lambda r: f"{r[1]['records'][0]['title']} fits. It is {r[1]['records'][0]['size']} at {r[1]['records'][0]['price']}. Would you like to know more about it?")
    homes = found[1]["records"]
    if s["pick"] and len(homes) > 1:
        await turn("I would prefer something else.", [("not_interested", {"property_id": homes[0]["id"], "reason": "Wants to compare another floor"})], lambda _r: f"That is fine. {homes[1]['title']} is {homes[1]['price']}.")
        home = homes[1]
    else:
        home = homes[0]
    times = await turn("That sounds good. Can I see it?", [("property_details", {"property_id": home["id"]}), ("visit_times", {"property_id": home["id"]})],
                       lambda r: f"Yes, there are open times. How about {r[1]['times'][min(s['pick'], len(r[1]['times']) - 1)]['time']}?")
    when = times[1]["times"][min(s["pick"], len(times[1]["times"]) - 1)]
    await turn("Yes, that time works.", [("request_visit", {"property_id": home["id"], "starts_at": when["starts_at"]})],
               lambda r: f"I have asked the team for {r[0]['time']}. They will confirm it with you.")
    async with tx(ws) as t:
        c = await t.get("calls", call["id"], lock=True)
        assert c
        await tel.finish(t, c, "ended", 250, "simulated call")
        visit = await t.val("select id from meetings where contact_id=%(c)s and kind='site_visit' order by created_at desc limit 1", c=conv["contact_id"])
    await drain()
    return {"call": call["id"], "conversation": conv["id"], "contact": conv["contact_id"], "visit": visit, "home": home["title"], "time": when["time"]}


async def status(ws: Any) -> dict[str, Any]:
    async with tx(ws) as t:
        return {n: await t.val(q) for n, q in {"projects": "select count(*) from re_projects", "units": "select count(*) from re_units", "available": "select count(*) from re_units where availability='available'", "price records": "select count(*) from re_unit_prices", "status records": "select count(*) from re_unit_status", "open visit times": "select count(*) from re_visit_slots where starts_at>now()",
                                                         "approved documents": "select count(*) from documents where status='verified'", "people": "select count(*) from memberships", "calls": "select count(*) from calls", "visits": "select count(*) from meetings where kind='site_visit'", "visits to confirm": "select count(*) from meetings where kind='site_visit' and status='requested'"}.items()}


async def run(what: str) -> None:
    try:
        if what == "ensure":
            url = guard()
            reset_token = os.environ.get("DEMO_RESET_ON_START", "").strip()
            if reset_token:
                # A token is a one-time reset instruction. Persist only its digest so
                # Render restarts cannot repeatedly erase the demo after it succeeds.
                digest = hashlib.sha256(reset_token.encode()).hexdigest()
                with psycopg.connect(url) as c:
                    c.execute("create table if not exists estara_demo_reset_runs (token_hash text primary key, completed_at timestamptz not null default now())")
                    done = c.execute("select 1 from estara_demo_reset_runs where token_hash=%s", (digest,)).fetchone()
                if not done:
                    ws = await reset()
                    with psycopg.connect(url) as c:
                        c.execute("insert into estara_demo_reset_runs (token_hash) values (%s) on conflict do nothing", (digest,))
                    print("The one-time demo reset completed:", ", ".join(f"{v} {k}" for k, v in (await status(ws)).items()))
                    print("Demo accounts use DEMO_PASSWORD. Remove DEMO_RESET_ON_START from Render now.")
                else:
                    print("This DEMO_RESET_ON_START token has already completed; leaving demo data unchanged.")
                return
            with psycopg.connect(url) as c:
                count = c.execute("select count(*) from workspaces").fetchone()[0]
            if count == 0:
                ws = await reset()
                print("The demo was initialized:", ", ".join(f"{v} {k}" for k, v in (await status(ws)).items()))
                print("Demo accounts use DEMO_PASSWORD.")
            else:
                print("The demo database is already initialized; leaving its data unchanged.")
            return
        if what == "reset":
            ws = await reset()
            print("The demo is ready:", ", ".join(f"{v} {k}" for k, v in (await status(ws)).items()))
            print("Sign in as", ", ".join(f"{k}@{DOMAIN}" for k, _, _ in PEOPLE), "with DEMO_PASSWORD.")
            return
        guard()
        async with tx() as t:
            ids = [r["app_all_workspaces"] for r in await t.all("select app_all_workspaces()")]
        if not ids:
            raise Refuse("There is no demo yet. Run: python -m estara.demo reset")
        if what == "call":
            async with tx(ids[0]) as t:
                n = await t.val("select count(*) from calls where provider='demo'")
            r = await play(ids[0], n)
            print(f"Simulated call finished. A visit to {r['home']} on {r['time']} is waiting for staff to confirm.")
        print(", ".join(f"{v} {k}" for k, v in (await status(ids[0])).items()))
    finally:
        await db.close()


if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in ("ensure", "reset", "call", "check"):
        raise SystemExit("Usage: python -m estara.demo ensure | reset | call | check")
    asyncio.run(run(sys.argv[1]))
