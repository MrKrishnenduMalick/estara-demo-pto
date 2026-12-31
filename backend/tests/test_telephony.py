import base64
import hashlib
import hmac
import json
import time
from urllib.parse import urlencode

import httpx
import pytest

from estara.platform.db import tx
from estara.telephony import providers

KEYS = {"vobiz": ({"auth_id": "MA_1234567890", "auth_token": "vobiz-token-123"}, {}), "twilio": ({"account_sid": "AC123", "auth_token": "twilio-token"}, {}), "plivo": ({"auth_id": "MAPLIVO", "auth_token": "plivo-token"}, {}), "exotel": ({"api_key": "k", "api_token": "t"}, {"account_sid": "acme"})}


@pytest.fixture(scope="session")
async def voice(app):
    from estara.entrypoints.voice import app as v
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=v, raise_app_exceptions=False), base_url="http://voice.test") as c:
        yield c


async def line(o, provider="vobiz", number="+913345000001", **agent):
    s, c = KEYS[provider]
    i = await o.post("/v1/integrations", {"provider": provider, "secrets": s, "config": c})
    a = await o.post("/v1/r/agents", {"name": "Riya", "first_message": "Hello", **agent})
    n = await o.post("/v1/r/phone-numbers", {"number": number, "integration_id": i["id"], "agent_id": a["id"]})
    return i, a, n


def path(i, what):
    return i["urls"]["answer_url"].replace("/answer", f"/{what}").removeprefix("http://voice.test")


async def test_a_call_is_answered_and_the_caller_saved_first(workspace, voice):
    o = await workspace(); i, a, n = await line(o, number="+913345000002")
    d = {"CallUUID": "c-1", "From": "919840000001", "To": "913345000002", "Event": "StartApp", "Direction": "inbound"}
    r = await voice.post(path(i, "answer"), data=d)
    assert r.status_code == 200 and "<Stream" in r.text and "ws://voice.test/stream/" in r.text and 'rate=16000' in r.text
    r2 = await voice.post(path(i, "answer"), data=d)  # providers repeat webhooks
    calls = (await o.get("/v1/r/calls"))["items"]
    assert len(calls) == 1 and r2.status_code == 200 and "stream_token_hash" not in calls[0]
    ct = (await o.get("/v1/r/contacts"))["items"][0]
    assert ct["points"][0]["value"] == "+919840000001" and (await o.get("/v1/r/leads"))["total"] == 1
    # They hang up before saying anything.
    h = {"CallUUID": "c-1", "Event": "Hangup", "Status": "completed", "Duration": "4", "timestamp": "1"}
    for _ in range(2):
        await voice.post(path(i, "status"), json=h)
    await voice.post(path(i, "status"), json={"CallUUID": "c-1", "Event": "Ring", "timestamp": "0"})  # late and out of order
    c = (await o.get("/v1/r/calls"))["items"][0]
    assert c["status"] == "ended" and c["duration_seconds"] == 4
    t = (await o.get("/v1/r/tasks"))["items"]
    assert len(t) == 1 and "missed" in t[0]["title"]


async def test_wrong_addresses_and_signatures_are_refused(workspace, voice):
    o = await workspace(); i, _, _ = await line(o, "twilio", "+913345000003")
    assert (await voice.post("/hooks/not-a-real-token/answer", data={"CallSid": "x"})).status_code == 404
    d = {"CallSid": "CA1", "From": "+919840000002", "To": "+913345000003", "CallStatus": "ringing"}
    p = path(i, "answer")
    assert (await voice.post(p, data=d)).status_code == 403
    sig = base64.b64encode(hmac.new(b"twilio-token", ("http://voice.test" + p + "".join(k + v for k, v in sorted(d.items()))).encode(), hashlib.sha1).digest()).decode()
    r = await voice.post(p, data=d, headers={"x-twilio-signature": sig})
    assert r.status_code == 200 and "<Connect><Stream url=" in r.text
    assert (await voice.post(p, data={**d, "From": "+910000000000"}, headers={"x-twilio-signature": sig})).status_code == 403


