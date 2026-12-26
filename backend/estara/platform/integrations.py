"""Connecting outside services: keys are encrypted, tests make a real request, and the result is what is shown."""
from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any

import httpx
from fastapi import APIRouter
from pydantic import BaseModel, Field

from . import security
from .config import settings
from .errors import Problem
from .web import WS

router = APIRouter(prefix="/v1/integrations", tags=["integrations"])
TRANSPORT: httpx.AsyncBaseTransport | None = None
Tester = Callable[[dict[str, Any], dict[str, Any]], Awaitable[str]]
KINDS: dict[str, dict[str, Any]] = {}
TESTERS: dict[str, Tester] = {}


def provider(name: str, kind: str, label: str, secrets: list[str], config: list[str] | None = None, note: str = "", test: Tester | None = None) -> None:
    KINDS[name] = {"kind": kind, "label": label, "secrets": secrets, "config": config or [], "note": note, "testable": bool(test)}
    if test:
        TESTERS[name] = test


async def get_ok(url: str, **kw: Any) -> str:
    async with httpx.AsyncClient(timeout=15, transport=TRANSPORT) as http:
        r = await http.get(url, **kw)
    if r.status_code >= 400:
        raise Problem(502, f"HTTP {r.status_code}: {r.text[:200]}")
    return f"HTTP {r.status_code}"


async def _deepgram(s: dict[str, Any], c: dict[str, Any]) -> str:
    return await get_ok("https://api.deepgram.com/v1/projects", headers={"Authorization": f"Token {s['api_key']}"})


async def _rumik(s: dict[str, Any], c: dict[str, Any]) -> str:
    async with httpx.AsyncClient(timeout=15, transport=TRANSPORT) as http:
        r = await http.post(f"{(c.get('gateway_url') or 'https://silk-api.rumik.ai').rstrip('/')}/v1/tts/ws-connect", json={"text": "init", "model": c.get("model") or "mulberry"}, headers={"Authorization": f"Bearer {s['api_key']}"})
    if r.status_code != 200 or "ws_url" not in r.json():
        raise Problem(502, f"HTTP {r.status_code}: {r.text[:200]}")
    return "HTTP 200, a speech session was issued"


async def _smtp(s: dict[str, Any], c: dict[str, Any]) -> str:
    import aiosmtplib
    port = int(c.get("port") or 587)
    async with aiosmtplib.SMTP(hostname=c["host"], port=port, use_tls=port == 465, start_tls=c.get("start_tls", port != 465), timeout=15) as m:
        if s.get("username"):
            await m.login(s["username"], s["password"])
    return "Signed in to the mail server"


async def _wa(s: dict[str, Any], c: dict[str, Any]) -> str:
    return await get_ok(f"https://graph.facebook.com/{c.get('version') or 'v23.0'}/{c['phone_number_id']}", headers={"Authorization": f"Bearer {s['access_token']}"})


async def _tw(s: dict[str, Any], c: dict[str, Any]) -> str:
    return await get_ok(f"https://api.twilio.com/2010-04-01/Accounts/{c['account_sid']}.json", auth=(c["account_sid"], s["auth_token"]))


provider("deepgram", "voice", "Deepgram (speech to text)", ["api_key"], ["model", "language", "max_concurrent"], "", _deepgram)
provider("rumik", "voice", "Rumik Silk (text to speech)", ["api_key"], ["gateway_url", "model", "max_concurrent"], "Enter how many calls your Rumik plan allows to speak at once (1, 2, 4 or 8) as max_concurrent. Until you do, ESTARA takes one call at a time; further callers wait or are passed to a person.", _rumik)
provider("smtp", "messaging", "Email (SMTP)", ["username", "password"], ["host", "port", "from", "start_tls"], "", _smtp)
provider("whatsapp_cloud", "messaging", "WhatsApp (Meta Cloud API)", ["access_token", "app_secret"], ["phone_number_id", "version"], "Only templates that Meta has approved are sent. Enter the webhook address in Meta's app settings so that replies and STOP are honoured; the verify token is the last part of that address.", _wa)

provider("twilio_sms", "messaging", "SMS (Twilio)", ["auth_token"], ["account_sid", "from"], "Used only when WhatsApp and email are not possible, and only for numbers in the US and Australia. Put the webhook address on the number so that STOP is honoured.", _tw)


def _telephony() -> None:
    from ..telephony.providers import PROVIDERS

    def tester(cls: Any) -> Tester:
        async def run(s: dict[str, Any], c: dict[str, Any]) -> str:
            return await cls(s, c).test()
        return run
    for n, cls in PROVIDERS.items():
        provider(n, "telephony", {"vobiz": "VoBiz", "custom": "Other carrier (Twilio-format gateway)"}.get(n, n.title()), cls.secrets, cls.config, cls.note, tester(cls))


_telephony()


def _out(i: dict[str, Any]) -> dict[str, Any]:
    base = f"{settings().public_voice_url}/hooks/{i['webhook_token']}"
    urls = {}
    if i["kind"] == "telephony":
        urls = {"answer_url": f"{base}/answer", "status_url": f"{base}/status"}
        if i["provider"] == "exotel":
            urls = {"voicebot_url": f"{settings().public_voice_url.replace('http', 'ws', 1)}/exotel/{i['webhook_token']}", "connect_applet_url": f"{base}/transfer", "status_url": f"{base}/status"}
    elif i["provider"] in ("whatsapp_cloud", "twilio_sms"):
        urls = {"webhook_url": f"{settings().public_api_url}/v1/webhooks/{'whatsapp' if i['provider'] == 'whatsapp_cloud' else 'sms'}/{i['webhook_token']}"}
    return {k: v for k, v in i.items() if k not in ("secrets_enc", "webhook_token", "workspace_id")} | {"urls": urls}


