"""Email (any SMTP provider), WhatsApp (Meta Cloud API) and SMS (Twilio, US and Australia only). Nothing is sent without a connected provider."""
from __future__ import annotations

import hashlib
import hmac
import re
import uuid
from email.message import EmailMessage
from typing import Any

import aiosmtplib
import httpx

from ..platform import jobs, security
from ..platform.config import settings
from ..platform.db import Tx, tx
from ..platform.errors import Problem
from . import rules, service

TRANSPORT: httpx.AsyncBaseTransport | None = None
PROVIDER = {"email": "smtp", "whatsapp": "whatsapp_cloud", "sms": "twilio_sms"}


def _sign(v: str) -> str:
    return hmac.new(settings().session_secret.get_secret_value().encode(), f"unsubscribe:{v}".encode(), hashlib.sha256).hexdigest()[:32]


def make_token(ws: Any, message_id: Any) -> str:
    v = f"{uuid.UUID(str(ws)).hex}{uuid.UUID(str(message_id)).hex}"
    return v + _sign(v)


def read_token(token: str) -> tuple[uuid.UUID, uuid.UUID]:
    v, sig = token[:64], token[64:]
    if not re.fullmatch(r"[0-9a-f]{96}", token) or not hmac.compare_digest(_sign(v), sig):
        raise Problem(404, "This link no longer works")
    return uuid.UUID(v[:32]), uuid.UUID(v[32:])


