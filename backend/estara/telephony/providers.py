"""One adapter per telephony provider: how to answer, hold, transfer, hang up, check signatures and read events.
There is no way to place a call here: ESTARA V1 is inbound only.
Written from each provider's public documentation. docs/INTEGRATION_STATUS.md says what has been tried live."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, ClassVar
from xml.sax.saxutils import escape, quoteattr

import httpx
import jwt

TRANSPORT: httpx.AsyncBaseTransport | None = None


class Refused(Exception):
    """The provider certainly did not do it."""


class Unclear(Exception):
    """No clear answer from the provider."""


@dataclass
class Event:
    call_id: str
    status: str | None = None                  # ringing | in_progress | ended | failed | no_answer | busy
    from_: str = ""
    to: str = ""
    outbound: bool = False
    seconds: int | None = None
    key: str = ""                              # identifies this event for de-duplication
    raw: dict[str, Any] = field(default_factory=dict)


def _status(v: str) -> str | None:
    v = v.lower().replace("_", "-")
    return {"ringing": "ringing", "ring": "ringing", "initiated": "created", "queued": "created", "started": "created", "in-progress": "in_progress", "answered": "in_progress", "startapp": "in_progress", "completed": "ended", "hangup": "ended", "disconnected": "ended",
            "failed": "failed", "canceled": "failed", "cancelled": "failed", "rejected": "failed", "no-answer": "no_answer", "timeout": "no_answer", "unanswered": "no_answer", "busy": "busy"}.get(v)


async def _call(method: str, url: str, **kw: Any) -> httpx.Response:
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(15, connect=5), transport=TRANSPORT) as http:
            r = await http.request(method, url, **kw)
    except httpx.ConnectError as e:
        raise Refused("The provider cannot be reached") from e
    except httpx.HTTPError as e:
        raise Unclear(type(e).__name__) from e
    if r.status_code >= 500:
        raise Unclear(f"HTTP {r.status_code}")
    if r.status_code >= 400:
        raise Refused(f"HTTP {r.status_code}: {r.text[:200]}")
    return r


class Provider:
    name: ClassVar[str]
    secrets: ClassVar[list[str]]
    config: ClassVar[list[str]] = []
    rate: ClassVar[int] = 8000
    signed: ClassVar[bool] = False             # does the provider sign its webhooks?
    note: ClassVar[str] = ""
    media = "text/xml"
    words: ClassVar[tuple[str, str]] = ("Say", "Pause")

    def __init__(self, secret: dict[str, Any], cfg: dict[str, Any]) -> None:
        self.s, self.c = secret, cfg

    def verify(self, url: str, headers: dict[str, str], params: dict[str, Any], body: bytes) -> bool:
        return True

    def event(self, p: dict[str, Any]) -> Event:
        raise NotImplementedError

    def stream(self, ws_url: str) -> str:
        raise NotImplementedError

    def bridge(self, number: str, caller_id: str, action_url: str) -> str:
        return f"<Response><Dial callerId={quoteattr(caller_id)} timeout=\"30\" action={quoteattr(action_url)} method=\"POST\"><Number>{escape(number)}</Number></Dial></Response>"

    def bridged(self, p: dict[str, Any]) -> bool:
        return str(p.get("DialStatus") or p.get("DialCallStatus") or "").lower() in ("completed", "answered")

    def reject(self) -> str:
        return "<Response><Hangup/></Response>"

    def hold(self, text: str, url: str, seconds: int) -> str:
        """The carrier itself says one sentence and asks us again a little later. It uses none of the speech capacity."""
        say, wait = self.words
        return f'<Response><{say}>{escape(text)}</{say}><{wait} length="{seconds}"/><Redirect method="POST">{escape(url)}</Redirect></Response>'

    def goodbye(self, text: str) -> str:
        say, _ = self.words
        return f"<Response><{say}>{escape(text)}</{say}><Hangup/></Response>"

    async def transfer(self, call_id: str, url: str) -> bool:
        """True when the provider moved the call. False: the stream must close so the next step in its flow runs."""
        raise NotImplementedError

    async def hangup(self, call_id: str) -> None:
        raise NotImplementedError

    async def test(self) -> str:
        """A harmless authenticated request. Returns what the provider said."""
        raise NotImplementedError

    def serializer(self, start: dict[str, Any]) -> Any:
        raise NotImplementedError

    async def read_start(self, ws: Any) -> dict[str, Any]:
        """The first messages on the media socket."""
        for _ in range(4):
            m = json.loads(await ws.receive_text())
            if m.get("event") == "start":
                return m
        raise ValueError("No start event")


class Vobiz(Provider):
    name, secrets, rate = "vobiz", ["auth_id", "auth_token"], 16000
    note = "VoBiz does not document signatures for voice callbacks, so the secret address of the webhook is the only check."
    words = ("Speak", "Wait")
    root = "https://api.vobiz.ai/api/v1/Account"

    def _h(self) -> dict[str, str]:
        return {"X-Auth-ID": self.s["auth_id"], "X-Auth-Token": self.s["auth_token"]}

    def event(self, p: dict[str, Any]) -> Event:
        ev = str(p.get("Event") or "")
        st = _status(str(p.get("CallStatus") or p.get("Status") or "")) if ev in ("Hangup", "") else _status(ev)
        if ev == "Hangup" and st in (None, "in_progress", "ringing"):
            st = "ended"
        d = p.get("Duration") or p.get("BillDuration")
        cid = str(p.get("CallUUID") or p.get("RequestUUID") or "")
        return Event(cid, st, str(p.get("From") or ""), str(p.get("To") or ""), str(p.get("Direction") or "").lower() == "outbound", int(float(d)) if d not in (None, "") else None, f"{ev}:{st}:{p.get('timestamp') or ''}", p)

    def stream(self, ws_url: str) -> str:
        return f'<Response><Stream bidirectional="true" keepCallAlive="true" contentType="audio/x-l16;rate={self.rate}">{escape(ws_url)}</Stream></Response>'

    async def transfer(self, call_id: str, url: str) -> bool:
        await _call("POST", f"{self.root}/{self.s['auth_id']}/Call/{call_id}/", headers=self._h(), json={"legs": "aleg", "aleg_url": url, "aleg_method": "POST"})
        return True

    async def hangup(self, call_id: str) -> None:
        await _call("DELETE", f"{self.root}/{self.s['auth_id']}/Call/{call_id}/", headers=self._h())

    async def test(self) -> str:
        r = await _call("GET", f"{self.root}/{self.s['auth_id']}/Call/", headers=self._h())
        return f"HTTP {r.status_code}"

    async def read_start(self, ws: Any) -> dict[str, Any]:
        from pipecat_vobiz import parse_vobiz_start
        return await parse_vobiz_start(ws)

    def serializer(self, start: dict[str, Any]) -> Any:
        from pipecat_vobiz import VobizFrameSerializer as V
        return V(start["stream_id"], start["call_id"], params=V.InputParams(vobiz_sample_rate=start["sample_rate"], encoding=start["encoding"], auto_hang_up=False))


class Plivo(Provider):
    name, secrets, signed = "plivo", ["auth_id", "auth_token"], True
    words = ("Speak", "Wait")
    root = "https://api.plivo.com/v1/Account"

    def verify(self, url: str, headers: dict[str, str], params: dict[str, Any], body: bytes) -> bool:
        sig, nonce = headers.get("x-plivo-signature-v3", ""), headers.get("x-plivo-signature-v3-nonce", "")
        base = url + ("." if "?" in url else "?") if params else url
        base += "".join(f"{k}{v}" for k, v in sorted(params.items()))
        want = base64.b64encode(hmac.new(self.s["auth_token"].encode(), f"{base}.{nonce}".encode(), hashlib.sha256).digest()).decode()
        return any(hmac.compare_digest(want, x.strip()) for x in sig.split(","))

    def event(self, p: dict[str, Any]) -> Event:
        st, d = _status(str(p.get("CallStatus") or "")), p.get("Duration")
        return Event(str(p.get("CallUUID") or ""), "ended" if p.get("Event") == "Hangup" and st in (None, "in_progress") else st, str(p.get("From") or ""), str(p.get("To") or ""), p.get("Direction") == "outbound", int(d) if d else None, f"{p.get('Event')}:{st}", p)

    def stream(self, ws_url: str) -> str:
        return f'<Response><Stream bidirectional="true" keepCallAlive="true" contentType="audio/x-mulaw;rate=8000">{escape(ws_url)}</Stream></Response>'

    async def transfer(self, call_id: str, url: str) -> bool:
        await _call("POST", f"{self.root}/{self.s['auth_id']}/Call/{call_id}/", auth=(self.s["auth_id"], self.s["auth_token"]), json={"legs": "aleg", "aleg_url": url, "aleg_method": "POST"})
        return True

    async def hangup(self, call_id: str) -> None:
        await _call("DELETE", f"{self.root}/{self.s['auth_id']}/Call/{call_id}/", auth=(self.s["auth_id"], self.s["auth_token"]))

    async def test(self) -> str:
        r = await _call("GET", f"{self.root}/{self.s['auth_id']}/", auth=(self.s["auth_id"], self.s["auth_token"]))
        return f"HTTP {r.status_code}"

    def serializer(self, start: dict[str, Any]) -> Any:
        from pipecat.serializers.plivo import PlivoFrameSerializer as P
        s = start["start"]
        return P(s["streamId"], s.get("callId"), params=P.InputParams(auto_hang_up=False))


class Twilio(Provider):
    name, secrets, signed = "twilio", ["account_sid", "auth_token"], True

    @property
    def root(self) -> str:
        return f"{self.c.get('base_url') or 'https://api.twilio.com'}/2010-04-01/Accounts/{self.s['account_sid']}"

    def _auth(self) -> tuple[str, str]:
        return self.s["account_sid"], self.s["auth_token"]

    def verify(self, url: str, headers: dict[str, str], params: dict[str, Any], body: bytes) -> bool:
        want = base64.b64encode(hmac.new(self.s["auth_token"].encode(), (url + "".join(f"{k}{v}" for k, v in sorted(params.items()))).encode(), hashlib.sha1).digest()).decode()
        return hmac.compare_digest(want, headers.get("x-twilio-signature", ""))

    def event(self, p: dict[str, Any]) -> Event:
        st, d = _status(str(p.get("CallStatus") or "")), p.get("CallDuration")
        return Event(str(p.get("CallSid") or ""), st, str(p.get("From") or ""), str(p.get("To") or ""), str(p.get("Direction") or "").startswith("outbound"), int(d) if d else None, f"{st}:{p.get('SequenceNumber') or ''}", p)

    def stream(self, ws_url: str) -> str:
        return f"<Response><Connect><Stream url={quoteattr(ws_url)}/></Connect></Response>"

    async def transfer(self, call_id: str, url: str) -> bool:
        await _call("POST", f"{self.root}/Calls/{call_id}.json", auth=self._auth(), data={"Url": url, "Method": "POST"})
        return True

    async def hangup(self, call_id: str) -> None:
        await _call("POST", f"{self.root}/Calls/{call_id}.json", auth=self._auth(), data={"Status": "completed"})

    async def test(self) -> str:
        r = await _call("GET", f"{self.root}.json", auth=self._auth())
        return f"HTTP {r.status_code}"

    def serializer(self, start: dict[str, Any]) -> Any:
        from pipecat.serializers.twilio import TwilioFrameSerializer as T
        s = start["start"]
        return T(s["streamSid"], s.get("callSid"), params=T.InputParams(auto_hang_up=False))


class Custom(Twilio):
    """Any other carrier or SIP trunk, through a gateway that speaks the Twilio call and media-stream format."""
    name, config = "custom", ["base_url"]
    note = "A plain SIP trunk cannot connect to Render (no UDP). Put it behind a gateway that speaks the Twilio format."


class Telnyx(Provider):
    name, secrets, config, signed = "telnyx", ["api_key", "public_key"], ["account_sid"], True
    root = "https://api.telnyx.com/v2/texml"

    def _h(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.s['api_key']}"}

    def verify(self, url: str, headers: dict[str, str], params: dict[str, Any], body: bytes) -> bool:
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
        ts = headers.get("telnyx-timestamp", "")
        try:
            if abs(time.time() - int(ts)) > 300:
                return False
            Ed25519PublicKey.from_public_bytes(base64.b64decode(self.s["public_key"])).verify(base64.b64decode(headers.get("telnyx-signature-ed25519", "")), ts.encode() + b"|" + body)
            return True
        except (InvalidSignature, ValueError):
            return False

    event = Twilio.event

    def stream(self, ws_url: str) -> str:
        return f'<Response><Connect><Stream url={quoteattr(ws_url)} bidirectionalMode="rtp" bidirectionalCodec="PCMU"/></Connect></Response>'

    async def transfer(self, call_id: str, url: str) -> bool:
        await _call("POST", f"{self.root}/Accounts/{self.c['account_sid']}/Calls/{call_id}", headers=self._h(), data={"Url": url, "Method": "POST"})
        return True

    async def hangup(self, call_id: str) -> None:
        await _call("POST", f"{self.root}/Accounts/{self.c['account_sid']}/Calls/{call_id}", headers=self._h(), data={"Status": "completed"})

    async def test(self) -> str:
        r = await _call("GET", "https://api.telnyx.com/v2/balance", headers=self._h())
        return f"HTTP {r.status_code}"

    def serializer(self, start: dict[str, Any]) -> Any:
        from pipecat.serializers.telnyx import TelnyxFrameSerializer as T
        s = start["start"]
        enc = (s.get("media_format") or {}).get("encoding", "PCMU")
        return T(start.get("stream_id") or s.get("stream_id"), "PCMU", enc, s.get("call_control_id"), params=T.InputParams(auto_hang_up=False))


class Exotel(Provider):
    name, secrets, config = "exotel", ["api_key", "api_token"], ["account_sid", "subdomain"]
    note = "Inbound: put the media address in a Voicebot applet, then a Connect applet with the transfer address for handovers. Exotel does not sign its callbacks."
    media = "application/json"

    @property
    def root(self) -> str:
        return f"https://{self.c.get('subdomain') or 'api.in.exotel.com'}/v1/Accounts/{self.c['account_sid']}"

    def _auth(self) -> tuple[str, str]:
        return self.s["api_key"], self.s["api_token"]

    def event(self, p: dict[str, Any]) -> Event:
        st, d = _status(str(p.get("Status") or p.get("CallStatus") or "")), p.get("ConversationDuration") or p.get("DialCallDuration")
        return Event(str(p.get("CallSid") or ""), st, str(p.get("CallFrom") or p.get("From") or ""), str(p.get("CallTo") or p.get("To") or ""), str(p.get("Direction") or "").startswith("outbound"), int(d) if d else None, f"{p.get('EventType') or ''}:{st}", p)

    def stream(self, ws_url: str) -> str:  # the Voicebot applet can also fetch its address
        return json.dumps({"url": ws_url})

    def bridge(self, number: str, caller_id: str, action_url: str) -> str:
        return json.dumps({"fetch_after_attempt": False, "destination": {"numbers": [number]}, "outgoing_phone_number": caller_id, "max_ringing_duration": 30, "max_conversation_duration": 3600})

    def reject(self) -> str:
        return json.dumps({})

    def hold(self, text: str, url: str, seconds: int) -> str:
        return self.reject()  # Exotel calls wait on the open media connection instead (entrypoints/voice.py)

    def goodbye(self, text: str) -> str:
        return self.reject()

    async def transfer(self, call_id: str, url: str) -> bool:
        return False

    async def hangup(self, call_id: str) -> None:
        return None  # closing the stream ends an Exotel bot call

    async def test(self) -> str:
        r = await _call("GET", f"{self.root}/Calls.json?PageSize=1", auth=self._auth())
        return f"HTTP {r.status_code}"

    def serializer(self, start: dict[str, Any]) -> Any:
        from pipecat.serializers.exotel import ExotelFrameSerializer as X
        s = start["start"]
        rate = int((s.get("media_format") or {}).get("sample_rate") or 8000)
        return X(start.get("stream_sid") or s["stream_sid"], s.get("call_sid"), params=X.InputParams(exotel_sample_rate=rate))


class Vonage(Provider):
    name, secrets, config, signed, rate = "vonage", ["private_key", "signature_secret"], ["application_id"], True, 16000
    media = "application/json"

    def _h(self) -> dict[str, str]:
        now = int(time.time())
        return {"Authorization": "Bearer " + jwt.encode({"application_id": self.c["application_id"], "iat": now, "exp": now + 600, "jti": str(uuid.uuid4())}, self.s["private_key"], "RS256")}

    def verify(self, url: str, headers: dict[str, str], params: dict[str, Any], body: bytes) -> bool:
        try:
            c = jwt.decode(headers.get("authorization", "").removeprefix("Bearer "), self.s["signature_secret"], algorithms=["HS256"], options={"verify_aud": False})
        except jwt.PyJWTError:
            return False
        return not body or not c.get("payload_hash") or hmac.compare_digest(c["payload_hash"], hashlib.sha256(body).hexdigest())

    def event(self, p: dict[str, Any]) -> Event:
        def plus(v: Any) -> str:
            v = str(v or "")
            return "+" + v if v.isdigit() else v
        st, d = _status(str(p.get("status") or "")), p.get("duration")
        return Event(str(p.get("uuid") or ""), st, plus(p.get("from")), plus(p.get("to")), p.get("direction") == "outbound", int(d) if d else None, f"{p.get('status')}:{p.get('timestamp') or ''}", p)

    def stream(self, ws_url: str) -> str:
        return json.dumps([{"action": "connect", "endpoint": [{"type": "websocket", "uri": ws_url, "content-type": "audio/l16;rate=16000"}]}])

    def bridge(self, number: str, caller_id: str, action_url: str) -> str:
        return json.dumps([{"action": "connect", "from": caller_id.lstrip("+"), "timeout": 30, "eventType": "synchronous", "eventUrl": [action_url], "endpoint": [{"type": "phone", "number": number.lstrip("+")}]}])

    def bridged(self, p: dict[str, Any]) -> bool:
        return str(p.get("status")) in ("answered", "completed")

    def reject(self) -> str:
        return json.dumps([])

    def hold(self, text: str, url: str, seconds: int) -> str:
        return json.dumps([{"action": "talk", "text": f'<speak>{escape(text)}<break time="{min(seconds, 10)}s"/></speak>'}, {"action": "notify", "payload": {"waiting": True}, "eventUrl": [url], "eventMethod": "POST"}])

    def goodbye(self, text: str) -> str:
        return json.dumps([{"action": "talk", "text": text}])

    async def transfer(self, call_id: str, url: str) -> bool:
        await _call("PUT", f"https://api.nexmo.com/v1/calls/{call_id}", headers=self._h(), json={"action": "transfer", "destination": {"type": "ncco", "url": [url]}})
        return True

    async def hangup(self, call_id: str) -> None:
        await _call("PUT", f"https://api.nexmo.com/v1/calls/{call_id}", headers=self._h(), json={"action": "hangup"})

    async def test(self) -> str:
        r = await _call("GET", "https://api.nexmo.com/v1/calls?page_size=1", headers=self._h())
        return f"HTTP {r.status_code}"

    async def read_start(self, ws: Any) -> dict[str, Any]:
        m = json.loads(await ws.receive_text())
        if m.get("event") != "websocket:connected":
            raise ValueError("Unexpected first message")
        return m

    def serializer(self, start: dict[str, Any]) -> Any:
        from pipecat.serializers.vonage import VonageFrameSerializer as V
        return V(V.InputParams(vonage_sample_rate=16000))


PROVIDERS: dict[str, type[Provider]] = {p.name: p for p in (Vobiz, Twilio, Plivo, Exotel, Telnyx, Vonage, Custom)}
