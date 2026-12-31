"""Whole calls over real sockets: a carrier, Deepgram and Rumik are stand-ins that speak the providers' own
protocols; everything between them is the production pipeline."""
import asyncio
import base64
import json
import socket

import pytest
import uvicorn
import websockets
from aiohttp import web

from estara.platform.db import tx
from estara.voice.pipeline import latest_voice_integrations
from .test_ai import tool_results
from .test_telephony import line, path



def test_voice_uses_newest_enabled_integration_per_provider():
    from estara.voice.pipeline import latest_voice_integrations

    rows = [
        {"provider": "deepgram", "api_key": "new-deepgram"},
        {"provider": "rumik", "api_key": "new-rumik"},
        {"provider": "deepgram", "api_key": "old-deepgram"},
        {"provider": "rumik", "api_key": "old-rumik"},
    ]
    selected = latest_voice_integrations(rows)
    assert selected["deepgram"]["api_key"] == "new-deepgram"
    assert selected["rumik"]["api_key"] == "new-rumik"

TOLD = "I'm an AI assistant and this call is written down so the team can help you. Tell me if you don't want that."


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Speech:
    def __init__(self):
        self.said, self.ears, self.cancels, self.seconds, self.refuse = [], [], 0, .3, False

    async def mint(self, r):
        if self.refuse:
            return web.json_response({"error": "plan limit"}, status=402)
        assert r.headers["authorization"] == "Bearer rumik-key-123"
        return web.json_response({"ws_url": f"ws://127.0.0.1:{self.port}/tts", "token": "t"})

    async def tts(self, r):
        ws = web.WebSocketResponse(); await ws.prepare(r)
        cur = None

        async def speak(text):
            for _ in range(max(1, int(self.seconds / .1))):
                await ws.send_bytes(b"\x10\x00" * 2400)
                await asyncio.sleep(.01)
            await ws.send_json({"type": "done"})
        async for m in ws:
            d = json.loads(m.data)
            if d.get("type") == "cancel":
                self.cancels += 1
                if cur: cur.cancel()
                await ws.send_json({"type": "cancelled"})
            elif "text" in d:
                self.said.append(d["text"]); cur = asyncio.create_task(speak(d["text"]))
        return ws

    async def listen(self, r):
        self.query = dict(r.query)
        ws = web.WebSocketResponse(); await ws.prepare(r); self.ears.append(ws)
        async for _ in ws: pass
        return ws

    async def hear(self, text, final=True):
        w = [{"word": x, "start": 0, "end": .1, "confidence": .9} for x in text.split()]
        await self.ears[-1].send_json({"type": "Results", "channel_index": [0, 1], "duration": 1.0, "start": 0.0, "is_final": final, "speech_final": final, "channel": {"alternatives": [{"transcript": text, "confidence": .95, "words": w, "languages": ["en"]}]}, "metadata": {"request_id": "r", "model_uuid": "m", "model_info": {"name": "n", "version": "1", "arch": "a"}}})


@pytest.fixture
async def speech():
    s = Speech(); s.port = free_port()
    a = web.Application(); a.add_routes([web.post("/v1/tts/ws-connect", s.mint), web.get("/tts", s.tts), web.get("/v1/listen", s.listen)])
    run = web.AppRunner(a, shutdown_timeout=.1); await run.setup(); await web.TCPSite(run, "127.0.0.1", s.port).start()
    yield s
    await run.cleanup()


@pytest.fixture(scope="session")
async def server(app):
    from estara.entrypoints import voice
    port = free_port()
    sv = uvicorn.Server(uvicorn.Config(voice.app, port=port, lifespan="off", log_config=None))
    t = asyncio.create_task(sv.serve())
    while not sv.started: await asyncio.sleep(.05)  # noqa: ASYNC110
    yield port
    sv.should_exit = True; await t


class Phone:
    """A caller on a VoBiz line."""

    def __init__(self, port, url):
        self.url = url.replace("ws://voice.test", f"ws://127.0.0.1:{port}"); self.audio = 0; self.cleared = 0; self.closed = asyncio.Event()

    async def __aenter__(self):
        self.ws = await websockets.connect(self.url)
        await self.ws.send(json.dumps({"event": "start", "start": {"streamId": "S1", "callId": "v1", "mediaFormat": {"encoding": "audio/x-l16", "sampleRate": 16000}}}))
        self.tasks = [asyncio.create_task(self.talk()), asyncio.create_task(self.listen())]
        return self

    async def talk(self):
        quiet = base64.b64encode(b"\x00\x00" * 320).decode()
        while True:
            await self.ws.send(json.dumps({"event": "media", "streamId": "S1", "media": {"track": "inbound", "payload": quiet, "contentType": "audio/x-l16", "sampleRate": 16000}}))
            await asyncio.sleep(.02)

    async def listen(self):
        try:
            async for m in self.ws:
                d = json.loads(m)
                if d["event"] == "playAudio": self.audio += len(d["media"]["payload"])
                elif d["event"] == "clearAudio": self.cleared += 1
        finally:
            self.closed.set()

    async def __aexit__(self, *_):
        for t in self.tasks: t.cancel()
        await self.ws.close()


