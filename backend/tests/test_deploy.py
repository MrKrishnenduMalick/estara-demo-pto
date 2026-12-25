import asyncio
import os
import signal
import subprocess
import sys

import httpx

from .test_voice import Phone, free_port, ring, speech, until  # noqa: F401


async def test_a_deploy_waits_for_the_call_in_progress(workspace, slot, model, speech):  # noqa: F811
    """A real voice process is told to stop during a call. The call carries on; the process leaves when it ends."""
    port = free_port()
    p = subprocess.Popen([sys.executable, "-W", "ignore", "-m", "estara.entrypoints.voice"], env={**os.environ, "PORT": str(port), "DRAIN_SECONDS": "60"}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}") as v:
            async def up():
                try:
                    return (await v.get("/health")).status_code == 200
                except httpx.HTTPError:
                    return False
            await until(up, 40)
            o = await workspace(); await slot(o)
            _, _, url = await ring(o, v, speech, "+913346000010")
            async with Phone(port, url) as ph:
                await until(lambda: ph.audio and speech.ears)
                p.send_signal(signal.SIGTERM); await asyncio.sleep(4)
                assert p.poll() is None and not ph.closed.is_set()
                before = ph.audio
                async with asyncio.timeout(30):  # the line is still alive in both directions: silence brings a gentle check
                    while ph.audio == before: await asyncio.sleep(.1)
        await until(lambda: p.poll() is not None, 20)
        c = (await o.get("/v1/r/calls"))["items"][0]
        assert c["status"] == "ended" and c["ended_at"]
    finally:
        if p.poll() is None:
            p.kill()
