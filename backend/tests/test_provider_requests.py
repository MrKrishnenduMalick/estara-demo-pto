"""The exact requests we send to services that could not be reached, compared with their published formats."""
import asyncio
import json
from urllib.parse import unquote

import httpx
import pytest
import websockets
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from pydantic import SecretStr

from estara.crm import messaging
from estara.llm import gateway
from estara.platform import storage
from estara.platform.config import settings
from estara.platform.db import tx
from estara.telephony import providers

from .test_ai import agent, chat
from .test_telephony import path
from .test_voice import server, settled, speech, until  # noqa: F401

PEM = rsa.generate_private_key(65537, 2048).private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()
SET = {"vobiz": ({"auth_id": "A", "auth_token": "T"}, {}, {"request_uuid": "X"}), "plivo": ({"auth_id": "A", "auth_token": "T"}, {}, {"request_uuid": "X"}), "twilio": ({"account_sid": "A", "auth_token": "T"}, {}, {"sid": "X"}), "custom": ({"account_sid": "A", "auth_token": "T"}, {"base_url": "https://gw.example.com"}, {"sid": "X"}),
       "telnyx": ({"api_key": "K", "public_key": ""}, {"account_sid": "A"}, {"call_sid": "X"}), "exotel": ({"api_key": "K", "api_token": "T"}, {"account_sid": "A"}, {"Call": {"Sid": "X"}}), "vonage": ({"private_key": PEM, "signature_secret": "s"}, {"application_id": "app"}, {"uuid": "X"})}
HOST = {"vobiz": "api.vobiz.ai", "plivo": "api.plivo.com", "twilio": "api.twilio.com", "custom": "gw.example.com", "telnyx": "api.telnyx.com", "exotel": "api.in.exotel.com", "vonage": "api.nexmo.com"}


@pytest.mark.parametrize("name", SET)
async def test_transfer_hold_hang_up_and_test(name, monkeypatch):
    seen = []
    s, c, reply = SET[name]
    monkeypatch.setattr(providers, "TRANSPORT", httpx.MockTransport(lambda r: seen.append(r) or httpx.Response(200, json=reply)))
    p = providers.PROVIDERS[name](s, c)
    assert not hasattr(p, "dial")  # inbound only
    moved = await p.transfer("X", "https://v/transfer")
    await p.hangup("X"); await p.test()
    assert moved is (name != "exotel") and (name == "exotel" or "https://v/transfer" in unquote(seen[0].content.decode())) and all(q.url.host == HOST[name] for q in seen)
    assert name == "exotel" or all(q.headers.get("authorization") or q.headers.get("x-auth-id") == "A" for q in seen)
    h, g = p.hold("Please wait & hold", "https://v/hold?a=1&b=2", 8), p.goodbye("Bye")
    assert name == "exotel" or ("https://v/hold?a=1" in h and "Please wait &amp; hold" in h and "Bye" in g)
    b = p.bridge("+919800000002", "+913300000001", "https://v/done?a=1&b=2")
    assert "919800000002" in b and ("a=1&amp;b=2" in b or b.startswith(("[", "{")))
    if b.startswith(("[", "{")):
        json.loads(b); json.loads(h); json.loads(g); json.loads(p.reject()); json.loads(p.stream("wss://v/x"))


async def test_exotel_calls_through_its_fixed_address(workspace, slot, model, speech, server):  # noqa: F811
    from estara.platform import security
    o = await workspace(); await slot(o); a = await agent(o)
    i = await o.post("/v1/integrations", {"provider": "exotel", "secrets": {"api_key": "k", "api_token": "t"}, "config": {"account_sid": "acme"}})
    await o.post("/v1/r/phone-numbers", {"number": "+913349000001", "integration_id": i["id"], "agent_id": a["id"]})
    async with tx(o.ws) as t:
        for p, k, c in (("deepgram", "dg-key", {"base_url": f"ws://127.0.0.1:{speech.port}"}), ("rumik", "rumik-key-123", {"gateway_url": f"http://127.0.0.1:{speech.port}"})):
            await t.insert("integrations", kind="voice", provider=p, label="x", secrets_enc=await security.seal(t, {"api_key": k}), config=c)
    u = i["urls"]["voicebot_url"].replace("ws://voice.test", f"ws://127.0.0.1:{server}")
    async with websockets.connect(u) as ws:
        await ws.send(json.dumps({"event": "connected"}))
        await ws.send(json.dumps({"event": "start", "stream_sid": "s1", "start": {"stream_sid": "s1", "call_sid": "ex1", "from": "09840000077", "to": "03349000001", "media_format": {"encoding": "base64", "sample_rate": "8000"}}}))
        m = json.loads(await asyncio.wait_for(ws.recv(), 10))
        assert m["event"] == "media" and m["media"]["payload"]
        await until(lambda: speech.said)
    c = await settled(o, server)
    assert c["external_call_id"] == "ex1" and c["from_number"] == "+919840000077" and c["contact_id"] and c["status"] == "ended"
    with pytest.raises(websockets.InvalidStatus):
        await websockets.connect(u + "x")
    async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{server}") as v:  # no handover was asked for, so its next step rings nobody
        assert (await v.get(path({"urls": {"answer_url": i["urls"]["status_url"].replace("/status", "/answer")}}, "transfer"), params={"CallSid": "ex1"})).json() == {}


