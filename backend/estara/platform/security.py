"""Encryption (one data key per workspace, wrapped by a rotatable master key), hashing, masking."""
from __future__ import annotations

import base64
import hashlib
import ipaddress
import json
import re
import secrets
import socket
from typing import Any
from urllib.parse import urlparse

from cryptography.fernet import Fernet, InvalidToken, MultiFernet

from .config import settings
from .db import Tx
from .errors import Problem


def _fernet(material: str) -> Fernet:
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(material.encode()).digest()))


def _master() -> MultiFernet:
    return MultiFernet([_fernet(k.strip()) for k in settings().master_keys.get_secret_value().split(",") if k.strip()])


def new_data_key() -> str:
    return _master().encrypt(Fernet.generate_key()).decode()


async def _box(tx: Tx) -> Fernet:
    enc = await tx.val("select data_key_enc from workspaces where id = vos_ws()")
    try:
        return Fernet(_master().decrypt(enc.encode()))
    except InvalidToken:
        raise Problem(500, "Saved secrets cannot be read: the master key has changed") from None


async def seal(tx: Tx, value: Any) -> str:
    return (await _box(tx)).encrypt(json.dumps(value).encode()).decode()


async def unseal(tx: Tx, token: str | None) -> Any:
    return json.loads((await _box(tx)).decrypt(token.encode())) if token else None


async def rewrap(tx: Tx) -> None:
    """After MASTER_KEYS gains a new first key: wrap this workspace's data key with it. No secret is re-encrypted."""
    enc = await tx.val("select data_key_enc from workspaces where id = vos_ws() for update")
    await tx.run("update workspaces set data_key_enc = %(k)s where id = vos_ws()", k=_master().rotate(enc.encode()).decode())


def hint(v: str) -> str:
    return "…" + v[-4:] if len(v) >= 12 else "…"


def sha(v: str | bytes) -> str:
    return hashlib.sha256(v.encode() if isinstance(v, str) else v).hexdigest()


def token(n: int = 32) -> str:
    return secrets.token_urlsafe(n)


_PHONE = re.compile(r"\+?\d[\d\s()-]{7,}\d")


def mask(text: str) -> str:
    """For logs: phone numbers keep only their last two digits."""
    return _PHONE.sub(lambda m: "***" + re.sub(r"\D", "", m[0])[-2:], text)


def public_url(url: str) -> str:
    """Refuse addresses inside our own network (server-side request forgery)."""
    u = urlparse(url)
    if u.scheme != "https" or not u.hostname:
        raise Problem(422, "Use a public https address")
    try:
        infos = socket.getaddrinfo(u.hostname, u.port or 443, proto=socket.IPPROTO_TCP)
    except socket.gaierror:
        raise Problem(422, "That address does not exist") from None
    if any(not ipaddress.ip_address(i[4][0]).is_global for i in infos):
        raise Problem(422, "That address is not public")
    return url