async def queue(t: Tx, channel: str, to: str, body: str, *, subject: str | None = None, contact_id: Any = None, service: bool = False, key: str | None = None, template: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """`service` is for invitations to colleagues. A message to a customer always needs their consent for that channel."""
    m = await t.insert("messages", "(workspace_id,dedupe_key) do nothing", channel=channel, to_address=to, body=body, subject=subject, contact_id=contact_id, dedupe_key=key)
    if m:
        await jobs.enqueue(t, "message.send", {"id": str(m["id"]), "service": service, "template": template}, key=f"msg:{m['id']}", max_attempts=4)
    return m


def fields(body: str) -> list[str]:
    """The placeholders in the order they appear: WhatsApp fills its {{1}}, {{2}}… in this order."""
    return re.findall(r"\{\{\s*(\w+)\s*\}\}", body)


def render(body: str, values: dict[str, Any]) -> str:
    return re.sub(r"\{\{\s*(\w+)\s*\}\}", lambda m: str(values.get(m[1]) or ""), body)


@jobs.job("message.send")
async def send(ws: Any, p: dict[str, Any]) -> None:
    async with tx(ws) as t:
        m = await t.get("messages", p["id"], lock=True)
        if not m or m["status"] != "queued":
            return
        if m["error"] == "sending":  # a previous attempt died mid-send: never risk sending twice
            await t.update("messages", m["id"], status="failed", error="Unknown: it may have been delivered. Check before sending again.")
            return
        why = None
        if await service.suppressed(t, m["to_address"], m["channel"]):
            why = "This address asked not to be contacted"
        elif not p.get("service") and not (m["contact_id"] and await service.consented(t, m["contact_id"], m["channel"])):
            why = "No consent for this channel"
        elif m["channel"] == "sms" and not (rules.sms_ok(m["to_address"]) and await t.val("select country from workspaces where id=vos_ws()") in rules.SMS_COUNTRIES):
            why = "SMS is only used in the US and Australia"
        i = await t.one("select * from integrations where kind='messaging' and provider=%(p)s and status<>'disabled' order by created_at limit 1", p=PROVIDER.get(m["channel"], ""))
        if not why and not i:
            why = f"No {m['channel']} provider is connected"
        if why:
            await t.update("messages", m["id"], status="blocked", error=why)
            return
        assert i
        secret = await security.unseal(t, i["secrets_enc"]) or {}
        await t.update("messages", m["id"], error="sending")
    try:
        pid = await {"email": _smtp, "whatsapp": _whatsapp, "sms": _sms}[m["channel"]](i["config"], secret, m, p.get("template") or ({"unsubscribe": f"{settings().public_api_url}/v1/unsubscribe/{make_token(ws, m['id'])}"} if m["channel"] == "email" and not p.get("service") else None))
        out = {"status": "sent", "error": None, "provider_id": pid}
    except (aiosmtplib.SMTPConnectError, httpx.ConnectError) as exc:  # certainly not sent
        async with tx(ws) as t:
            await t.update("messages", m["id"], error=None)
        raise RuntimeError("The provider cannot be reached") from exc
    except (aiosmtplib.SMTPException, Refused) as exc:
        out = {"status": "failed", "error": str(exc)[:300]}
    except (httpx.HTTPError, TimeoutError, OSError):
        out = {"status": "failed", "error": "Unknown: the provider did not answer. It may have been delivered."}
    async with tx(ws) as t:
        await t.run("update messages set status=%(s)s, error=%(e)s, provider_id=%(p)s, sent_at=case when %(s)s='sent' then now() end where id=%(i)s", s=out["status"], e=out["error"], p=out.get("provider_id"), i=m["id"])
        if m["contact_id"] and out["status"] == "sent":
            await service.activity(t, m["contact_id"], "message.sent", f"{m['channel'].title()} sent: {(m['subject'] or m['body'])[:80]}")


class Refused(Exception):
    pass


async def _smtp(cfg: dict[str, Any], secret: dict[str, Any], m: dict[str, Any], opt: dict[str, Any] | None) -> str:
    e = EmailMessage()
    e["From"], e["To"], e["Subject"] = cfg["from"], m["to_address"], re.sub(r"[\r\n]+", " ", m["subject"] or "Message")
    e["Message-ID"] = f"<{m['id']}@estara>"
    if opt:
        e["List-Unsubscribe"], e["List-Unsubscribe-Post"] = f"<{opt['unsubscribe']}>", "List-Unsubscribe=One-Click"
    e.set_content(m["body"] + (f"\n\nTo stop these emails: {opt['unsubscribe']}\n" if opt else ""))
    port = int(cfg.get("port", 587))
    await aiosmtplib.send(e, hostname=cfg["host"], port=port, username=secret.get("username"), password=secret.get("password"), use_tls=port == 465, start_tls=cfg.get("start_tls", port != 465), timeout=20)
    return str(e["Message-ID"])


async def _whatsapp(cfg: dict[str, Any], secret: dict[str, Any], m: dict[str, Any], template: dict[str, Any] | None) -> str:
    body: dict[str, Any] = {"messaging_product": "whatsapp", "to": m["to_address"].lstrip("+")}
    if template:  # outside the 24-hour window Meta accepts only approved templates
        body |= {"type": "template", "template": {"name": template["name"], "language": {"code": template["language"]}, **({"components": [{"type": "body", "parameters": [{"type": "text", "text": v[:1000]} for v in template["values"]]}]} if template["values"] else {})}}
    else:
        body |= {"type": "text", "text": {"body": m["body"]}}
    async with httpx.AsyncClient(timeout=20, transport=TRANSPORT) as http:
        r = await http.post(f"https://graph.facebook.com/{cfg.get('version', 'v23.0')}/{cfg['phone_number_id']}/messages", json=body, headers={"Authorization": f"Bearer {secret['access_token']}"})
    if r.status_code >= 400:
        raise Refused(f"WhatsApp refused it: {r.json().get('error', {}).get('message', r.status_code)}")
    return r.json()["messages"][0]["id"]


async def _sms(cfg: dict[str, Any], secret: dict[str, Any], m: dict[str, Any], _o: Any) -> str:
    async with httpx.AsyncClient(timeout=20, transport=TRANSPORT) as http:
        r = await http.post(f"https://api.twilio.com/2010-04-01/Accounts/{cfg['account_sid']}/Messages.json", data={"To": m["to_address"], "From": cfg["from"], "Body": m["body"] + "\nReply STOP to opt out."}, auth=(cfg["account_sid"], secret["auth_token"]))
    if r.status_code >= 400:
        raise Refused(f"The SMS provider refused it: HTTP {r.status_code}")
    return str(r.json()["sid"])