def test_provider_signatures():
    pl = providers.Plivo({"auth_id": "a", "auth_token": "t"}, {})
    p = {"CallUUID": "1", "To": "2"}
    s = base64.b64encode(hmac.new(b"t", b"https://x/y?CallUUID1To2.n1", hashlib.sha256).digest()).decode()
    assert pl.verify("https://x/y", {"x-plivo-signature-v3": s, "x-plivo-signature-v3-nonce": "n1"}, p, b"") and not pl.verify("https://x/y", {"x-plivo-signature-v3": s, "x-plivo-signature-v3-nonce": "n2"}, p, b"")
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
    k = Ed25519PrivateKey.generate(); ts = str(int(time.time()))
    tl = providers.Telnyx({"api_key": "k", "public_key": base64.b64encode(k.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)).decode()}, {})
    h = {"telnyx-timestamp": ts, "telnyx-signature-ed25519": base64.b64encode(k.sign(ts.encode() + b"|body")).decode()}
    assert tl.verify("", h, {}, b"body") and not tl.verify("", h, {}, b"other") and not tl.verify("", {**h, "telnyx-timestamp": "1"}, {}, b"body")
    import jwt
    v = providers.Vonage({"private_key": "", "signature_secret": "s" * 32}, {"application_id": "a"})
    good = {"authorization": "Bearer " + jwt.encode({"payload_hash": hashlib.sha256(b"x").hexdigest()}, "s" * 32, "HS256")}
    assert v.verify("", good, {}, b"x") and not v.verify("", good, {}, b"y") and not v.verify("", {}, {}, b"x")


async def test_routing_limits_and_several_people_on_one_phone(workspace, voice):
    o = await workspace(); i, a, n = await line(o, number="+913345000004", transfer_number="+919999900000")
    await o.post("/v1/contacts", {"full_name": "Ravi", "phone": "9840000003"}); await o.post("/v1/contacts", {"full_name": "Mita", "phone": "9840000003"})

    async def ring(x):
        return (await voice.post(path(i, "answer"), data={"CallUUID": x, "From": "+919840000003", "To": "+913345000004", "Event": "StartApp"})).text
    await ring("r1")
    c = (await o.get("/v1/r/calls"))["items"][0]
    assert not c["contact_name"] and (await o.get("/v1/r/contacts"))["total"] == 3  # neither is assumed
    rule = await o.post("/v1/r/routing-rules", {"phone_number_id": n["id"], "action": "reject"})
    assert "<Hangup/>" in await ring("r2")
    await o.patch(f"/v1/r/routing-rules/{rule['id']}", {"action": "transfer", "transfer_number": "9999911111"})
    assert "+919999911111" in await ring("r3")
    await o("DELETE", f"/v1/r/routing-rules/{rule['id']}")


async def test_a_failed_transfer_brings_the_caller_back(workspace, voice):
    from estara.agents import runtime
    o = await workspace(); i, a, n = await line(o, number="+913345000007", transfer_number="+919999900001")
    await voice.post(path(i, "answer"), data={"CallUUID": "t1", "From": "+919840000006", "To": "+913345000007", "Event": "StartApp"})
    c = (await o.get("/v1/r/calls"))["items"][0]
    conv, _ = await runtime.start(o.ws, a["id"], "phone", contact_id=c["contact_id"])
    async with tx(o.ws) as t:
        await t.run("update calls set conversation_id=%(v)s", v=conv["id"])
        h = await t.insert("handovers", conversation_id=conv["id"], contact_id=c["contact_id"], reason="Asked for a person", summary="s")
    r = await voice.post(path(i, "transfer") + "?" + urlencode({"call": c["id"], "h": h["id"]}), data={"CallUUID": "t1"})
    assert "<Dial" in r.text and "+919999900001" in r.text
    q = path(i, "bridged") + "?" + urlencode({"call": c["id"], "h": h["id"]})
    r = await voice.post(q, data={"DialStatus": "no-answer"})
    assert "<Stream" in r.text
    x = (await o.get("/v1/r/handovers"))["items"][0]
    assert x["status"] == "failed" and x["task_id"]
    r = await voice.post(q, data={"DialStatus": "completed"})
    assert "<Hangup/>" in r.text and (await o.get("/v1/r/handovers"))["items"][0]["status"] == "connected"


