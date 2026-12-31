"""One phone call, live: provider audio -> Deepgram -> turn taking -> agent core -> Rumik Silk -> provider audio."""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time
import wave
from datetime import UTC, datetime, timedelta
from io import BytesIO
from typing import Any

import pipecat.services.settings as _st

# pipecat-rumik 0.1.4 imports a private name that Pipecat has since made public. It is used only in type
# annotations. Remove these lines once a fixed pipecat-rumik is released (docs/INTEGRATION_STATUS.md).
if not hasattr(_st, "_NotGiven"):
    _st._NotGiven = _st.NotGiven  # type: ignore[attr-defined]

from pipecat.audio.vad.silero import SileroVADAnalyzer
from pipecat.audio.vad.vad_analyzer import VADParams
from pipecat.frames.frames import (
    BotStartedSpeakingFrame,
    BotStoppedSpeakingFrame,
    CancelFrame,
    EndFrame,
    ErrorFrame,
    Frame,
    InputAudioRawFrame,
    InputTransportMessageFrame,
    InterruptionFrame,
    OutputAudioRawFrame,
    StartFrame,
    TranscriptionFrame,
    TTSSpeakFrame,
    TTSTextFrame,
    UserStoppedSpeakingFrame,
)
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.worker import PipelineParams, PipelineWorker
from pipecat.processors.audio.audio_buffer_processor import AudioBufferProcessor
from pipecat.processors.audio.vad_processor import VADProcessor
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
from pipecat.serializers.base_serializer import FrameSerializer
from pipecat.services.deepgram.stt import DeepgramSTTService, DeepgramSTTSettings
from pipecat.transports.websocket.fastapi import FastAPIWebsocketParams, FastAPIWebsocketTransport
from pipecat.turns.user_start.transcription_user_turn_start_strategy import TranscriptionUserTurnStartStrategy
from pipecat.turns.user_start.vad_user_turn_start_strategy import VADUserTurnStartStrategy
from pipecat.turns.user_stop.speech_timeout_user_turn_stop_strategy import SpeechTimeoutUserTurnStopStrategy
from pipecat.turns.user_turn_processor import UserTurnProcessor
from pipecat.turns.user_turn_strategies import UserTurnStrategies
from pipecat.workers.runner import WorkerRunner
from pipecat_rumik import RumikTTSService

from ..agents import runtime
from ..crm import service as crm
from ..platform import security, storage
from ..platform.db import tx
from ..telephony import service as tel
from ..telephony.providers import Provider

log = logging.getLogger("estara.voice")


