"""The voice service: provider webhooks and live audio. Runs apart from the API so a deploy or a heavy page
cannot cut a call. On shutdown it lets calls in progress finish."""
from __future__ import annotations

import asyncio
import logging
import os
from typing import Any

import uvicorn
from fastapi import WebSocket, WebSocketDisconnect

from .. import modules  # noqa: F401
from ..platform import security
from ..platform.app import make_app
from ..platform.db import tx
from ..platform.errors import Problem
from ..telephony import hooks, service
from ..voice.pipeline import LiveCall, RawAudio

log = logging.getLogger("estara.voice")
app = make_app("ESTARA voice")  # after the voice libraries are loaded, so their logging is under our control
app.include_router(hooks.router)
ACTIVE: dict[Any, LiveCall] = {}


@app.get("/ready")
async def ready() -> dict[str, Any]:
    return {"active_calls": len(ACTIVE)}


async def _run(ws: WebSocket, wid: Any, call: dict[str, Any], provider: Any, i: Any, serializer: Any, rate: int) -> None:
    live = ACTIVE[call["id"]] = LiveCall(wid, call, provider, i)
    try:
        await live.run(ws, serializer, rate)
    except Exception:
        log.exception("call")
    finally:
        ACTIVE.pop(call["id"], None)


@app.websocket("/stream/{token}")
async def stream(ws: WebSocket, token: str) -> None:
    async with tx() as t:
        r = await t.one("select * from app_stream(%(h)s)", h=security.sha(token))
    if not r:
        await ws.close(1008)
        return
    async with tx(r["workspace_id"]) as t:
        # The address works once.
        call = await t.one("update calls set stream_token_hash=null where id=%(i)s and stream_token_hash=%(h)s returning *", i=r["id"], h=security.sha(token))
        p, i = await service.adapter(t, call["integration_id"]) if call and call["integration_id"] else (None, None)
    if not call:
        await ws.close(1008)
        return
    await ws.accept()
    try:
        if p is None:
            await _run(ws, r["workspace_id"], call, None, None, RawAudio(), 16000)
            return
        start = await asyncio.wait_for(p.read_start(ws), 10)
        await _run(ws, r["workspace_id"], call, p, i, p.serializer(start), 16000 if p.rate == 16000 else 8000)
    except (WebSocketDisconnect, TimeoutError, ValueError, KeyError) as e:
        log.warning("stream closed: %s", type(e).__name__)


async def _wait_for_place(wid: Any, call: dict[str, Any], tries: int = 10) -> bool:
    """Exotel has no way to hold a call and ask again, so the caller waits on the open connection."""
    for _ in range(tries):
        async with tx(wid) as t:
            if await service.admit(t, call["id"]):
                return True
            await t.run("update calls set hold_count=hold_count+1 where id=%(i)s", i=call["id"])
        await asyncio.sleep(2)
    return False


@app.websocket("/exotel/{token}")
async def exotel(ws: WebSocket, token: str) -> None:
    """Exotel's Voicebot applet uses one fixed address; the call is found or created from its first message."""
    async with tx() as t:
        r = await t.one("select * from app_integration(%(t)s)", t=token)
    if not r or r["provider"] != "exotel":
        await ws.close(1008)
        return
    await ws.accept()
    wid = r["workspace_id"]
    try:
        async with tx(wid) as t:
            p, i = await service.adapter(t, r["id"])
        start = await asyncio.wait_for(p.read_start(ws), 10)
        s = start["start"]
        call = await service.arrive(wid, i, p.event({"CallSid": s["call_sid"], "From": s.get("from"), "To": s.get("to")}))
        async with tx(wid) as t:
            action, target = await service.route(t, call)
            if action == "transfer":
                await t.update("calls", call["id"], status="transferring")
            elif action == "agent":
                call = await t.update("calls", call["id"], agent_id=target) or call
            else:
                await service.finish(t, call, "failed", None, str(target))
        if action == "agent" and not await _wait_for_place(wid, call):
            async with tx(wid) as t:  # the Connect applet after ours rings a colleague
                if await t.val("select transfer_number from agents where id=%(a)s", a=call["agent_id"]):
                    await t.update("calls", call["id"], status="transferring")
                else:
                    await service.finish(t, call, "failed", None, "all lines busy")
            action = "busy"
        if action != "agent":
            await ws.close()
            return
        await _run(ws, wid, call, p, i, p.serializer(start), 8000)
    except (WebSocketDisconnect, TimeoutError, ValueError, KeyError, Problem) as e:
        log.warning("stream closed: %s", type(e).__name__)


async def _hand_on(c: LiveCall) -> None:
    if not c.conv or not hasattr(c, "proc"):
        return
    await c.arrange()
    if not c.transferred:
        await asyncio.sleep(12)
        await c.wind_up("the service was being updated")


class Server(uvicorn.Server):
    """On a deploy, stop only after the calls in progress end (Render allows up to 300 seconds)."""

    def handle_exit(self, sig: int, frame: Any) -> None:
        if ACTIVE and not getattr(self, "_draining", False):
            self._draining = True
            log.info("waiting for %d call(s) to finish", len(ACTIVE))
            asyncio.get_event_loop().create_task(self._drain(sig, frame))
        else:
            super().handle_exit(sig, frame)

    async def _drain(self, sig: int, frame: Any) -> None:
        """New calls already go to the new version. A call that would outlast the host's limit is handed to a person first."""
        total = int(os.environ.get("DRAIN_SECONDS", "280"))
        for left in range(total, 0, -1):
            if not ACTIVE:
                break
            if left == min(75, total // 2):
                for c in list(ACTIVE.values()):
                    c.background(_hand_on(c))
            await asyncio.sleep(1)
        super().handle_exit(sig, frame)


def main() -> None:
    Server(uvicorn.Config(app, host="0.0.0.0", port=int(os.environ.get("PORT", "8001")), proxy_headers=False, ws_max_size=1_000_000, log_config=None)).run()  # noqa: S104


if __name__ == "__main__":
    main()