async def until(f, s=12):
    for _ in range(int(s / .05)):
        r = f()
        if asyncio.iscoroutine(r): r = await r
        if r: return r
        await asyncio.sleep(.05)
    raise AssertionError("timed out")


async def ring(o, http_voice, speech, number, lines=4, **ag):
    i, a, n = await line(o, number=number, **ag)
    from estara.platform import security
    async with tx(o.ws) as t:
        for p, k, c in (("deepgram", "dg-key", {"base_url": f"ws://127.0.0.1:{speech.port}"}), ("rumik", "rumik-key-123", {"gateway_url": f"http://127.0.0.1:{speech.port}", "max_concurrent": lines})):
            await t.insert("integrations", kind="voice", provider=p, label="x", secrets_enc=await security.seal(t, {"api_key": k}), config=c)
    r = await http_voice.post(path(i, "answer"), data={"CallUUID": "v1", "From": "+919850000001", "To": number, "Event": "StartApp"})
    return i, a, r.text.split(">")[2].split("<")[0]


async def settled(o, port):
    from estara.entrypoints.voice import ACTIVE
    await until(lambda: not ACTIVE)
    return (await o.get("/v1/r/calls"))["items"][0]


async def test_a_phone_call_end_to_end(workspace, slot, work, model, speech, server):
    import httpx
    o = await workspace(); await slot(o)
    await o.post("/v1/r/units", {"code": "A1", "title": "Lake View", "city": "Kolkata", "property_type": "flat", "price": 8500000, "bedrooms": 3})
    async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{server}") as v:
        i, a, url = await ring(o, v, speech, "+913346000001")
        model.script = lambda m, t: "Lake View is 85 lakh with 3 BHK. Shall I tell you more?" if tool_results(m) else [("remember", {"key": "city", "value": ["Kolkata"], "quote": "flat in Kolkata"}), ("search_properties", {})]
        async with Phone(server, url) as ph:
            await until(lambda: speech.said and speech.ears and ph.audio)
            await until(lambda: "Hello" in speech.said)
            assert speech.said == [TOLD, "Hello"] and speech.query["model"] == "nova-3" and speech.query["language"] == "multi"
            await asyncio.sleep(.4)
            await speech.hear("I want a flat"); await speech.hear("in Kolkata please")
            await until(lambda: len(speech.said) >= 4)
            assert speech.said[2:] == ["Lake View is 85 lakh with 3 BHK.", "Shall I tell you more?"]
            # The same address cannot be used by anybody else.
            with pytest.raises(websockets.InvalidStatus):
                await websockets.connect(ph.url)
            await asyncio.sleep(1)
        c = await settled(o, server)
    assert c["status"] == "ended" and c["conversation_id"] and c["end_reason"] == "caller hung up"
    d = await o.get(f"/v1/conversations/{c['conversation_id']}/detail")
    assert [t["text"] for t in d["turns"]] == [f"{TOLD} Hello", "I want a flat in Kolkata please", "Lake View is 85 lakh with 3 BHK. Shall I tell you more?"]
    assert d["conversation"]["contact_id"] and d["memory"][0]["key"] == "city" and d["turns"][2]["interrupted"] is False
    await work()
    assert (await o.get(f"/v1/conversations/{c['conversation_id']}/detail"))["conversation"]["summary"]


async def test_logs_hold_no_words_numbers_or_keys(workspace, slot, model, speech, server, capfd):
    import httpx

    from estara.platform.app import setup_logging
    setup_logging()
    o = await workspace(); await slot(o)
    async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{server}") as v:
        _, _, url = await ring(o, v, speech, "+913346000009")
        model.script = lambda m, t: "Certainly, pineapple it is."
        async with Phone(server, url) as ph:
            await until(lambda: ph.audio and speech.ears); await asyncio.sleep(.4)
            await speech.hear("I adore marmalade"); await until(lambda: "Certainly, pineapple it is." in speech.said); await asyncio.sleep(.3)
        await settled(o, server)
    out = "".join(capfd.readouterr())
    for secret in ("marmalade", "pineapple", "919850000001", "rumik-key-123", "dg-key", "gsk_test_key", url.rsplit("/", 1)[1]):
        assert secret not in out, secret
    assert "estara" in out