def latest_voice_integrations(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Choose the newest enabled integration per provider from newest-first rows."""
    selected: dict[str, dict[str, Any]] = {}
    for row in rows:
        selected.setdefault(row["provider"], row)
    return selected
WAIT = {"en": "One moment, let me check.", "hi": "एक मिनट, देख लेती हूँ।", "hinglish": "Ek minute, dekh leti hoon.", "bn": "এক মিনিট, দেখে নিচ্ছি।"}
THERE = {"en": "Hello, are you still there?", "hi": "हैलो, क्या आप सुन पा रहे हैं?", "hinglish": "Hello, aap sun pa rahe hain?", "bn": "হ্যালো, আপনি কি শুনতে পাচ্ছেন?"}
BYE = {"en": "I can't hear you, so I'll end the call here. Please call again whenever you like.", "hi": "आपकी आवाज़ नहीं आ रही, इसलिए अभी कॉल रखती हूँ। जब चाहें, फिर कॉल कीजिए।", "hinglish": "Aapki awaaz nahi aa rahi, isliye abhi call rakhti hoon. Jab chahein phir call kijiye.", "bn": "আপনার কথা শোনা যাচ্ছে না, তাই এখন কলটা রাখছি। যখন ইচ্ছে আবার কল করবেন।"}
CONNECT = {"en": "We've covered a lot, so I'll connect you to a colleague who can take it from here. Please stay on the line.", "hi": "हमने काफ़ी बात कर ली है, इसलिए आगे की मदद के लिए मैं आपको अपने साथी से जोड़ रही हूँ। कृपया लाइन पर रहिए।", "hinglish": "Humne kaafi baat kar li hai, isliye aage ki madad ke liye main aapko apne colleague se jod rahi hoon. Please line par rahiye.", "bn": "আমরা অনেক কথা বলেছি, তাই বাকিটার জন্য আপনাকে আমার সহকর্মীর সঙ্গে যোগ করে দিচ্ছি। দয়া করে লাইনে থাকুন।"}
CALLBACK = {"en": "We've covered a lot, so I've asked a colleague to call you back and take it from here. Is there anything quick before we finish?", "hi": "हमने काफ़ी बात कर ली है, इसलिए मैंने अपने साथी से कहा है कि वे आपको वापस कॉल करें। खत्म करने से पहले कोई छोटी बात पूछनी है?", "hinglish": "Humne kaafi baat kar li hai, isliye maine apne colleague se kaha hai ki woh aapko wapas call karein. Khatam karne se pehle koi chhoti baat poochni hai?", "bn": "আমরা অনেক কথা বলেছি, তাই আমার সহকর্মীকে বলেছি আপনাকে আবার কল করতে। শেষ করার আগে ছোট কিছু জানতে চান?"}
TIME = {"en": "I have to end the call here. A colleague has everything you told me and will be in touch. Thank you for your time.", "hi": "अब मुझे कॉल यहीं ख़त्म करनी होगी। आपकी सारी बातें हमारी टीम के पास हैं और वे आपसे संपर्क करेंगे। समय देने के लिए धन्यवाद।", "hinglish": "Ab mujhe call yahin khatam karni hogi. Aapki saari baatein hamari team ke paas hain aur woh aapse contact karenge. Time dene ke liye dhanyavaad.", "bn": "এখন আমাকে কলটা এখানেই শেষ করতে হচ্ছে। আপনার সব কথা আমাদের টিমের কাছে আছে, তাঁরা যোগাযোগ করবেন। সময় দেওয়ার জন্য ধন্যবাদ।"}


class RawAudio(FrameSerializer):
    """Browser calls: 16-bit mono sound both ways, and small JSON notes (interruptions) to the page."""

    def __init__(self, rate: int = 16000) -> None:
        super().__init__()
        self.rate = rate

    async def serialize(self, frame: Frame) -> str | bytes | None:
        if isinstance(frame, InterruptionFrame):
            return json.dumps({"event": "clear"})
        if isinstance(frame, OutputAudioRawFrame):
            return bytes(frame.audio)
        return None

    async def deserialize(self, data: str | bytes) -> Frame | None:
        if isinstance(data, bytes):
            return InputAudioRawFrame(audio=data, sample_rate=self.rate, num_channels=1)
        return InputTransportMessageFrame(message=json.loads(data))


class Ears(DeepgramSTTService):
    """Keeps every final transcript the moment it arrives. An interruption empties the pipeline's queues, and would
    otherwise take with it the very words that caused it."""

    def __init__(self, call: "LiveCall", **kw: Any) -> None:
        super().__init__(**kw)
        self.call = call

    async def push_frame(self, frame: Frame, direction: FrameDirection = FrameDirection.DOWNSTREAM) -> None:
        if isinstance(frame, TranscriptionFrame) and frame.text.strip():
            self.call.words.append(frame.text.strip())
            self.call.quiet = 0
        await super().push_frame(frame, direction)


class AgentProcessor(FrameProcessor):
    """Turns finished customer sentences into agent turns, and stops talking the instant the customer speaks."""

    def __init__(self, ws: Any, conv: dict[str, Any], hello: str | None, call: "LiveCall") -> None:
        super().__init__()
        self.ws, self.conv, self.hello, self.call = ws, conv, hello, call
        self.lang = conv["language"]
        self.task: asyncio.Task[None] | None = None
        self.sent: list[str] = []          # sentences handed to speech in this turn
        self.closing = False
        self.heard_at = 0.0

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        await super().process_frame(frame, direction)
        if isinstance(frame, StartFrame):
            await self.push_frame(frame, direction)
            if self.call.disclosure:
                await self.say(self.call.disclosure)
            if self.hello:
                await self.say(self.hello)
            return
        if isinstance(frame, TranscriptionFrame):
            return
        if isinstance(frame, InterruptionFrame):
            await self.stop_talking()
        elif isinstance(frame, UserStoppedSpeakingFrame) and direction == FrameDirection.DOWNSTREAM:
            await self.push_frame(frame, direction)
            await self.reply()
            return
        elif isinstance(frame, CancelFrame | EndFrame) and self.task and not self.task.done():
            await self.cancel_task(self.task)
        await self.push_frame(frame, direction)

    async def say(self, text: str) -> None:
        text = re.sub(r"[*_#`]+", "", text)
        await self.push_frame(TTSSpeakFrame(text, append_to_context=False))

    async def reply(self) -> None:
        text, self.call.words = " ".join(self.call.words), []
        if not text or self.closing:
            return
        if self.task and not self.task.done():  # they went on talking before we answered: answer the whole thing
            await self.stop_talking()
        self.heard_at = time.monotonic()
        self.sent = []
        self.call.played = []
        self.task = self.create_task(self._turn(text))

    async def stop_talking(self) -> None:
        self.call.telling, self.call.greeting = False, ""
        busy = self.task and not self.task.done()
        if busy:
            assert self.task
            await self.cancel_task(self.task)
        if self.sent and len(self.call.played) < len(self.sent):
            await runtime.heard_until(self.ws, self.conv["id"], " ".join(self.call.played))
        self.sent = []

    async def _turn(self, text: str) -> None:
        if self.call.disclosure and not self.call.disclosed:  # they spoke over it: say it again before anything else
            await self.say(self.call.disclosure)
        waiting = self.create_task(self._filler())
        control = None
        gen = runtime.turn(self.ws, self.conv["id"], text, metrics={"stt": "deepgram"})
        try:
            async for o in gen:
                if o.kind == "say":
                    waiting.cancel()
                    if not self.sent:
                        self.call.latency.append(int((time.monotonic() - self.heard_at) * 1000))
                        self.call.first_text = time.monotonic()
                    self.sent.append(o.text)
                    await self.say(o.text)
                elif o.kind == "control":
                    control = o.data
        finally:
            waiting.cancel()
            await gen.aclose()
        await self.call.maybe_record()
        if control:
            await self.call.act(control)

    async def _filler(self) -> None:
        await asyncio.sleep(2.2)
        async with tx(self.ws) as t:
            self.lang = await t.val("select language from conversations where id=%(i)s", i=self.conv["id"]) or self.lang
        await self.say(WAIT.get(self.lang, WAIT["en"]))

    async def idle(self) -> None:
        if self.closing or (self.task and not self.task.done()):
            return
        self.call.quiet += 1
        if self.call.quiet <= 2:
            await self.say(THERE.get(self.lang, THERE["en"]))
        else:
            self.closing = True
            await self.say(BYE.get(self.lang, BYE["en"]))
            await self.call.finish_after_speech("caller silent")


def deepgram(call: "LiveCall", key: dict[str, Any], cfg: dict[str, Any], c: dict[str, Any]) -> FrameProcessor:
    return Ears(call, api_key=key["api_key"], base_url=cfg.get("base_url", ""), sample_rate=16000,
                settings=DeepgramSTTSettings(model=c.get("model") or cfg.get("model") or "nova-3", language=c.get("language") or cfg.get("language") or "multi", interim_results=True, smart_format=False, punctuate=True, numerals=True, endpointing=100, **({"keyterm": c["keyterms"][:50]} if c.get("keyterms") else {})))


def rumik(key: dict[str, Any], cfg: dict[str, Any], v: dict[str, Any]) -> FrameProcessor:
    return RumikTTSService(api_key=key["api_key"], gateway_url=cfg.get("gateway_url") or "https://silk-api.rumik.ai", full_response_aggregation=False,
                           settings=RumikTTSService.Settings(model=v.get("model") or cfg.get("model") or "mulberry", **{k: v[k] for k in ("voice", "description", "f0_up_key", "temperature") if v.get(k) is not None}))


# Another speech provider is another entry here. Nothing falls back to a different voice on its own.
STT = {"deepgram": deepgram}
TTS = {"rumik": rumik}


class Meter(FrameProcessor):
    """Sits after the output: sees what was actually played, and every failure on the way."""

    def __init__(self, call: "LiveCall") -> None:
        super().__init__()
        self.call = call

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        await super().process_frame(frame, direction)
        c = self.call
        if isinstance(frame, TTSTextFrame):
            c.played.append(frame.text)
            c.heard_disclosure()  # the next sentence has begun, so the one before was heard to its end
            if c.disclosure and not c.disclosed:
                c.greeting += " " + frame.text
                c.telling = " ".join(c.disclosure.split()) in " ".join(c.greeting.split())
        elif isinstance(frame, BotStartedSpeakingFrame):
            c.speaking = True
            if c.first_text:  # how long Rumik took to be heard, and how long the caller waited in all
                now = time.monotonic()
                c.tts.append(int((now - c.first_text) * 1000))
                c.heard.append(int((now - c.proc.heard_at) * 1000))
                c.first_text = 0.0
        elif isinstance(frame, BotStoppedSpeakingFrame):
            c.speaking = False
            c.heard_disclosure()
            c.silent.set()
        await self.push_frame(frame, direction)


class LiveCall:
    def __init__(self, ws: Any, call: dict[str, Any], provider: Provider | None, integration: dict[str, Any] | None) -> None:
        self.ws, self.row, self.provider, self.integration = ws, call, provider, integration
        self.latency: list[int] = []       # from the end of their sentence to our first words being ready
        self.tts: list[int] = []           # from those words to the first sound of them
        self.heard: list[int] = []         # both together: the silence the caller hears
        self.first_text = 0.0
        self.speaking = False
        self.disclosure = ""
        self.disclosed = False
        self.greeting = ""
        self.telling = False               # the disclosure is being spoken and has not been spoken over
        self.tasks: set[asyncio.Task[Any]] = set()
        self.played: list[str] = []
        self.words: list[str] = []         # heard and not yet answered
        self.quiet = 0
        self.silent = asyncio.Event()
        self.worker: PipelineWorker | None = None
        self.reason = "caller hung up"
        self.transferred = False
        self.recorder: AudioBufferProcessor | None = None
        self.recording = False
        self.audio: list[tuple[bytes, int, int]] = []
        self.failed = False
        self.agent: dict[str, Any] = {}
        self.conv: dict[str, Any] = {}

    def background(self, co: Any) -> None:
        k = asyncio.get_running_loop().create_task(co)
        self.tasks.add(k)
        k.add_done_callback(self.tasks.discard)

    def heard_disclosure(self) -> None:
        if self.telling and not self.disclosed:
            self.disclosed = True
            self.background(self.note_disclosed())

    async def note_disclosed(self) -> None:
        async with tx(self.ws) as t:
            await t.run("update calls set disclosed_at=coalesce(disclosed_at,now()), disclosure_text=%(d)s where id=%(i)s", d=self.disclosure, i=self.row["id"])

    async def maybe_record(self) -> None:
        """Recording starts only when the agent allows it and this person has said yes."""
        if self.recording or not self.agent["recording_enabled"] or not self.recorder:
            return
        async with tx(self.ws) as t:
            cid = await t.val("select contact_id from conversations where id=%(i)s", i=self.conv["id"])
            ok = cid and await crm.consented(t, cid, "recording")
        if ok:
            self.recording = True
            await self.recorder.start_recording()

    async def finish_after_speech(self, reason: str) -> None:
        self.reason = reason
        self.silent.clear()
        try:
            await asyncio.wait_for(self.silent.wait(), 12)
        except TimeoutError:
            pass
        if self.worker:
            await self.worker.stop_when_done()

    async def act(self, c: dict[str, Any]) -> None:
        if c["type"] == "end":
            await self.finish_after_speech("agent ended the call")
            return
        if not self.provider or not self.integration:
            return
        self.silent.clear()
        try:
            await asyncio.wait_for(self.silent.wait(), 8)
        except TimeoutError:
            pass
        async with tx(self.ws) as t:
            await t.update("calls", self.row["id"], status="transferring", admitted_at=None)  # its place is free for the next caller
        self.transferred = True
        try:
            q = {"call": self.row["id"], **({"h": c["handover_id"]} if c.get("handover_id") else {})}
            moved = await self.provider.transfer(self.row["external_call_id"], tel.hook(self.integration, "transfer", **q))
        except Exception as e:
            log.error("transfer failed: %s", type(e).__name__)
            self.transferred = False
            async with tx(self.ws) as t:
                await t.run("update calls set status='in_progress', admitted_at=now() where id=%(i)s", i=self.row["id"])
                if c.get("handover_id"):
                    await t.update("handovers", c["handover_id"], status="failed")
                await t.insert("tasks", contact_id=self.conv["contact_id"], title="Call back: the transfer did not go through", kind="handover", created_by="phone")
            await self.proc.say({"hi": "माफ़ कीजिए, अभी कनेक्ट नहीं हो पाया। हमारी टीम आपको कॉल करेगी।", "bn": "দুঃখিত, এখন সংযোগ করা গেল না। আমাদের টিম আপনাকে কল করবে।"}.get(self.proc.lang, "Sorry, I couldn't connect you just now. A colleague will call you back."))
            return
        if not moved and self.worker:  # the provider's own flow continues when our stream closes
            await self.worker.stop_when_done()

    async def run(self, websocket: Any, serializer: Any, rate: int) -> None:
        async with tx(self.ws) as t:
            self.agent = await t.get("agents", self.row["agent_id"]) or {}
            rows = await t.all("select * from integrations where provider in ('deepgram','rumik') and status<>'disabled' order by created_at desc, id desc")
            latest = latest_voice_integrations(rows)
            keys = {provider: (await security.unseal(t, row["secrets_enc"]), row["config"]) for provider, row in latest.items()}
            conv = await t.get("conversations", self.row["conversation_id"]) if self.row["conversation_id"] else None
            lead = await t.val("select id from leads where contact_id=%(c)s and status in ('open','qualified') order by created_at desc limit 1", c=self.row["contact_id"])
            known = self.row["contact_id"] and await t.val("select full_name from contacts where id=%(i)s", i=self.row["contact_id"])
        if set(keys) != {"deepgram", "rumik"}:
            log.error("speech providers are not connected")
            await self._broken("Speech services are not connected")
            return
        hello: str | None = None
        if not conv:
            conv, hello = await runtime.start(self.ws, self.row["agent_id"], "web" if self.row["provider"] == "web" else "phone", contact_id=self.row["contact_id"], lead_id=lead, identity="caller_id" if known else "unverified")
            self.disclosure = conv.pop("disclosure")
            hello = hello.removeprefix(self.disclosure).strip()
        else:
            hello = {"hi": "माफ़ कीजिए, अभी कोई उपलब्ध नहीं है। वे आपको कॉल करेंगे। तब तक मैं मदद कर सकती हूँ।", "bn": "দুঃখিত, এখন কাউকে পাওয়া গেল না। তাঁরা আপনাকে কল করবেন। ততক্ষণ আমি সাহায্য করতে পারি।"}.get(conv["language"], "Sorry, nobody picked up. They'll call you back. I can still help in the meantime.")
        self.conv = conv
        async with tx(self.ws) as t:
            await t.run("update calls set conversation_id=%(v)s, status='in_progress', answered_at=coalesce(answered_at,now()) where id=%(i)s", v=conv["id"], i=self.row["id"])
        dg, dgc = keys["deepgram"]
        rk, rkc = keys["rumik"]
        stt_cfg, voice = self.agent["stt"], self.agent["voice"]
        transport = FastAPIWebsocketTransport(websocket=websocket, params=FastAPIWebsocketParams(serializer=serializer, audio_in_enabled=True, audio_out_enabled=True, audio_in_sample_rate=16000, audio_out_sample_rate=rate, add_wav_header=False, allowed_origins=[]))
        stt = STT["deepgram"](self, dg, dgc, stt_cfg)
        tts = TTS["rumik"](rk, rkc, voice)
        turns = UserTurnProcessor(user_turn_strategies=UserTurnStrategies(start=[VADUserTurnStartStrategy(), TranscriptionUserTurnStartStrategy()], stop=[SpeechTimeoutUserTurnStopStrategy(user_speech_timeout=float(stt_cfg.get("pause", .6)))]), user_idle_timeout=12)
        self.proc = AgentProcessor(self.ws, conv, hello, self)
        self.recorder = AudioBufferProcessor(num_channels=1, sample_rate=16000)
        proc, recorder = self.proc, self.recorder

        @turns.event_handler("on_user_turn_idle")
        async def _idle(_p: Any) -> None:
            await proc.idle()

        @recorder.event_handler("on_audio_data")
        async def _audio(_b: Any, audio: bytes, sr: int, ch: int) -> None:
            self.audio.append((audio, sr, ch))

        vad = VADProcessor(vad_analyzer=SileroVADAnalyzer(sample_rate=16000, params=VADParams(stop_secs=.2, start_secs=.2)))
        self.worker = PipelineWorker(Pipeline([transport.input(), vad, stt, turns, proc, tts, transport.output(), recorder, Meter(self)]), params=PipelineParams(audio_in_sample_rate=16000, audio_out_sample_rate=rate), enable_rtvi=False, idle_timeout_secs=120)

        @self.worker.event_handler("on_pipeline_error")
        async def _err(_w: Any, f: ErrorFrame) -> None:
            log.error("voice error: %s", security.mask(str(f.error))[:200])
            if not self.failed and re.search(r"connect|HTTP 4|HTTP 5|unusable|401|402|403", str(f.error), re.I):
                self.failed = True
                asyncio.get_running_loop().create_task(self._broken(str(f.error)[:200]))

        @transport.event_handler("on_client_disconnected")
        async def _gone(_t: Any, _c: Any) -> None:
            if self.worker:
                await self.worker.cancel()

        guards = [asyncio.create_task(self._clock()), asyncio.create_task(self._keep_place())]
        try:
            await WorkerRunner(handle_sigint=False).run(self.worker)
        finally:
            for g in guards:
                g.cancel()
            await asyncio.shield(self._after())

    async def _keep_place(self) -> None:
        """Tells the other processes this call is still speaking. If this process dies, the place frees itself."""
        while True:
            await asyncio.sleep(30)
            try:
                async with tx(self.ws) as t:
                    await t.run("update calls set admitted_at=now() where id=%(i)s and ended_at is null and status<>'transferring'", i=self.row["id"])
            except Exception as e:
                log.warning("place: %s", type(e).__name__)

    async def _quiet_moment(self, most: float = 20) -> None:
        """Waits until nobody is in the middle of a sentence."""
        end = time.monotonic() + most
        calm = 0
        while time.monotonic() < end and calm < 3:
            busy = self.speaking or self.words or (self.proc.task and not self.proc.task.done())
            calm = 0 if busy else calm + 1
            await asyncio.sleep(.3)

    async def _clock(self) -> None:
        """The only thing that ends a call by time. There is no limit at 8 or 10 minutes."""
        p, m = runtime.policy(self.agent), runtime.MINUTE
        gone = runtime.elapsed(self.conv)
        await asyncio.sleep(max(0, p["close_minutes"] - gone) * m)
        await self.arrange()
        await asyncio.sleep(max(.75, p["max_minutes"] - max(gone, p["close_minutes"])) * m)
        await self.wind_up("time limit")

    async def wind_up(self, reason: str) -> None:
        await self._quiet_moment(30)
        self.proc.closing = True
        line = TIME.get(self.proc.lang, TIME["en"])
        await runtime.add_line(self.ws, self.conv["id"], line)
        await self.proc.say(line)
        await self.finish_after_speech(reason)

    async def arrange(self) -> None:
        """Near the end: hand the caller, and everything they said, to a person now or by a call back. Once per conversation."""
        await self._quiet_moment()
        if self.proc.closing or self.transferred:
            return
        live = bool(self.agent.get("transfer_number") and self.provider and self.integration)
        async with tx(self.ws) as t:
            c = await t.get("conversations", self.conv["id"], lock=True)
            assert c
            if c["state"].get("arranged"):
                return
            c = await runtime.ensure_contact(t, c)
            await t.run("update conversations set state = state || '{\"arranged\": true}' where id=%(i)s", i=c["id"])
            self.proc.lang = c["language"]
            known = await t.all("select label, value from memory_items where conversation_id=%(c)s and status='active' order by created_at", c=c["id"])
            told = "Long call. They told us: " + ("; ".join(f"{k['label']}: {k['value']}" for k in known) or "see the conversation") + "."
            owner = await t.val("select owner_id from contacts where id=%(i)s", i=c["contact_id"])
            already = await t.one("select 1 x from tasks where contact_id=%(c)s and kind in ('callback','handover') and status in ('open','in_progress') and created_at>=%(s)s limit 1", c=c["contact_id"], s=c["created_at"])
            task = None if live or already else await t.insert("tasks", contact_id=c["contact_id"], lead_id=c["lead_id"], title="Call back: continue a long call", kind="callback", due_at=datetime.now(UTC) + timedelta(minutes=30), created_by="phone", assignee_id=owner, note=told[:1000])
            h = None if already and not live else await t.insert("handovers", conversation_id=c["id"], contact_id=c["contact_id"], reason="The call reached its longest length", summary=told[:2000], assignee_id=owner, status="requested" if live else "callback", task_id=task["id"] if task else None)
            if h:
                await crm.notify(t, "handover", "Continue a long call", told, f"/handovers?id={h['id']}", owner)
        line = (CONNECT if live else CALLBACK).get(self.proc.lang, (CONNECT if live else CALLBACK)["en"])
        await runtime.add_line(self.ws, self.conv["id"], line)
        await self.proc.say(line)
        if live and h:
            await self.act({"type": "transfer", "handover_id": str(h["id"])})

    async def _broken(self, why: str) -> None:
        """Speech has failed, so the agent cannot apologise aloud. Ring a colleague, or end the call and leave a task."""
        self.reason = f"voice failure: {why}"
        async with tx(self.ws) as t:
            await t.insert("tasks", contact_id=self.row["contact_id"], title="Call back: the voice service failed during a call", kind="callback", created_by="phone", note=security.mask(why))
            await crm.notify(t, "system", "A call failed: voice service", security.mask(why), "/integrations")
        if self.provider and self.agent.get("transfer_number") and self.worker:
            self.silent.set()
            await self.act({"type": "transfer"})
            return
        if self.provider and self.integration:
            try:  # the carrier can still speak
                await self.provider.transfer(self.row["external_call_id"], tel.hook(self.integration, "sorry"))
            except Exception as e:
                log.warning("sorry: %s", type(e).__name__)
        if self.worker:
            await self.worker.cancel()

    async def _after(self) -> None:
        async with tx(self.ws) as t:
            cid = self.row["id"]
            c = await t.get("calls", cid, lock=True)
            assert c
            if not self.transferred:
                await tel.finish(t, c, "ended", None, self.reason)
            await t.run("update conversations set state = state || %(s)s where id=%(i)s", s={"latency_ms": self.latency, "tts_ms": self.tts, "audio_ms": self.heard}, i=self.conv["id"])
        if self.audio:
            try:
                await self._save_recording()
            except Exception:
                log.exception("recording")
        if self.provider and not self.transferred and not self.reason.startswith("caller"):
            try:
                await self.provider.hangup(self.row["external_call_id"])
            except Exception as e:
                log.warning("hangup: %s", type(e).__name__)

    async def _save_recording(self) -> None:
        sr, ch = self.audio[0][1], self.audio[0][2]
        raw = b"".join(a for a, _, _ in self.audio)
        buf = BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(ch)
            w.setsampwidth(2)
            w.setframerate(sr)
            w.writeframes(raw)
        async with tx(self.ws) as t:
            days = await t.val("select coalesce((settings->'retention'->>'recording_days')::int, 90) from workspaces where id=vos_ws()")
            f = await storage.save(t, f"call-{self.row['id']}.wav", buf.getvalue(), "audio/wav", "recording")
            consent = await t.val("select id from consents where contact_id=(select contact_id from conversations where id=%(c)s) and purpose='recording' and granted order by created_at desc limit 1", c=self.conv["id"])
            await t.run("insert into recordings (workspace_id,call_id,file_id,status,consent_id,seconds,delete_after) values (vos_ws(),%(c)s,%(f)s,'stored',%(k)s,%(s)s,now()+make_interval(days=>%(d)s)) on conflict (workspace_id,call_id) do nothing", c=self.row["id"], f=f["id"], k=consent, s=len(raw) // (sr * ch * 2), d=days)
