import uuid

import psycopg
import pytest

from estara.platform import jobs
from estara.platform.db import tx
from estara.platform.jobs import enqueue

from .conftest import OWNER


async def test_every_tenant_table_is_isolated(workspace):
    """Reads and writes across workspaces fail in the database itself, whatever the code above it does."""
    a, b = await workspace(), await workspace()
    with psycopg.connect(OWNER) as c:
        tables = [r[0] for r in c.execute("select table_name from information_schema.columns where table_schema='public' and column_name='workspace_id' and table_name<>'_tenant'")]
        deferred = {r[0] for r in c.execute("select name from deferred_tables")}
        weak = c.execute("select relname from pg_class where relkind='r' and relnamespace='public'::regnamespace and not relrowsecurity").fetchall()
        unforced = c.execute("select relname from pg_class where relkind='r' and relnamespace='public'::regnamespace and not relforcerowsecurity and relname = any(%s)", (tables,)).fetchall()
        role = c.execute("select rolsuper, rolbypassrls from pg_roles where rolname='estara_app'").fetchone()
        owned = c.execute("select count(*) from pg_class k join pg_roles r on r.oid=k.relowner where r.rolname='estara_app'").fetchone()[0]
    assert len(tables) > 85 and not weak and not unforced and role == (False, False) and owned == 0
    async with tx(b.ws) as t:
        for name in set(tables) - deferred:
            assert await t.val(f"select count(*) from {name} where workspace_id = %(a)s", a=a.ws) == 0, name
    async with tx() as t:
        for name in set(tables) - deferred:
            assert await t.val(f"select count(*) from {name}") == 0, name
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        async with tx(b.ws) as t:
            await t.insert("teams", workspace_id=uuid.UUID(str(a.ws)), name="x")
    # A link into another workspace is refused even when its id is known.
    ct = await a.post("/v1/contacts", {"full_name": "Secret", "phone": "+919830000001"})
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        async with tx(b.ws) as t:
            await t.insert("notes", contact_id=ct["id"], body="x", author="x")


async def test_other_workspaces_records_look_missing(workspace):
    a, b = await workspace(), await workspace()
    ct = await a.post("/v1/contacts", {"full_name": "Asha", "phone": "9830011111"})
    await b.get(f"/v1/r/contacts/{ct['id']}", 404)
    await b.patch(f"/v1/r/contacts/{ct['id']}", {"city": "x"}, 404)
    b.ws = a.ws
    await b.get("/v1/r/contacts", 403)


async def test_roles_and_record_scope(workspace, join):
    o = await workspace()
    g1, g2, m, v = await join(o, "agent"), await join(o, "agent"), await join(o, "manager"), await join(o, "viewer")
    mine = await g1.post("/v1/contacts", {"full_name": "Mine", "phone": "9830022221"})
    assert mine["owner_id"] == g1.mid
    await g2.get(f"/v1/r/contacts/{mine['id']}", 404)
    await g2.post("/v1/r/notes", {"contact_id": mine["id"], "body": "peek"}, 404)
    assert (await g2.get("/v1/r/contacts"))["total"] == 0
    assert (await m.get("/v1/r/contacts"))["total"] == 1
    await g2.post("/v1/contacts", {"full_name": "Mine", "phone": "9830022221"}, 409)
    await v.post("/v1/contacts", {"full_name": "No", "phone": "9830022222"}, 403)
    await g1.get("/v1/r/contacts/export.csv", 403)
    await m.get("/v1/audit", 403)
    await m.post("/v1/invitations", {"email": "x@test.example.com", "role": "owner"}, 403)
    adm = await join(o, "admin")
    await adm.post("/v1/invitations", {"email": "x@test.example.com", "role": "owner"}, 403)
    owner_row = next(x for x in await o.get("/v1/members") if x["role"] == "owner")
    await adm.patch(f"/v1/members/{owner_row['id']}", {"active": False}, 403)
    await o.patch(f"/v1/members/{owner_row['id']}", {"active": False}, 409)
    assert any(x["action"] == "contacts.create" for x in await adm.get("/v1/audit"))


