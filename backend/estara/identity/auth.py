"""Sign-in. Supabase Auth in production (password reset, email confirmation, two-step sign-in);
`local` keeps the same screens working on a developer machine or in tests."""
from __future__ import annotations

import time
from typing import Any

import httpx
import jwt
from argon2 import PasswordHasher
from argon2.exceptions import Argon2Error
from fastapi import APIRouter, Request
from pydantic import BaseModel, EmailStr, Field

from ..platform.config import settings
from ..platform.db import tx
from ..platform.errors import Problem
from ..platform.web import Me, client_ip, limit

_ph = PasswordHasher()
_jwks: jwt.PyJWKClient | None = None
router = APIRouter(prefix="/v1/auth", tags=["auth"])
TRANSPORT: httpx.AsyncBaseTransport | None = None  # tests replace Supabase here


async def _supabase(method: str, path: str, token: str = "", **kw: Any) -> dict[str, Any]:
    s = settings()
    key = s.supabase_anon_key.get_secret_value()
    async with httpx.AsyncClient(timeout=15, transport=TRANSPORT) as http:
        try:
            r = await http.request(method, f"{s.supabase_url.rstrip('/')}/auth/v1/{path}", headers={"apikey": key, "Authorization": f"Bearer {token or key}"}, **kw)
        except httpx.HTTPError:
            raise Problem(502, "The sign-in service cannot be reached") from None
    body = r.json() if r.content else {}
    if r.status_code >= 400:
        raise Problem(401 if r.status_code in (400, 401, 403) else r.status_code, body.get("msg") or body.get("error_description") or "Sign-in failed")
    return body


async def verify(token: str) -> dict[str, Any]:
    s = settings()
    try:
        if s.auth_provider == "local":
            claims = jwt.decode(token, s.session_secret.get_secret_value(), algorithms=["HS256"], audience="estara", issuer="estara-local")
        elif secret := s.supabase_jwt_secret.get_secret_value():
            claims = jwt.decode(token, secret, algorithms=["HS256"], audience="authenticated")
        else:
            global _jwks
            _jwks = _jwks or jwt.PyJWKClient(f"{s.supabase_url.rstrip('/')}/auth/v1/.well-known/jwks.json", cache_keys=True)
            claims = jwt.decode(token, _jwks.get_signing_key_from_jwt(token).key, algorithms=["RS256", "ES256"], audience="authenticated")
    except jwt.PyJWTError:
        raise Problem(401, "Your session has ended. Sign in again.") from None
    async with tx() as t:
        if s.auth_provider == "local":
            u = await t.one("select * from app_user_by_id(%(i)s)", i=claims["sub"])
            if not u or u["token_version"] != claims.get("v"):
                raise Problem(401, "Your session has ended. Sign in again.")
        else:
            if not claims.get("email"):
                raise Problem(401, "This account has no email address")
            u = await t.one("select * from app_user_by_subject(%(i)s)", i=claims["sub"])
            if not u:
                meta = claims.get("user_metadata") or {}
                u = await t.one("select * from app_save_user(%(e)s,%(n)s,%(s)s,null)", e=claims["email"], n=meta.get("full_name", ""), s=claims["sub"])
            if not u or u["auth_subject"] != claims["sub"]:
                raise Problem(401, "This email belongs to a different account")
    u["mfa"] = claims.get("aal") == "aal2" or s.auth_provider == "local"
    admins = {e.strip().lower() for e in s.platform_admin_emails.split(",") if e.strip()}
    # Supabase user_metadata is user-editable; only the Auth user record is trusted
    # to establish email confirmation for an allowlisted platform administrator.
    proved = s.auth_provider == "local"
    if s.auth_provider == "supabase" and u["email"].strip().lower() in admins:
        auth_user = await _supabase("GET", "user", token)
        proved = (
            str(auth_user.get("id") or "") == str(claims["sub"])
            and str(auth_user.get("email") or "").strip().lower() == u["email"].strip().lower()
            and bool(auth_user.get("email_confirmed_at"))
        )
    u["is_platform_admin"] = u["is_platform_admin"] or (proved and u["email"].strip().lower() in admins)
    return u


def _session(u: dict[str, Any]) -> dict[str, Any]:
    s, now = settings(), int(time.time())
    claims = {"sub": str(u["id"]), "v": u["token_version"], "aud": "estara", "iss": "estara-local", "iat": now}
    secret = s.session_secret.get_secret_value()
    return {"access_token": jwt.encode({**claims, "exp": now + s.session_minutes * 60}, secret, "HS256"),
            "refresh_token": jwt.encode({**claims, "aud": "refresh", "exp": now + 7 * 86400}, secret, "HS256"), "expires_in": s.session_minutes * 60}


class Login(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=200)


class Signup(Login):
    password: str = Field(min_length=12, max_length=200)
    full_name: str = Field(min_length=1, max_length=120)


@router.get("/config")
async def config() -> dict[str, Any]:
    s = settings()
    return {"provider": s.auth_provider, "allow_signup": s.allow_signup, "mode": s.deployment_mode}


@router.post("/signup")
async def signup(b: Signup, request: Request) -> dict[str, Any]:
    s = settings()
    await limit(f"signup:{client_ip(request)}", 10, 3600)
    if not s.allow_signup:
        raise Problem(403, "Accounts are created by invitation here")
    return await create_account(b)