@router.get("")
async def list_(c: WS) -> dict[str, Any]:
    c.need("integrations.manage")
    async with c.tx() as t:
        rows = [i for i in await t.all("select * from integrations order by kind, provider, label") if i["provider"] in KINDS]
    return {"items": [_out(i) for i in rows], "providers": KINDS}


class In(BaseModel):
    provider: str
    label: str = Field("default", min_length=1, max_length=60)
    secrets: dict[str, str] = {}
    config: dict[str, Any] = {}


def _check(b: In, old: dict[str, Any] | None) -> None:
    k = KINDS.get(b.provider)
    if not k:
        raise Problem(422, "Unknown provider")
    if bad := set(b.secrets) - set(k["secrets"]) | set(b.config) - set(k["config"]):
        raise Problem(422, f"Unknown fields: {', '.join(sorted(bad))}")
    if not old and (miss := [x for x in k["secrets"] if not b.secrets.get(x)]):
        raise Problem(422, f"Fill in: {', '.join(miss).replace('_', ' ')}", fields=miss)
    if (n := b.config.get("max_concurrent")) not in (None, "") and not (str(n).isdigit() and 1 <= int(n) <= 64):
        raise Problem(422, "max_concurrent is a whole number from 1")
    for f in ("base_url", "gateway_url"):
        if b.config.get(f):
            security.public_url(str(b.config[f]))
    if (d := b.config.get("subdomain")) and not str(d).endswith(".exotel.com"):
        raise Problem(422, "The Exotel address ends in .exotel.com")


@router.post("")
async def create(b: In, c: WS) -> dict[str, Any]:
    c.need("integrations.manage")
    _check(b, None)
    async with c.tx() as t:
        i = await t.insert("integrations", kind=KINDS[b.provider]["kind"], provider=b.provider, label=b.label, secrets_enc=await security.seal(t, b.secrets), hints={k: security.hint(v) for k, v in b.secrets.items()}, config=b.config)
        await c.audit(t, "integration.create", "integrations", i and i["id"], provider=b.provider)
    assert i
    return _out(i)


@router.patch("/{id}")
async def patch(id: uuid.UUID, b: In, c: WS) -> dict[str, Any]:
    c.need("integrations.manage")
    async with c.tx() as t:
        old = await t.get("integrations", id, lock=True)
        if not old or old["provider"] != b.provider:
            raise Problem(404, "Connection not found")
        _check(b, old)
        moved = any(old["config"].get(k) != b.config.get(k) for k in ("base_url", "gateway_url", "host", "subdomain") if k in b.config)
        if moved and not all(b.secrets.get(k) for k in KINDS[b.provider]["secrets"]):
            raise Problem(422, "Enter the keys again when you change the address")
        sec = {**(await security.unseal(t, old["secrets_enc"]) or {}), **{k: v for k, v in b.secrets.items() if v}}
        i = await t.update("integrations", id, label=b.label, config={**old["config"], **b.config}, secrets_enc=await security.seal(t, sec), hints={k: security.hint(v) for k, v in sec.items()}, status="untested", last_error=None)
        await c.audit(t, "integration.update", "integrations", id, provider=b.provider, keys_changed=sorted(k for k, v in b.secrets.items() if v))
    assert i
    return _out(i)


@router.post("/{id}/test")
async def test(id: uuid.UUID, c: WS) -> dict[str, Any]:
    c.need("integrations.manage")
    async with c.tx() as t:
        i = await t.get("integrations", id)
        if not i:
            raise Problem(404, "Connection not found")
        sec = await security.unseal(t, i["secrets_enc"]) or {}
    if i["provider"] not in TESTERS:
        raise Problem(409, "This connection has no test request")
    try:
        said, ok = await TESTERS[i["provider"]](sec, i["config"]), True
    except Problem as e:
        said, ok = e.message, False
    except Exception as e:
        said, ok = f"{type(e).__name__}: {str(e)[:200]}", False
    for v in sec.values():
        said = said.replace(str(v), "…") if v and len(str(v)) > 5 else said
    async with c.tx() as t:
        await t.update("integrations", id, status="ok" if ok else "error", last_error=None if ok else said, last_tested_at=datetime.now(UTC))
        await c.audit(t, "integration.test", "integrations", id, ok=ok)
    return {"ok": ok, "message": said}


@router.post("/{id}/disable")
async def disable(id: uuid.UUID, c: WS) -> dict[str, Any]:
    c.need("integrations.manage")
    async with c.tx() as t:
        i = await t.get("integrations", id)
        if not i or i["provider"] not in KINDS:  # a connection left from a deferred feature cannot be switched back on
            raise Problem(404, "Connection not found")
        i = await t.update("integrations", id, status="untested" if i["status"] == "disabled" else "disabled")
        await c.audit(t, "integration.disable", "integrations", id)
    assert i
    return _out(i)
