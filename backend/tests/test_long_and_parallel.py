import asyncio
import json

import httpx

from .test_ai import agent, chat, find, upload
from .test_voice import Phone, ring, server, settled, speech, until  # noqa: F401


async def test_forty_turns_keep_early_requirements(workspace, slot, model):
    o = await workspace(); await slot(o); a = await agent(o); cid, say = await chat(o, a)
    model.script = lambda m, t: "Noted." if m[-1]["role"] == "tool" else [("remember", {"key": "budget", "value": 7500000, "quote": "at most 75 lakh"})]
    await say("I can pay at most 75 lakh")
    langs = ["What about the area?", "और बताइए, स्कूल पास में है क्या", "Aur kya kya facility hai batao", "আর কি কি আছে বলুন তো"]
    model.script = lambda m, t: "Your limit is 75 lakh, and I will keep to that."
    for i in range(39):
        said, r = await say(langs[i % 4])
        assert said == "Your limit is 75 lakh, and I will keep to that.", i
    m = model.requests[-1][1]["messages"]
    assert "7500000" in m[0]["content"] and len(m) <= 42
    assert len((await o.get(f"/v1/conversations/{cid}/detail"))["turns"]) == 81


async def test_two_calls_at_once_do_not_mix(workspace, slot, model, speech, server):  # noqa: F811
    a, b = await workspace(), await workspace()
    await slot(a); await slot(b)
    model.script = lambda m, t: "You said mango." if "mango" in str(m) else "You said apple."
    async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{server}") as v:
        _, _, u1 = await ring(a, v, speech, "+913347000001"); _, _, u2 = await ring(b, v, speech, "+913347000002")
        async with Phone(server, u1) as p1:
            await until(lambda: len(speech.ears) == 1 and p1.audio)
            async with Phone(server, u2) as p2:
                await until(lambda: len(speech.ears) == 2 and p2.audio); await asyncio.sleep(.5)
                first, second = speech.ears
                speech.ears = [first]; await speech.hear("I like mango")
                speech.ears = [second]; await speech.hear("I like apple")
                await until(lambda: {"You said mango.", "You said apple."} <= set(speech.said))
                await asyncio.sleep(.5)
        for o, w in ((a, "mango"), (b, "apple")):
            c = await settled(o, server)
            t = (await o.get(f"/v1/conversations/{c['conversation_id']}/detail"))["turns"]
            assert t[1]["text"] == f"I like {w}" and t[2]["text"] == f"You said {w}."


async def test_typed_notes_and_json_sources(workspace, work, model):
    o = await workspace()
    r = await o.post("/v1/knowledge/texts", {"title": "Parking policy", "text": "Policy: visitor parking costs 50 rupees per hour. Refund policy applies."}); await work()
    d = await o.get(f"/v1/r/documents/{r['document']['id']}")
    assert d["category"] == "Policy" and d["status"] == "pending"
    await upload(o, work, "branches.json", json.dumps({"branches": [{"city": "Howrah", "opening hours": "10 am to 6 pm"}, {"city": "Salt Lake", "opening hours": "9 am to 5 pm"}]}).encode())
    assert "10 am to 6 pm" in (await find(o, "Howrah opening hours"))["results"][0]["text"]
