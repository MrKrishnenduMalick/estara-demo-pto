"""How long a call may be, how many may speak at once, and what the caller is told at the start."""
import asyncio
import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from estara.agents import runtime
from estara.crm import rules
from estara.platform.db import tx
from estara.telephony import providers, service

from .test_ai import agent, chat, last_user, tool_results
from .test_telephony import line, path
from .test_voice import TOLD, Phone, ring, server, settled, speech, until  # noqa: F401

A = {"max_minutes": 15, "call_policy": {}}


def test_nothing_presses_a_call_to_end_before_its_time():
    got = {m: runtime.pace(A, {}, m)[0] for m in (0, 3, 4.9, 5, 8, 9, 10, 10.9, 11, 12, 13.9, 14, 15)}
    assert got == {0: "early", 3: "early", 4.9: "early", 5: "steady", 8: "steady", 9: "steady", 10: "steady", 10.9: "steady", 11: "offer", 12: "offer", 13.9: "offer", 14: "close", 15: "close"}
    assert runtime.pace(A, {"offered_turn": 3}, 12)[0] == "offered"
    assert "do not mention the time" in runtime.pace(A, {}, 9)[1] and "3 to 5 minutes" in runtime.pace(A, {}, 1)[1]


async def test_lengths_are_configurable_within_safe_limits(workspace):
    o = await workspace(); a = await agent(o)
    for bad in ({"max_minutes": 8}, {"max_minutes": 45}, {"call_policy": {"offer_minutes": 7}}, {"call_policy": {"close_minutes": 15}}, {"call_policy": {"x": 1}}): await o.patch(f"/v1/r/agents/{a['id']}", bad, 422)
    r = await o.patch(f"/v1/r/agents/{a['id']}", {"max_minutes": 20, "call_policy": {"target_minutes": 4, "offer_minutes": 12, "close_minutes": 18}}); assert r["max_minutes"] == 20


async def test_the_model_is_told_once_to_offer_a_colleague(workspace, slot, model):
    o = await workspace(); await slot(o); a = await agent(o); conv, _ = await runtime.start(o.ws, a["id"], "phone")

    async def say(minutes):
        async with tx(o.ws) as t: await t.run("update conversations set created_at=%(c)s", c=datetime.now(UTC) - timedelta(minutes=minutes))
        async for _ in runtime.turn(o.ws, conv["id"], "Tell me more please"): pass
        return model.requests[-1][1]["messages"][0]["content"]
    assert "offer once" not in await say(9) and "offer once" in await say(11.5) and "already offered" in await say(12.5) and "has to end soon" in await say(14.2)


async def test_a_long_call_is_handed_over_politely_and_never_cut_early(workspace, slot, model, speech, server, monkeypatch):  # noqa: F811
    """Minutes are half-second long here. The caller keeps talking throughout; the line must stay open to the end."""
    monkeypatch.setattr(runtime, "MINUTE", .9)
    o = await workspace(); await slot(o); model.script = lambda m, t: f"Answer to {last_user(m).split()[-1]}."
    async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{server}") as v:
        _, _, url = await ring(o, v, speech, "+913345000060")
        async with Phone(server, url) as ph:
            await until(lambda: ph.audio and speech.ears); n = 0
            while not any("call you back" in s for s in speech.said):
                assert not ph.closed.is_set() and n < 40
                n += 1; await speech.hear(f"Please tell me about point{n}"); await asyncio.sleep(1.2)
            await asyncio.wait_for(ph.closed.wait(), 30)
        c = await settled(o, server)
    assert n >= 5 and c["end_reason"] == "time limit" and c["duration_seconds"] >= 12
    assert any(s.startswith("I have to end the call here") for s in speech.said) and sum("asked a colleague to call you back" in s for s in speech.said) == 1
    d = await o.get(f"/v1/conversations/{c['conversation_id']}/detail")
    assert d["handovers"][0]["status"] == "callback" and any("call you back" in t["text"] for t in d["turns"])
    t = (await o.get("/v1/r/tasks"))["items"]; assert [x["title"] for x in t] == ["Call back: continue a long call"]
    answers = [s for s in speech.said if s.startswith("Answer")]; assert len(answers) == len(set(answers))