async def test_connection_test_reports_what_the_provider_said(workspace, monkeypatch):
    o = await workspace(); i, _, _ = await line(o, number="+913345000008")
    monkeypatch.setattr(providers, "TRANSPORT", httpx.MockTransport(lambda r: httpx.Response(401, text="bad token vobiz-token-123")))
    r = await o.post(f"/v1/integrations/{i['id']}/test")
    assert r["ok"] is False and "401" in r["message"] and "vobiz-token-123" not in r["message"]
    monkeypatch.setattr(providers, "TRANSPORT", httpx.MockTransport(lambda r: httpx.Response(200, json={})))
    assert (await o.post(f"/v1/integrations/{i['id']}/test"))["ok"]


START = {"twilio": {"event": "start", "start": {"streamSid": "MZ1", "callSid": "CA1"}}, "plivo": {"event": "start", "start": {"streamId": "s", "callId": "c"}}, "exotel": {"event": "start", "stream_sid": "s", "start": {"stream_sid": "s", "call_sid": "c", "media_format": {"encoding": "base64", "sample_rate": "8000"}}},
         "telnyx": {"event": "start", "stream_id": "s", "start": {"call_control_id": "c", "media_format": {"encoding": "PCMU"}}}, "vonage": {"event": "websocket:connected", "content-type": "audio/l16;rate=16000"}}


@pytest.mark.parametrize("name", START)
async def test_other_providers_audio_goes_both_ways(name):
    """Each provider's start message builds its audio converter, and sound survives the trip in both directions."""
    from pipecat.audio.utils import create_stream_resampler  # noqa: F401
    from pipecat.frames.frames import InputAudioRawFrame, OutputAudioRawFrame, StartFrame
    from pipecat.processors.frame_processor import FrameProcessorSetup  # noqa: F401
    p = providers.PROVIDERS[name]({}, {})

    class Sock:
        def __init__(self): self.q = [json.dumps({"event": "connected"})] * (name in ("twilio", "exotel")) + [json.dumps(START[name])]
        async def receive_text(self): return self.q.pop(0)
    s = p.serializer(await p.read_start(Sock()))
    await s.setup(StartFrame(audio_in_sample_rate=16000, audio_out_sample_rate=16000))
    out = None
    for _ in range(12):  # resamplers hold back the first few milliseconds
        out = await s.serialize(OutputAudioRawFrame(audio=b"\x00\x10" * 1600, sample_rate=16000, num_channels=1)) or out
    assert out
    if name == "vonage":
        back = await s.deserialize(b"\x00\x10" * 320)
    else:
        payload = json.loads(out)["media"]["payload"]
        for _ in range(12):
            back = await s.deserialize(json.dumps({"event": "media", "stream_id": "s", "media": {"payload": payload, "track": "inbound"}})) or None
            if back: break
    assert isinstance(back, InputAudioRawFrame) and any(back.audio)

async def test_browser_call_works_without_a_phone_number(workspace):
    """Browser calling uses the browser audio stream, not a purchased telephone number."""
    o = await workspace()
    await o.post("/v1/integrations", {"provider": "deepgram", "secrets": {"api_key": "deepgram-test-key"}})
    await o.post("/v1/integrations", {"provider": "rumik", "secrets": {"api_key": "rumik-test-key"}, "config": {"model": "mulberry"}})
    a = await o.post("/v1/r/agents", {"name": "Riya", "first_message": "Hello"})

    result = await o.post(f"/v1/agents/{a['id']}/web-call", {})

    assert result["call_id"]
    assert result["url"].startswith("ws://")
    assert result["sample_rate"] == 16000
    assert (await o.get("/v1/r/phone-numbers"))["total"] == 0