async def test_sign_in_rules(http, new_user):
    u = await new_user("signin@test.example.com")
    for i in range(8):
        r = await http.post("/v1/auth/login", json={"email": u.email, "password": "wrong"}, headers={"x-forwarded-for": f"6.6.6.{i}, 9.9.9.9"})
        assert r.status_code == 401
    # Inventing extra addresses does not reset the counter...
    r = await http.post("/v1/auth/login", json={"email": u.email, "password": "wrong"}, headers={"x-forwarded-for": "7.7.7.7, 9.9.9.9"})
    assert r.status_code == 429
    # ...and the real person, elsewhere, is not locked out.
    r = await http.post("/v1/auth/login", json={"email": u.email, "password": "correct horse battery"}, headers={"x-forwarded-for": "8.8.8.8"})
    assert r.status_code == 200
    s = r.json()
    u.token = s["access_token"]
    assert (await u.get("/v1/auth/me"))["email"] == u.email
    await u.post("/v1/auth/logout")
    await u.get("/v1/auth/me", 401)
    assert (await http.post("/v1/auth/refresh", json={"refresh_token": s["refresh_token"]})).status_code == 401


async def test_secrets_never_come_back(workspace, slot):
    o = await workspace()
    key = "gsk_very_secret_value_9876"
    s = await slot(o, 1, key=key)
    assert key not in str(s) and s["key_hint"] == "…9876" and "key_enc" not in s
    i = await o.post("/v1/integrations", {"provider": "vobiz", "secrets": {"auth_id": "MA_123456789", "auth_token": "tok_secret_abcdef"}})
    assert "tok_secret" not in str(i) and "secrets_enc" not in i
    assert "tok_secret" not in str(await o.get("/v1/audit"))
    with psycopg.connect(OWNER) as c:
        dump = str(c.execute("select key_enc from llm_slots").fetchall()) + str(c.execute("select secrets_enc, hints from integrations").fetchall())
    assert key not in dump and "tok_secret" not in dump
    # A saved key is never sent to a new address.
    await o.put("/v1/llm/slots", {"slot_no": 1, "provider": "openai", "label": "x", "models": ["m"]}, 422)
    await o.put("/v1/llm/slots", {"slot_no": 2, "provider": "openai_compatible", "label": "x", "api_key": "12345678", "models": ["m"], "base_url": "https://169.254.169.254/v1"}, 422)
    await o.put("/v1/llm/slots", {"slot_no": 11, "provider": "groq", "label": "x", "api_key": "12345678", "models": ["m"]}, 422)


async def test_jobs_run_once_retry_and_stop(workspace, work):
    o = await workspace()
    seen = []

    @jobs.job("test.flaky")
    async def flaky(ws, p):
        seen.append(p["n"])
        if p["n"] == 2:
            raise RuntimeError("no")
    async with tx(o.ws) as t:
        for _ in range(3):
            await enqueue(t, "test.flaky", {"n": 1}, key="same")
        await enqueue(t, "test.flaky", {"n": 2}, max_attempts=2)
    await work()
    async with tx(o.ws) as t:
        await t.run("update jobs set run_at=now() where status='queued'")
    await work()
    assert seen.count(1) == 1 and seen.count(2) == 2
    async with tx(o.ws) as t:
        assert await t.val("select status from jobs where payload->>'n'='2'") == "failed"


async def test_support_access_needs_the_workspace_and_is_read_only(workspace, root):
    o = await workspace()
    root = await root()
    assert any(w["id"] == o.ws for w in await root.get("/v1/platform/workspaces"))
    root.ws = o.ws
    await root.get("/v1/r/contacts", 403)
    await o.post("/v1/support-access", {"email": root.email, "reason": "Checking a failed import"})
    await root.get("/v1/r/contacts")
    await root.post("/v1/contacts", {"full_name": "x", "phone": "9830033333"}, 403)
    # Workspace revocation and expiry both close the support session immediately.
    async with tx(o.ws) as t:
        await t.run("update support_access set revoked_at=now()")
    await root.get("/v1/r/contacts", 403)
    await o.post("/v1/support-access", {"email": root.email, "reason": "Checking expiry enforcement"})
    async with tx(o.ws) as t:
        await t.run("update support_access set expires_at=now()-interval '1 minute' where revoked_at is null")
    await root.get("/v1/r/contacts", 403)
    await o.get("/v1/platform/workspaces", 403)