async def test_whatsapp_sends_only_approved_templates(workspace, work, monkeypatch):
    seen = []
    monkeypatch.setattr(messaging, "TRANSPORT", httpx.MockTransport(lambda r: seen.append(r) or (httpx.Response(200, json={"messages": [{"id": f"wamid.{len(seen)}"}]}) if len(seen) < 2 else httpx.Response(400, json={"error": {"message": "Template paused"}}))))
    o = await workspace()
    await o.post("/v1/integrations", {"provider": "whatsapp_cloud", "secrets": {"access_token": "wa-token-123", "app_secret": "wa-secret-123"}, "config": {"phone_number_id": "555"}})
    ct = await o.post("/v1/contacts", {"full_name": "W", "phone": "9830045678"})
    await o.post(f"/v1/contacts/{ct['id']}/consents", {"purpose": "whatsapp", "granted": True, "evidence": "ticked"})
    tpl = await o.post("/v1/r/templates", {"name": "Hello", "channel": "whatsapp", "purpose": "general", "language": "hi", "body": "{{company}}: hi {{name}}", "provider_template": "hello_v1"})
    b = {"contact_id": ct["id"], "channel": "whatsapp"}
    await o.post("/v1/messages", {**b, "body": "free text"}, 422)
    await o.post("/v1/messages", {**b, "template_id": tpl["id"]}, 409)
    await o.post(f"/v1/templates/{tpl['id']}/approve")
    for _ in range(2):
        await o.post("/v1/messages", {**b, "template_id": tpl["id"]}); await work()
    a = json.loads(seen[0].content)
    assert str(seen[0].url).endswith("/555/messages") and a["to"] == "919830045678" and a["type"] == "template" and a["template"]["name"] == "hello_v1" and a["template"]["language"] == {"code": "hi"}
    assert [p["text"] for p in a["template"]["components"][0]["parameters"]][1] == "W"
    m = (await o.get("/v1/r/messages"))["items"]
    assert [x["status"] for x in m] == ["failed", "sent"] and "Template paused" in m[0]["error"]
    r = await o.patch(f"/v1/r/templates/{tpl['id']}", {"body": "New words {{name}}"}); assert r["approved_at"] is None


async def test_supabase_storage(workspace, monkeypatch):
    store, seen = {}, []

    def sb(r):
        seen.append((r.method, r.url.path, r.headers["authorization"]))
        key = r.url.path.split("estara-private/")[1]
        if r.method == "POST": store[key] = r.content; return httpx.Response(200, json={})
        if r.method == "DELETE": store.pop(key); return httpx.Response(200, json={})
        return httpx.Response(200, content=store[key])
    real = httpx.AsyncClient
    monkeypatch.setattr(storage.httpx, "AsyncClient", lambda **k: real(transport=httpx.MockTransport(sb), **k))
    monkeypatch.setattr(settings(), "supabase_url", "https://p.supabase.co"); monkeypatch.setattr(settings(), "supabase_service_key", SecretStr("service-key"))
    o = await workspace()
    async with tx(o.ws) as t:
        f = await storage.save(t, "a.txt", b"hello", "text/plain", "contact")
        assert await storage.read(f) == b"hello" and list(store)[0].startswith(str(o.ws))
        await storage.remove(t, f["id"]); assert not store
    assert [s[1].split("/estara-private")[0] for s in seen] == ["/storage/v1/object", "/storage/v1/object/authenticated", "/storage/v1/object"] and all(s[2] == "Bearer service-key" for s in seen)


@pytest.mark.parametrize("provider,url,limit", [("groq", "https://api.groq.com/openai/v1/chat/completions", "max_completion_tokens"), ("openai", "https://api.openai.com/v1/chat/completions", "max_completion_tokens"), ("gemini", "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions", "max_tokens")])
async def test_each_model_provider_answers_and_uses_tools(workspace, slot, model, provider, url, limit):
    o = await workspace(); await slot(o, 1, provider=provider, models=["some-model"]); a = await agent(o); _, say = await chat(o, a)
    model.script = lambda m, t: "The team has your request." if m[-1]["role"] == "tool" else [("request_callback", {"what": "Call back"})]
    said, _r = await say("Please call me back")
    assert said == "The team has your request." and {r[2] for r in model.requests} == {url} and all(limit in r[1] for r in model.requests)


_ = gateway
