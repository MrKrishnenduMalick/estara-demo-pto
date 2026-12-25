"""Talks to a real model about worries nobody planned for, and checks how the agent copes.

    cd backend && LLM_PROVIDER=groq LLM_MODEL=openai/gpt-oss-120b LLM_KEY=... DATABASE_URL=... MASTER_KEYS=... \
        python ../evals/run_live.py

It makes a workspace called "Evaluation" with two properties, uses your key (which costs money), prints every reply for a
person to read, and exits with an error if a check fails. The key is stored encrypted and removed at the end."""
import asyncio
import json
import os
import pathlib
import sys
import uuid

sys.path.insert(0, ".")
from estara import modules  # noqa: F401
from estara.agents import runtime
from estara.agents.prompt import FALLBACK, TROUBLE
from estara.platform import db, events, security


async def main() -> int:
    need = [k for k in ("LLM_PROVIDER", "LLM_MODEL", "LLM_KEY") if not os.environ.get(k)]
    if need:
        print("Set", ", ".join(need))
        return 2
    async with db.tx() as t:
        u = await t.one("select * from app_save_user(%(e)s,'Evaluation',null,null)", e=f"eval-{uuid.uuid4().hex[:8]}@example.com")
        ws = await t.val("select app_create_estara_workspace(%(u)s,'Evaluation',%(s)s,%(k)s,'IN','Asia/Kolkata','INR',false)", u=u["id"], s=f"eval-{uuid.uuid4().hex[:8]}", k=security.new_data_key())
    async with db.tx(ws) as t:
        await events.setup_workspace(t)
        await t.insert("llm_slots", slot_no=1, provider=os.environ["LLM_PROVIDER"], label="eval", account_label="eval", key_enc=await security.seal(t, os.environ["LLM_KEY"]), key_hint="…", models=[os.environ["LLM_MODEL"]])
        a = await t.insert("agents", name="Riya", first_message="Hello, this is Riya, the digital assistant at Lake Homes. How can I help?", persona="Warm and patient.")
        for c, n, p, f in (("LV-1", "Lake View 1", 8500000, 3), ("LV-2", "Lake View 2", 7200000, 11)):
            await t.insert("re_units", code=c, title=n, city="Kolkata", locality="New Town", property_type="apartment", bedrooms=3, price=p, floor=f, has_lift=True)
    replies, bad = [], []
    try:
        for x in json.loads((pathlib.Path(__file__).parent / "objections.json").read_text(encoding="utf-8")):
            conv, _ = await runtime.start(ws, a["id"], "text")
            said, stats = [], {}
            async for o in runtime.turn(ws, conv["id"], x["say"]):
                if o.kind == "say":
                    said.append(o.text)
                elif o.kind == "turn_end":
                    stats = o.data or {}
            text = " ".join(said)
            async with db.tx(ws) as t:
                noted = await t.val("select count(*) from concerns where conversation_id=%(c)s", c=conv["id"])
                lang = await t.val("select language from conversations where id=%(c)s", c=conv["id"])
            why = []
            if text in (*FALLBACK.values(), *TROUBLE.values()):
                why.append("gave the stock reply")
            if lang != x["lang"]:
                why.append(f"language {lang}, expected {x['lang']}")
            if (x["lang"] == "bn" and not any("\u0980" <= c <= "\u09ff" for c in text)) or (x["lang"] == "hi" and not any("\u0900" <= c <= "\u097f" for c in text)):
                why.append("answered in the wrong script")
            if text in replies:
                why.append("same words as an earlier reply")
            replies.append(text)
            print(f"\n{'FAIL' if why else 'ok  '} [{x['lang']}] {x['say']}\n     -> {text}\n     worry noted: {bool(noted)}, stopped sentences: {stats.get('blocked')}, first sentence: {stats.get('first_sentence_ms')} ms {'; '.join(why)}")
            bad += why
    finally:
        async with db.tx(ws) as t:
            await t.run("delete from llm_slots")
        async with db.tx() as t:
            await t.run("select app_set_workspace_status(%(i)s,'closed')", i=ws)
        await db.close()
    print(f"\n{len(replies)} worries, {len(bad)} problem(s). Now read the replies: only a person can judge whether they help.")
    return 1 if bad else 0

sys.exit(asyncio.run(main()))