async def test_near_the_end_a_call_with_a_transfer_number_is_connected_once(workspace, slot, model, speech, server, monkeypatch):  # noqa: F811
    seen = []
    monkeypatch.setattr(providers, "TRANSPORT", httpx.MockTransport(lambda r: seen.append(r) or httpx.Response(202, json={}))); monkeypatch.setattr(runtime, "MINUTE", .3)
    o = await workspace(); await slot(o)
    async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{server}") as v:
        i, _, url = await ring(o, v, speech, "+913345000061", transfer_number="+919999900009")
        async with Phone(server, url) as ph:
            await until(lambda: ph.audio); await until(lambda: seen, 30)
        c = await settled(o, server); assert c["status"] == "transferring" and c["admitted_at"] is None
        h = (await o.get("/v1/r/handovers"))["items"][0]; assert "longest length" in h["reason"] and h["status"] == "requested"
        r = await v.post(path(i, "bridged"), params={"call": c["id"], "h": h["id"]}, data={"DialStatus": "no-answer"}); assert "<Stream" in r.text  # back to the agent, context kept
        n = len(seen)
        async with Phone(server, r.text.split(">")[2].split("<")[0]) as ph:
            await until(lambda: any("nobody picked up" in s for s in speech.said)); await asyncio.wait_for(ph.closed.wait(), 30)
        c = await settled(o, server); assert c["status"] == "ended" and not any(b"/transfer" in q.content for q in seen[n:])  # it does not ring them again


# ---------------------------------------------------------------- how many calls speak at once
async def test_only_as_many_calls_speak_as_the_plan_allows(workspace):
    o = await workspace(); i, a, _ = await line(o, number="+913345000062")
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=__import__("estara.entrypoints.voice", fromlist=["app"]).app), base_url="http://voice.test") as v:
        async def come(k): return (await v.post(path(i, "answer"), data={"CallUUID": f"q{k}", "From": f"+91984000{k:04d}", "To": "+913345000062", "Event": "StartApp"})).text
        assert (await o.get("/v1/voice-lines")) == {"in_use": 0, "capacity": 1, "waiting": 0, "set": False}
        from estara.platform import security
        async with tx(o.ws) as t: r = await t.insert("integrations", kind="voice", provider="rumik", label="r", secrets_enc=await security.seal(t, {"api_key": "k"}), config={"max_concurrent": 1})
        for cap in (1, 2, 4, 8):
            async with tx(o.ws) as t:
                await t.run("update calls set ended_at=now(), status='ended'"); await t.update("integrations", r["id"], config={"max_concurrent": cap})
            got = await asyncio.gather(*(come(cap * 100 + k) for k in range(cap + 3)))
            assert sum("<Stream" in g for g in got) == cap and sum("<Wait" in g and "/hold?call=" in g for g in got) == 3, cap
            s = await o.get("/v1/voice-lines"); assert s["in_use"] == cap == s["capacity"] and s["waiting"] == 3
        # A line comes free: the one who has waited longest gets it, and only that one.
        q = [c for c in (await o.get("/v1/r/calls?status=ringing"))["items"] if c["hold_count"] and not c["admitted_at"] and not c["ended_at"]]; q.sort(key=lambda c: c["started_at"])
        async with tx(o.ws) as t: await t.run("update calls set ended_at=now(), status='ended' where id=(select id from calls where admitted_at is not null and ended_at is null limit 1)")
        async def again(c): return (await v.post(path(i, "hold"), params={"call": c["id"]}, data={"CallUUID": c["external_call_id"]})).text
        assert "<Wait" in await again(q[1]) and "<Stream" in await again(q[0]) and "<Wait" in await again(q[2])
        for _ in range(service.HOLDS - 1): last = await again(q[2])
        assert "call you back" in last and "<Hangup" in last
        c = next(x for x in (await o.get("/v1/r/calls"))["items"] if x["id"] == q[2]["id"]); assert c["end_reason"] == "all lines busy"
        assert "Call back: every line was busy" in [t["title"] for t in (await o.get("/v1/r/tasks"))["items"]]
        # A process that died does not keep its lines: they free themselves.
        async with tx(o.ws) as t: await t.run("update calls set admitted_at=now()-interval '2 minutes' where admitted_at is not null and ended_at is null")
        assert (await o.get("/v1/voice-lines"))["in_use"] == 0


async def test_when_waiting_is_over_a_colleague_is_rung(workspace):
    o = await workspace(); i, a, n = await line(o, number="+913345000063", transfer_number="+919999900010")
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=__import__("estara.entrypoints.voice", fromlist=["app"]).app), base_url="http://voice.test") as v:
        d = {"CallUUID": "w1", "From": "+919840000201", "To": "+913345000063", "Event": "StartApp"}; await v.post(path(i, "answer"), data=d)
        r = (await v.post(path(i, "answer"), data={**d, "CallUUID": "w2", "From": "+919840000202"})).text
        c = next(x for x in (await o.get("/v1/r/calls"))["items"] if x["external_call_id"] == "w2")
        for _ in range(service.HOLDS): r = (await v.post(path(i, "hold"), params={"call": c["id"]}, data={"CallUUID": "w2"})).text
        assert "+919999900010" in r
        r = (await v.post(path(i, "bridged"), params={"call": c["id"]}, data={"DialStatus": "no-answer"})).text
        assert "call you back" in r and "Call back: every line was busy" in [t["title"] for t in (await o.get("/v1/r/tasks"))["items"]]