async def create_account(b: Signup) -> dict[str, Any]:
    if settings().auth_provider == "supabase":
        r = await _supabase("POST", "signup", json={"email": b.email, "password": b.password, "data": {"full_name": b.full_name}})
        return r if r.get("access_token") else {"confirm_email": True}
    async with tx() as t:
        if await t.one("select id from app_user_by_email(%(e)s)", e=b.email):
            raise Problem(409, "That email already has an account")
        u = await t.one("select * from app_save_user(%(e)s,%(n)s,null,%(h)s)", e=b.email, n=b.full_name, h=_ph.hash(b.password))
    assert u
    return _session(u)


@router.post("/login")
async def login(b: Login, request: Request) -> dict[str, Any]:
    ip = client_ip(request)
    await limit(f"login:{ip}", 30, 600)
    # Per email *and* address: a stranger guessing passwords cannot lock the real person out.
    await limit(f"login:{b.email.lower()}:{ip}", 8, 600)
    if settings().auth_provider == "supabase":
        return await _supabase("POST", "token?grant_type=password", json={"email": b.email, "password": b.password})
    async with tx() as t:
        u = await t.one("select * from app_user_by_email(%(e)s)", e=b.email)
        try:
            ok = bool(u and u["password_hash"]) and _ph.verify(u["password_hash"], b.password)
        except Argon2Error:
            ok = False
        if not ok:
            raise Problem(401, "Wrong email or password")
        await t.run("select app_touch_login(%(i)s)", i=u["id"])
    return _session(u)


class Refresh(BaseModel):
    refresh_token: str


@router.post("/refresh")
async def refresh(b: Refresh) -> dict[str, Any]:
    if settings().auth_provider == "supabase":
        return await _supabase("POST", "token?grant_type=refresh_token", json={"refresh_token": b.refresh_token})
    try:
        c = jwt.decode(b.refresh_token, settings().session_secret.get_secret_value(), algorithms=["HS256"], audience="refresh", issuer="estara-local")
    except jwt.PyJWTError:
        raise Problem(401, "Your session has ended. Sign in again.") from None
    async with tx() as t:
        u = await t.one("select * from app_user_by_id(%(i)s)", i=c["sub"])
    if not u or u["token_version"] != c["v"]:
        raise Problem(401, "Your session has ended. Sign in again.")
    return _session(u)


class Email(BaseModel):
    email: EmailStr


@router.post("/recover")
async def recover(b: Email, request: Request) -> dict[str, Any]:
    await limit(f"recover:{client_ip(request)}", 5, 3600)
    if settings().auth_provider != "supabase":
        raise Problem(501, "Password reset by email needs Supabase Auth, which is not configured here")
    await _supabase("POST", f"recover?redirect_to={settings().public_web_url}/reset", json={"email": b.email})
    return {"ok": True}


class NewPassword(BaseModel):
    password: str = Field(min_length=12, max_length=200)
    current: str = ""


@router.post("/password")
async def change_password(b: NewPassword, c: Me, request: Request) -> dict[str, Any]:
    if settings().auth_provider == "supabase":
        await _supabase("PUT", "user", request.headers["authorization"][7:], json={"password": b.password})
        return {"ok": True}
    try:
        _ph.verify(c.user["password_hash"], b.current)
    except Argon2Error:
        raise Problem(403, "The current password is wrong") from None
    async with tx() as t:
        await t.run("select app_set_password(%(i)s,%(h)s)", i=c.user["id"], h=_ph.hash(b.password))
        return _session(await t.one("select * from app_user_by_id(%(i)s)", i=c.user["id"]))


@router.post("/logout")
async def logout(c: Me, request: Request) -> dict[str, Any]:
    if settings().auth_provider == "supabase":
        await _supabase("POST", "logout", request.headers["authorization"][7:])
    async with tx() as t:
        await t.run("select app_revoke_sessions(%(i)s)", i=c.user["id"])
    return {"ok": True}


@router.api_route("/mfa/{path:path}", methods=["GET", "POST", "DELETE"])
async def mfa(path: str, c: Me, request: Request) -> dict[str, Any]:
    """Two-step sign-in: list, enrol, challenge, verify and remove factors in Supabase Auth."""
    if settings().auth_provider != "supabase":
        raise Problem(501, "Two-step sign-in needs Supabase Auth, which is not configured here")
    import re
    if not re.fullmatch(r"factors(/[0-9a-f-]{36}(/(challenge|verify))?)?", path):
        raise Problem(404, "Not found")
    tok = request.headers["authorization"][7:]
    if path == "factors" and request.method == "GET":
        return {"factors": (await _supabase("GET", "user", tok)).get("factors") or []}
    return await _supabase(request.method, path, tok, json=(await request.json()) if await request.body() else {})


@router.get("/me")
async def me(c: Me) -> dict[str, Any]:
    async with tx() as t:
        ws = await t.all("select * from app_memberships(%(u)s)", u=c.user["id"])
    return {"id": c.user["id"], "email": c.user["email"], "full_name": c.user["full_name"], "mfa": c.user["mfa"], "is_platform_admin": c.user["is_platform_admin"], "workspaces": ws}
