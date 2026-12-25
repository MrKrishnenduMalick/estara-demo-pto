"""Not a pass/fail target: prints how reply time changes with simultaneous calls. Run with: pytest -s -m capacity"""
import asyncio
import os
import resource
import statistics
import time

import httpx
import pytest

from .test_voice import Phone, ring, server, settled, speech, until  # noqa: F401


@pytest.mark.capacity
@pytest.mark.skipif(not os.environ.get("CAPACITY"), reason="set CAPACITY=1,4,8 to measure")
async def test_reply_time_under_load(workspace, slot, model, speech, server):  # noqa: F811
    model.script = lambda m, t: f"Reply {m[-1]['content'][-4:]}."
    n0 = 0
    for size in map(int, os.environ["CAPACITY"].split(",")):
        lines, phones = [], []
        async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{server}", timeout=30) as v:
            for _ in range(size):
                o = await workspace(); await slot(o); n0 += 1
                lines.append((o, (await ring(o, v, speech, f"+9133480{n0:05d}"))[2]))
            speech.ears.clear(); speech.said.clear()
            for _, u in lines:
                p = Phone(server, u); await p.__aenter__(); phones.append(p); await until(lambda k=len(phones): len(speech.ears) == k, 30)
            await asyncio.sleep(3)
            ears, took, c0, w0 = list(speech.ears), [], resource.getrusage(resource.RUSAGE_SELF).ru_utime, time.monotonic()

            async def one(i, r):
                tag = f"q{i:02d}{r}"; speech_for = type(speech)(); speech_for.ears = [ears[i]]; t = time.monotonic()
                await speech_for.hear(f"tell me something about item {tag}")
                await until(lambda: f"Reply {tag}." in speech.said, 30); took.append(time.monotonic() - t)
            for r in range(4):
                await asyncio.gather(*(one(i, r) for i in range(size))); await asyncio.sleep(1)
            cpu = (resource.getrusage(resource.RUSAGE_SELF).ru_utime - c0) / (time.monotonic() - w0)
            for p in phones: await p.__aexit__()
            for o, _ in lines: await settled(o, server)
        print(f"\n{size:3d} call(s): typical {statistics.median(took):.2f} s, slowest {max(took):.2f} s from end of words to speech request; {cpu:.2f} processor cores (callers and stand-ins included)")


@pytest.mark.capacity
@pytest.mark.skipif(not os.environ.get("LONG_CALL"), reason="set LONG_CALL=600 for a ten-minute call in real time")
async def test_a_long_call_in_real_time(workspace, slot, model, speech, server):  # noqa: F811
    """One question every eight seconds. Every one is answered once, in order, and the line stays up."""
    seconds = int(os.environ["LONG_CALL"])
    o = await workspace(); await slot(o)
    model.script = lambda m, t: f"Answer to {m[-1]['content'].split()[-1]}."
    async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{server}", timeout=30) as v:
        _, _, url = await ring(o, v, speech, "+913348900001", max_minutes=30)
        rss0 = 0
        async with Phone(server, url) as ph:
            await until(lambda: ph.audio and speech.ears); began, n = time.monotonic(), 0
            while time.monotonic() - began < seconds:
                n += 1; await speech.hear(f"Please tell me about point{n}"); await until(lambda k=n: f"Answer to point{k}." in speech.said, 15); await asyncio.sleep(8)
                rss0 = rss0 or resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
            assert not ph.closed.is_set()
        c = await settled(o, server)
    answers = [x for x in speech.said if x.startswith("Answer")]
    assert answers == [f"Answer to point{i}." for i in range(1, n + 1)]
    d = await o.get(f"/v1/conversations/{c['conversation_id']}/detail")
    assert len([t for t in d["turns"] if t["role"] == "user"]) == n
    print(f"\n{c['duration_seconds']} s call, {n} questions, each answered once; memory grew {(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss - rss0) / 1024:.0f} MB")


@pytest.mark.capacity
@pytest.mark.skipif(not os.environ.get("FULL_CALL"), reason="set FULL_CALL=1 for a complete fifteen-minute call in real time")
async def test_a_full_length_call_in_real_time(workspace, slot, model, speech, server):  # noqa: F811
    """The normal settings, the normal clock. The caller never stops talking; the line stays open past 8, 10 and 12 minutes."""
    o = await workspace(); await slot(o); prompts = {}
    model.script = lambda m, t: f"Answer to {[x['content'] for x in m if x['role'] == 'user'][-1].split()[-1]}."
    async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{server}", timeout=30) as v:
        _, _, url = await ring(o, v, speech, "+913348900002")
        async with Phone(server, url) as ph:
            await until(lambda: ph.audio and speech.ears); began, n, arranged = time.monotonic(), 0, None
            while not ph.closed.is_set() and time.monotonic() - began < 1000:
                n += 1; await speech.hear(f"Please tell me about point{n}"); await asyncio.sleep(6)
                at = (time.monotonic() - began) / 60
                prompts[round(at, 1)] = next((w for w in ("offer once", "already offered", "has to end soon", "do not mention the time") if w in model.requests[-1][1]["messages"][0]["content"]), "early")
                arranged = arranged or (at if any("call you back" in s for s in speech.said) else None)
            ended = (time.monotonic() - began) / 60
        c = await settled(o, server)
    print(f"\nopen for {ended:.1f} min; call back arranged at {arranged:.1f} min; {n} questions; stages {sorted(set(prompts.values()))}; ended because: {c['end_reason']}")
    answers = [x for x in speech.said if x.startswith("Answer")]
    assert ended >= 14.9 and 13.9 <= arranged <= 14.8 and c["end_reason"] == "time limit" and len(answers) == len(set(answers)) and len(answers) >= n - 4