async def test_crud_refuses_unknown_things(workspace):
    o = await workspace()
    await o.get("/v1/r/users", 404)
    await o.get("/v1/r/contacts?workspace_id=1", 422)
    await o.get("/v1/r/contacts?order=id;drop", 422)
    ct = await o.post("/v1/contacts", {"full_name": "A", "phone": "9830044444"})
    await o.patch(f"/v1/r/contacts/{ct['id']}", {"workspace_id": str(uuid.uuid4())}, 422)
    await o.post("/v1/r/tasks", {"title": "x", "status": "nonsense"}, 422)
    await o.post("/v1/r/tasks", {"title": ""}, 422)
    await o.post("/v1/r/projects", {"name": "P", "city": "K"})
    await o.post("/v1/r/projects", {"name": "P", "city": "K"}, 409)


async def test_public_supabase_roles_have_nothing():
    """On Supabase the anon and authenticated roles exist before our migrations. They must gain no access."""
    with psycopg.connect(OWNER, autocommit=True) as c:
        for r in ("anon", "authenticated"):
            c.execute(f"do $$ begin create role {r}; exception when duplicate_object then null; end $$")
        fns = c.execute("select p.proname from pg_proc p where p.pronamespace='public'::regnamespace and p.proname like 'app\\_%' and has_function_privilege('anon', p.oid, 'execute')").fetchall()
        tabs = c.execute("select table_name from information_schema.role_table_grants where grantee in ('anon','authenticated') and table_schema='public'").fetchall()
    assert not fns and not tabs


async def test_supabase_sign_in(http, monkeypatch):
    """Our API passes sign-in to Supabase, checks its tokens itself, and trusts the admin list only for proven emails."""
    import time

    import httpx
    import jwt
    from pydantic import SecretStr

    from estara.identity import auth
    from estara.platform.config import settings
    s, secret, seen = settings(), "supabase-secret-supabase-secret-1", []

    def tok(email, sub, verified=True, exp=600, key=secret):
        return jwt.encode({"sub": sub, "email": email, "aud": "authenticated", "exp": time.time() + exp, "aal": "aal1", "user_metadata": {"full_name": "Supa", "email_verified": verified}}, key, "HS256")

    def supa(r):
        seen.append((r.method, r.url.path + "?" + r.url.query.decode()))
        if b"wrong" in r.content:
            return httpx.Response(400, json={"error_description": "Invalid login credentials"})
        if r.url.path.endswith("/user"):
            bearer = r.headers.get("authorization", "").removeprefix("Bearer ")
            subject = jwt.decode(bearer, secret, algorithms=["HS256"], audience="authenticated")["sub"]
            if subject == "s2":
                return httpx.Response(200, json={"id": "s2", "email": "chief@x.example.com", "email_confirmed_at": "2026-01-01T00:00:00Z", "factors": [{"id": "f1", "status": "verified"}]})
            if subject == "s3":
                return httpx.Response(200, json={"id": "s3", "email": "boss@x.example.com", "email_confirmed_at": None})
            return httpx.Response(200, json={"id": "s1", "email": "supa@x.example.com", "email_confirmed_at": None, "factors": [{"id": "f1", "status": "verified"}]})
        return httpx.Response(200, json={"access_token": tok("supa@x.example.com", "s1"), "refresh_token": "r"})
    monkeypatch.setattr(auth, "TRANSPORT", httpx.MockTransport(supa))
    for k, v in {"auth_provider": "supabase", "supabase_url": "https://p.supabase.co", "supabase_jwt_secret": SecretStr(secret), "platform_admin_emails": "boss@x.example.com,chief@x.example.com"}.items():
        monkeypatch.setattr(s, k, v)
    r = await http.post("/v1/auth/login", json={"email": "supa@x.example.com", "password": "pw"}, headers={"x-forwarded-for": "3.3.3.3"})
    h = {"authorization": "Bearer " + r.json()["access_token"]}
    me = (await http.get("/v1/auth/me", headers=h)).json()
    assert me["email"] == "supa@x.example.com" and me["full_name"] == "Supa" and seen[0] == ("POST", "/auth/v1/token?grant_type=password")
    assert (await http.post("/v1/auth/login", json={"email": "supa@x.example.com", "password": "wrong"}, headers={"x-forwarded-for": "3.3.3.3"})).status_code == 401
    assert (await http.get("/v1/auth/mfa/factors", headers=h)).json()["factors"][0]["id"] == "f1"
    assert (await http.get("/v1/auth/mfa/../admin/users", headers=h)).status_code == 404
    for bad in (tok("supa@x.example.com", "s1", exp=-10), tok("supa@x.example.com", "s1", key="x" * 32), tok("supa@x.example.com", "someone-else")):
        assert (await http.get("/v1/auth/me", headers={"authorization": f"Bearer {bad}"})).status_code == 401
    # A forged, user-editable email_verified flag must not grant platform admin.
    forged = jwt.encode({"sub": "s3", "email": "boss@x.example.com", "aud": "authenticated", "exp": time.time() + 600, "aal": "aal1", "user_metadata": {"full_name": "Supa", "email_verified": True}}, secret, "HS256")
    r = await http.get("/v1/auth/me", headers={"authorization": "Bearer " + forged})
    assert r.json()["is_platform_admin"] is False
    # The trusted Supabase Auth user record confirms the allowlisted address.
    confirmed = jwt.encode({"sub": "s2", "email": "chief@x.example.com", "aud": "authenticated", "exp": time.time() + 600, "aal": "aal1", "user_metadata": {"full_name": "Supa", "email_verified": False}}, secret, "HS256")
    r = await http.get("/v1/auth/me", headers={"authorization": "Bearer " + confirmed})
    assert r.json()["is_platform_admin"] is True
    assert (await http.post("/v1/auth/recover", json={"email": "supa@x.example.com"})).status_code == 200