async def test_the_caller_can_interrupt(workspace, slot, model, speech, server):
    import httpx
    o = await workspace(); await slot(o)
    async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{server}") as v:
        _, _, url = await ring(o, v, speech, "+913346000002")
        model.script = lambda m, t: "First I will explain. Then there is a lot more to say. And more again."
        async with Phone(server, url) as ph:
            await until(lambda: ph.audio and speech.ears); await asyncio.sleep(.6)
            speech.seconds = 4
            await speech.hear("Tell me everything about it")
            await until(lambda: len(speech.said) >= 2); await asyncio.sleep(1)
            model.script = lambda m, t: "Of course, go ahead."
            await speech.hear("Wait, stop please")
            await until(lambda: "Of course, go ahead." in speech.said)
            assert speech.cancels >= 1 and ph.cleared >= 1
            await asyncio.sleep(.3)
        c = await settled(o, server)
    t = (await o.get(f"/v1/conversations/{c['conversation_id']}/detail"))["turns"]
    cut = next(x for x in t if x["role"] == "assistant" and x["turn_no"] == 1)
    assert cut["interrupted"] and "And more again" not in cut["text"]  # only what was heard is remembered
    assert "And more again" not in str(model.requests[-1][1]["messages"])


async def test_goodbye_hangs_up_and_transfer_moves_the_call(workspace, slot, model, speech, server, monkeypatch):
    import httpx

    from estara.telephony import providers
    seen = []
    monkeypatch.setattr(providers, "TRANSPORT", httpx.MockTransport(lambda r: seen.append((r.method, str(r.url), r.content)) or httpx.Response(202, json={})))
    o = await workspace(); await slot(o)
    async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{server}") as v:
        _, _, url = await ring(o, v, speech, "+913346000003", transfer_number="+919999900003")
        model.script = lambda m, t: "I'm connecting you now." if tool_results(m) else [("handover_to_person", {"reason": "Wants a person", "summary": "Asked for a colleague"})]
        async with Phone(server, url) as ph:
            await until(lambda: ph.audio and speech.ears); await asyncio.sleep(.5)
            await speech.hear("Please let me talk to a person")
            await until(lambda: seen)
        assert seen[0][0] == "POST" and seen[0][1].endswith("/Call/v1/") and b"/transfer?call=" in seen[0][2] and "I'm connecting you now." in speech.said
        c = await settled(o, server)
        assert c["status"] == "transferring"
        d = await o.get(f"/v1/conversations/{c['conversation_id']}/detail")
        assert d["conversation"]["status"] == "active" and d["handovers"][0]["status"] == "requested"


async def test_speech_failure_leaves_a_task_not_silence(workspace, slot, model, speech, server, monkeypatch):
    import httpx

    from estara.telephony import providers
    monkeypatch.setattr(providers, "TRANSPORT", httpx.MockTransport(lambda r: httpx.Response(204)))
    speech.refuse = True
    o = await workspace(); await slot(o)
    async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{server}") as v:
        _, _, url = await ring(o, v, speech, "+913346000004")
        async with Phone(server, url) as ph:
            await asyncio.wait_for(ph.closed.wait(), 15)
        c = await settled(o, server)
    assert "voice failure" in c["end_reason"]
    assert any("voice service failed" in t["title"] for t in (await o.get("/v1/r/tasks"))["items"])


async def test_recording_only_after_a_yes(workspace, slot, model, speech, server):
    import httpx
    o = await workspace(); await slot(o)
    async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{server}") as v:
        _, _, url = await ring(o, v, speech, "+913346000005", recording_enabled=True)
        model.script = lambda m, t: "Thank you." if tool_results(m) else [("record_consent", {"purpose": "recording", "agrees": True, "quote": "yes you can record"})]
        async with Phone(server, url) as ph:
            await until(lambda: ph.audio and speech.ears); await asyncio.sleep(.5)
            assert (await o.get("/v1/r/calls"))["items"][0]["recording"] is None
            await speech.hear("yes you can record this")
            await until(lambda: "Thank you." in speech.said); await asyncio.sleep(1.5)
        c = await settled(o, server)
    assert c["recording"]["status"] == "stored"
    w = await o.get(f"/v1/files/{c['recording']['file_id']}")
    assert w.content[:4] == b"RIFF"


async def test_browser_call(workspace, slot, model, speech, server):
    import httpx
    o = await workspace(); await slot(o)
    async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{server}") as v:
        _, a, _ = await ring(o, v, speech, "+913346000006")
        r = await o.post(f"/v1/agents/{a['id']}/web-call")
        async with websockets.connect(r["url"].replace("ws://voice.test", f"ws://127.0.0.1:{server}")) as ws:
            async def mic():
                while True:
                    await ws.send(b"\x00\x00" * 320); await asyncio.sleep(.02)
            m = asyncio.create_task(mic())
            got = await asyncio.wait_for(ws.recv(), 10)
            assert isinstance(got, bytes)
            m.cancel()
        await settled(o, server)
