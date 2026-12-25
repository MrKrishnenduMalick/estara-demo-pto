"""The demo runs as its own programme against its own database, exactly as a presenter would use it."""
import os
import re
import subprocess
import sys

import psycopg

from .conftest import ADMIN, NAME, fresh

URL = re.sub(r"/[^/]*$", f"/{NAME}_demo", ADMIN)
ENV = {**os.environ, "MIGRATION_DATABASE_URL": URL, "DATABASE_URL": re.sub(r"//[^@]*@", "//estara_app:apppass@", URL), "DEMO_MODE": "true", "DEMO_PASSWORD": "a demo password", "STORAGE_DIR": "/tmp/estara-demo-files", "ENVIRONMENT": "test"}


def demo(what, **env):
    return subprocess.run([sys.executable, "-W", "ignore", "-m", "estara.demo", what], env={**ENV, **env}, capture_output=True, text=True, timeout=120)


def test_the_demo_resets_plays_a_call_and_refuses_other_databases():
    fresh("demo")
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], env=ENV, check=True, capture_output=True)
    assert "DEMO_MODE" in demo("reset", DEMO_MODE="").stderr and "DEMO_PASSWORD" in demo("reset", DEMO_PASSWORD="short").stderr
    r = demo("reset"); assert r.returncode == 0, r.stderr[-800:]
    start = r.stdout.splitlines()[0]; assert "1 projects, 40 units, 26 available" in start and "1 visits to confirm" in start and "1 approved documents" in start
    r = demo("call"); assert r.returncode == 0 and "waiting for staff to confirm" in r.stdout, r.stderr[-800:]
    with psycopg.connect(URL) as c:
        def one(q): return c.execute(q).fetchone()[0]
        assert one("select count(*) from calls where direction='inbound'") == 3 and one("select count(*) from meetings where status='requested'") == 2 and one("select count(*) from meetings where confirmed_by_user_id is not null") == 1
        assert one("select count(*) from claim_checks where verdict='blocked'") == 0 and one("select count(distinct price) from re_units") > 20 and one("select count(*) from re_unit_status") > 80
        assert one("select count(*) from leads l join lead_sources s on s.id=l.source_id and s.key='inbound_call'") == 3
        c.execute("update re_units set price=1, availability='sold'"); c.execute("delete from re_site_visits")
    r = demo("reset"); assert r.stdout.splitlines()[0] == start  # whatever was done to it, it comes back the same
    with psycopg.connect(URL) as c:
        c.execute("insert into workspaces (name,slug,data_key_enc) values ('A real client','real','k')")
    r = demo("reset"); assert r.returncode != 0 and "not the demo" in r.stderr
    with psycopg.connect(URL) as c:
        assert c.execute("select count(*) from workspaces").fetchone()[0] == 2
