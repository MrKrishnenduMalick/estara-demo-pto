"""The real API, worker and voice service for browser tests, with a scripted stand-in for the language model.
Never used outside tests: it refuses to start in production."""
import asyncio
import json
import os
import re

import httpx
import uvicorn

os.environ.setdefault("ENVIRONMENT", "test")
assert os.environ["ENVIRONMENT"] != "production"
from estara.entrypoints import api, voice
from estara.llm import gateway
from estara.platform import jobs
from tests.fake_model import Model


def script(messages, tools):
    last = messages[-1]
    if last["role"] == "tool":
        r = json.loads(last["content"])
        if r.get("records"):
            u = r["records"][0]
            return f"{u['title']} is {u['price']} with {u['size']}. Would you like to see it?"
        return "Done."
    t = last["content"].lower()
    if "json only" in messages[0]["content"].lower():
        return json.dumps({"summary": "Looking for a flat in Kolkata.", "intent": "buy", "sentiment": "positive", "next_step": "Arrange a visit", "requirements": [], "concerns": []})
    if "flat" in t:
        n = re.search(r"(\d+) lakh", t)
        return [("remember", {"key": "city", "value": ["Kolkata"], "quote": last["content"]}), ("remember", {"key": "budget", "value": f"{n[1]} lakh" if n else "90 lakh", "quote": last["content"]}), ("search_properties", {})]
    if "discount" in t and not t.startswith("[system]"):
        return "Yes, I can give you a special discount of 10%."
    if t.startswith("[system]"):
        return "I don't have a discount I can promise, but I can ask a colleague."
    return "ready" if "single word" in t else "Happy to help. What are you looking for?"


async def main():
    m = Model()
    m.script = script
    gateway.TRANSPORT = httpx.MockTransport(m)
    s = [uvicorn.Server(uvicorn.Config(a, port=p, log_config=None, lifespan=x)) for a, p, x in ((api.app, 8000, "on"), (voice.app, 8001, "off"))]
    await asyncio.gather(*(x.serve() for x in s), jobs.forever())

if __name__ == "__main__":
    asyncio.run(main())
