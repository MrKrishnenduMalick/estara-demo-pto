import os
import re

import httpx
import psycopg
import pytest

from .fake_model import Model

ADMIN = os.environ.get("TEST_ADMIN_DATABASE_URL", "postgresql://postgres:postgres@localhost/postgres")
NAME = os.environ.get("TEST_DB_NAME", "estara_test")
OWNER = re.sub(r"/[^/]*$", f"/{NAME}", ADMIN)
os.environ |= {"ENVIRONMENT": "test", "DATABASE_URL": re.sub(r"//[^@]*@", "//estara_app:apppass@", OWNER), "MIGRATION_DATABASE_URL": OWNER, "APP_DB_PASSWORD": "apppass", "STORAGE_DIR": "/tmp/estara-test-files", "PLATFORM_ADMIN_EMAILS": "root@admin.example.com", "TRUSTED_PROXY_HOPS": "1", "PUBLIC_VOICE_URL": "http://voice.test", "PUBLIC_API_URL": "http://api.test"}


def fresh(name):
    """An empty database beside the main test one, made from the same template."""
    with psycopg.connect(ADMIN, autocommit=True) as c:
        c.execute(f"drop database if exists {NAME}_{name} with (force)")
        c.execute(f"create database {NAME}_{name}" + (f" template {t}" if (t := os.environ.get("TEST_DB_TEMPLATE")) else ""))
    return re.sub(r"/[^/]*$", f"/{NAME}_{name}", ADMIN)


@pytest.fixture(scope="session", autouse=True)
def database():
    with psycopg.connect(ADMIN, autocommit=True) as c:
        c.execute(f"drop database if exists {NAME} with (force)")
        c.execute(f"create database {NAME}" + (f" template {t}" if (t := os.environ.get("TEST_DB_TEMPLATE")) else ""))
    from alembic import command
    from alembic.config import Config
    command.upgrade(Config("alembic.ini"), "head")


MODEL = Model()


@pytest.fixture
def model():
    MODEL.reset()
    return MODEL


@pytest.fixture(scope="session")
async def app():
    from estara.entrypoints.api import app
    from estara.llm import gateway
    from estara.platform import db
    gateway.TRANSPORT = httpx.MockTransport(MODEL)
    yield app
    await gateway.close()
    await db.close()


class User:
    def __init__(self, http, token, ws=None):
        self.http, self.token, self.ws = http, token, ws

    async def __call__(self, method, path, status=200, **kw):
        h = {"authorization": f"Bearer {self.token}", **({"x-workspace-id": str(self.ws)} if self.ws else {}), **kw.pop("headers", {})}
        r = await self.http.request(method, path, headers=h, **kw)
        assert r.status_code == status, f"{method} {path}: {r.status_code} {r.text[:600]}"
        return r.json() if "json" in r.headers.get("content-type", "") else r

    async def get(self, p, status=200, **kw):
        return await self("GET", p, status, **kw)

    async def post(self, p, json=None, status=200, **kw):
        return await self("POST", p, status, **({"json": json} if json is not None else {}), **kw)

    async def patch(self, p, json, status=200):
        return await self("PATCH", p, status, json=json)

    async def put(self, p, json, status=200):
        return await self("PUT", p, status, json=json)


N = [0]


@pytest.fixture(autouse=True)
def no_real_carrier(monkeypatch):
    """No test may reach a real telephone company."""
    from estara.telephony import providers
    monkeypatch.setattr(providers, "TRANSPORT", httpx.MockTransport(lambda r: httpx.Response(202, json={})))


@pytest.fixture(scope="session")
async def http(app):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app, raise_app_exceptions=False), base_url="http://api.test") as c:
        yield c


@pytest.fixture
def new_user(http):
    async def make(email=None, ws=None):
        N[0] += 1
        ip = {"x-forwarded-for": f"10.1.{N[0] // 250}.{N[0] % 250}"}
        r = await http.post("/v1/auth/signup", json={"email": email or f"u{N[0]}@test.example.com", "password": "correct horse battery", "full_name": f"User {N[0]}"}, headers=ip)
        assert r.status_code == 200, r.text
        u = User(http, r.json()["access_token"], ws)
        u.email = email or f"u{N[0]}@test.example.com"
        return u
    return make


@pytest.fixture
def workspace(new_user):
    async def make(country="IN"):
        u = await new_user()
        N[0] += 1
        u.ws = (await u.post("/v1/workspaces", {"name": f"Firm {N[0]}", "country": country}))["id"]
        return u
    return make


@pytest.fixture
def join(new_user):
    async def make(owner, role):
        u = await new_user()
        inv = await owner.post("/v1/invitations", {"email": u.email, "role": role})
        await u.post("/v1/invitations/accept", {"token": inv["url"].split("token=")[1]})
        u.ws = owner.ws
        u.mid = next(m["id"] for m in await owner.get("/v1/members") if m["email"] == u.email)
        return u
    return make


@pytest.fixture
def work(app):
    async def run(rounds=6):
        from estara.platform import jobs
        for _ in range(rounds):
            if not await jobs.run_once(50):
                break
    return run


@pytest.fixture
def slot():
    async def make(u, n=1, key=None, **kw):
        return await u.put("/v1/llm/slots", {"slot_no": n, "provider": "groq", "label": f"Groq {n}", "account_label": f"acct{n}", "api_key": key or f"gsk_test_key_{n:04d}", "models": ["openai/gpt-oss-120b"], "priority": n * 10, **kw})
    return make


@pytest.fixture
def root(http, new_user):
    async def make():
        r = await http.post("/v1/auth/login", json={"email": "root@admin.example.com", "password": "correct horse battery"}, headers={"x-forwarded-for": f"10.9.9.{N[0] % 250}"})
        u = User(http, r.json()["access_token"]) if r.status_code == 200 else await new_user("root@admin.example.com")
        u.email = "root@admin.example.com"
        return u
    return make