async def test_reply_time_is_measured_from_the_callers_last_word_to_sound(workspace, slot, model, speech, server):  # noqa: F811
    o = await workspace(); await slot(o); model.script = lambda m, t: "Of course."
    async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{server}") as v:
        _, _, url = await ring(o, v, speech, "+913345000064")
        async with Phone(server, url) as ph:
            await until(lambda: "Hello" in speech.said and speech.ears and ph.audio); await asyncio.sleep(.8)
            await speech.hear("Tell me something"); await until(lambda: "Of course." in speech.said); await asyncio.sleep(1)
        await settled(o, server)
    s = (await o.get("/v1/reports/calls"))["speed"]
    assert all(s[k]["n"] == 1 and s[k]["typical_ms"] > 0 for k in ("latency_ms", "tts_ms", "audio_ms")) and s["audio_ms"]["typical_ms"] >= s["latency_ms"]["typical_ms"]


# ---------------------------------------------------------------- what the caller is told, and may refuse
def test_every_country_and_language_says_it_is_an_ai_and_writes_things_down():
    for country in rules.COUNTRY:
        for lang, (ai, kept) in {"en": ("AI assistant", "written down"), "hi": ("AI असिस्टेंट", "लिखी"), "hinglish": ("AI assistant", "likhi"), "bn": ("AI সহকারী", "লিখে")}.items():
            s = rules.disclosure({"country": country, "settings": {}}, lang); assert ai in s and kept in s, (country, lang)
    assert rules.disclosure({"country": "IN", "settings": {"compliance": {"text": {"en": "Our own words."}}}}, "en") == "Our own words."
    assert rules.disclosure({"country": "IN", "settings": {"compliance": {"disclose_transcript": False}}}, "en") == "I'm an AI assistant."


async def test_the_disclosure_is_kept_as_proof_and_cannot_be_switched_off(workspace, slot, model, speech, server):  # noqa: F811
    o = await workspace(); await slot(o); await o.patch("/v1/workspace", {"settings": {"compliance": {"disclose_ai": False}}}, 422)
    async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{server}") as v:
        _, _, url = await ring(o, v, speech, "+913345000065")
        async with Phone(server, url) as ph:
            await until(lambda: ph.audio); await until(lambda: "Hello" in speech.said); await asyncio.sleep(1)
        c = await settled(o, server)
    assert c["disclosed_at"] and c["disclosure_text"] == TOLD


async def test_talking_over_the_disclosure_brings_it_back(workspace, slot, model, speech, server):  # noqa: F811
    o = await workspace(); await slot(o); model.script = lambda m, t: "Sure."; speech.seconds = 6
    async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{server}") as v:
        _, _, url = await ring(o, v, speech, "+913345000066")
        async with Phone(server, url) as ph:
            await until(lambda: ph.audio and speech.ears); await speech.hear("Hello hello I want a flat"); speech.seconds = .3
            await until(lambda: "Sure." in speech.said); await asyncio.sleep(1.5)
        c = await settled(o, server)
    assert speech.said.count(TOLD) == 2 and speech.said.index("Sure.") > 1 and c["disclosed_at"]


async def test_refusing_a_transcript_means_the_words_are_not_kept(workspace, slot, model, work):
    o = await workspace(); await slot(o); a = await agent(o); cid, say = await chat(o, a)
    model.script = lambda m, t: "Understood, thank you." if tool_results(m) else [("record_consent", {"purpose": "transcription", "agrees": False, "quote": "do not write down"}), ("remember", {"key": "city", "value": ["Kolkata"], "quote": "in Kolkata"})]
    await say("Please do not write down what I say. I want a home in Kolkata"); model.requests.clear()
    await o.post(f"/v1/conversations/{cid}/end"); await work()
    d = await o.get(f"/v1/conversations/{cid}/detail")
    assert "write down" not in json.dumps(d) and all(t["text"].startswith("(not kept") for t in d["turns"]) and d["memory"][0]["value"] == ["Kolkata"] and "write down what" not in str(model.requests)


_ = pytest
