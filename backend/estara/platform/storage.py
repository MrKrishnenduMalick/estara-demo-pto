"""Private files: Supabase Storage in production, a local folder otherwise."""
from __future__ import annotations

import asyncio
import uuid
from pathlib import Path
from typing import Any

import httpx

from .config import settings
from .db import Tx
from .errors import Problem
from .security import sha

ALLOWED = {"pdf": b"%PDF", "docx": b"PK\x03\x04", "xlsx": b"PK\x03\x04", "png": b"\x89PNG", "jpg": b"\xff\xd8\xff", "jpeg": b"\xff\xd8\xff",
           "txt": b"", "md": b"", "csv": b"", "json": b"", "wav": b"RIFF"}


def check_upload(name: str, data: bytes, kinds: set[str]) -> str:
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if ext not in kinds or ext not in ALLOWED:
        raise Problem(422, f"This file type is not accepted here. Use: {', '.join(sorted(kinds))}")
    if not data:
        raise Problem(422, "The file is empty")
    if len(data) > settings().upload_max_mb * 1024 * 1024:
        raise Problem(413, f"Files can be up to {settings().upload_max_mb} MB")
    if not data.startswith(ALLOWED[ext]) or (ALLOWED[ext] == b"" and b"\x00" in data[:4096]):
        raise Problem(422, f"The content of {name} is not a real .{ext} file")
    return ext


def _remote() -> tuple[str, dict[str, str]] | None:
    s = settings()
    key = s.supabase_service_key.get_secret_value()
    if not (s.supabase_url and key):
        return None
    return f"{s.supabase_url.rstrip('/')}/storage/v1/object", {"Authorization": f"Bearer {key}", "apikey": key}


def _path(key: str) -> Path:
    return Path(settings().storage_dir) / key


async def save(tx: Tx, name: str, data: bytes, content_type: str, purpose: str, by: Any = None) -> dict[str, Any]:
    key = f"{tx.ws}/{purpose}/{uuid.uuid4().hex}"
    if r := _remote():
        async with httpx.AsyncClient(timeout=60) as http:
            resp = await http.post(f"{r[0]}/{settings().storage_bucket}/{key}", content=data, headers={**r[1], "Content-Type": content_type})
        if resp.status_code >= 300:
            raise Problem(502, f"Storage refused the file (HTTP {resp.status_code})")
    else:
        p = _path(key)
        await asyncio.to_thread(p.parent.mkdir, parents=True, exist_ok=True)
        await asyncio.to_thread(p.write_bytes, data)
    row = await tx.insert("files", name=name[:200], content_type=content_type, size=len(data), storage_key=key, purpose=purpose, sha256=sha(data), uploaded_by=by)
    assert row
    return row


async def read(row: dict[str, Any]) -> bytes:
    if r := _remote():
        async with httpx.AsyncClient(timeout=60) as http:
            resp = await http.get(f"{r[0]}/authenticated/{settings().storage_bucket}/{row['storage_key']}", headers=r[1])
        if resp.status_code != 200:
            raise Problem(502, "Storage could not return the file")
        return resp.content
    return await asyncio.to_thread(_path(row["storage_key"]).read_bytes)


async def remove(tx: Tx, file_id: Any) -> None:
    row = await tx.get("files", file_id)
    if not row:
        return
    if r := _remote():
        async with httpx.AsyncClient(timeout=60) as http:
            await http.delete(f"{r[0]}/{settings().storage_bucket}/{row['storage_key']}", headers=r[1])
    else:
        await asyncio.to_thread(_path(row["storage_key"]).unlink, True)
    await tx.run("delete from files where id=%(i)s", i=file_id)