def test_production_refuses_unsafe_settings():
    from estara.platform.config import Settings
    good = {
        "environment": "production",
        "master_keys": "m" * 40,
        "session_secret": "s" * 40,
        "auth_provider": "supabase",
        "supabase_url": "https://p.supabase.co",
        "supabase_anon_key": "anon-test-key",
        "supabase_service_key": "service-test-key",
        "public_api_url": "https://api.example.com",
        "public_voice_url": "https://voice.example.com",
        "public_web_url": "https://app.example.com",
        "cors_origins": "https://app.example.com",
    }
    Settings(**good)
    for k, v in (
        ("master_keys", "short"),
        ("session_secret", ""),
        ("auth_provider", "local"),
        ("supabase_url", ""),
        ("supabase_anon_key", ""),
        ("supabase_service_key", ""),
        ("public_api_url", "http://x"),
        ("public_voice_url", "http://voice.example.com"),
        ("public_web_url", "http://app.example.com"),
        ("cors_origins", "*"),
        ("cors_origins", "https://app.example.com,http://localhost:3000"),
    ):
        with pytest.raises(ValueError):
            Settings(**{**good, k: v})


async def test_administrators_can_be_made_to_use_two_steps(workspace, join, monkeypatch):
    from estara.identity import auth
    from estara.platform.config import settings
    o = await workspace(); a = await join(o, "agent"); real = auth.verify

    async def one_step(tok): return {**await real(tok), "mfa": False}
    monkeypatch.setattr(settings(), "require_mfa_for_admins", True); await o.get("/v1/workspace")
    monkeypatch.setattr(auth, "verify", one_step)
    assert (await o.get("/v1/workspace", 403))["code"] == "mfa_required"; await a.get("/v1/workspace")


async def test_master_key_rotation(workspace, monkeypatch):
    from pydantic import SecretStr

    from estara.platform import security
    from estara.platform.config import settings
    o = await workspace()
    async with tx(o.ws) as t:
        sealed = await security.seal(t, {"k": "v"})
        old = settings().master_keys.get_secret_value()
        monkeypatch.setattr(settings(), "master_keys", SecretStr("a-brand-new-key-a-brand-new-key-1," + old))
        assert await security.unseal(t, sealed) == {"k": "v"}
        await security.rewrap(t)
        monkeypatch.setattr(settings(), "master_keys", SecretStr("a-brand-new-key-a-brand-new-key-1"))
        assert await security.unseal(t, sealed) == {"k": "v"}
        await t.run("select 1")
        monkeypatch.setattr(settings(), "master_keys", SecretStr("a-brand-new-key-a-brand-new-key-1," + old))
        await security.rewrap(t)
