"""Versioned, human-approved knowledge. Only passages of the approved version of a verified document are ever
found; a new version waits beside the live one until somebody approves it."""
from __future__ import annotations

import asyncio
import re
from datetime import date
from typing import Any
from urllib.parse import urljoin

import httpx

from ..crm.service import notify
from ..llm import gateway
from ..platform import jobs, security, storage
from ..platform.db import Tx, tx
from ..platform.errors import Problem
from . import text

TRANSPORT: httpx.AsyncBaseTransport | None = None


async def fetch_url(url: str) -> bytes:
    """Each redirect is checked again, so a public page cannot lead inside our network."""
    async with httpx.AsyncClient(timeout=20, transport=TRANSPORT, headers={"User-Agent": "ESTARA-Knowledge/1.0"}) as http:
        for _ in range(4):
            if TRANSPORT is None:
                await asyncio.to_thread(security.public_url, url)
            async with http.stream("GET", url) as r:
                if r.is_redirect:
                    url = urljoin(url, r.headers["location"])
                    continue
                if r.status_code != 200:
                    raise Problem(422, f"The page answered with HTTP {r.status_code}")
                body = b""
                async for b in r.aiter_bytes():
                    body += b
                    if len(body) > 5_000_000:
                        raise Problem(413, "That page is too large")
                if not any(x in r.headers.get("content-type", "") for x in ("html", "json")) and "text" not in r.headers.get("content-type", ""):
                    raise Problem(422, "That address is not a web page. Upload the file instead.")
                return body
    raise Problem(422, "The page redirects too many times")


def page_name(body: bytes) -> str:
    return "page.json" if body.lstrip()[:1] in (b"{", b"[") else "page.html"


async def add_version(t: Tx, doc: dict[str, Any], content: bytes, *, file_id: Any = None, by: Any = None) -> dict[str, Any] | None:
    h = security.sha(content)
    last = await t.one("select content_hash, version from document_versions where document_id=%(d)s order by version desc limit 1", d=doc["id"])
    if last and last["content_hash"] == h:
        return None
    v = await t.insert("document_versions", document_id=doc["id"], version=(last["version"] if last else 0) + 1, content_hash=h, file_id=file_id, uploaded_by=by)
    assert v
    await jobs.enqueue(t, "knowledge.process", {"version_id": str(v["id"])}, key=f"kb:{v['id']}", max_attempts=4)
    return v


@jobs.job("knowledge.process")
async def process(ws: Any, p: dict[str, Any]) -> None:
    async with tx(ws) as t:
        v = await t.get("document_versions", p["version_id"])
        if not v or v["status"] not in ("processing", "failed"):
            return
        f = await t.get("files", v["file_id"])
        doc = await t.get("documents", v["document_id"])
    assert f and doc
    try:
        data = await storage.read(f)
        ext = f["name"].rsplit(".", 1)[-1].lower()
        if ext == "html":
            pages = [{"page": None, "text": text.from_html(data.decode("utf-8", "replace"))[1], "ocr": False}]
        else:
            pages = await asyncio.to_thread(text.extract, ext, data)
        parts = await asyncio.to_thread(text.split, pages)
        if not parts:
            raise ValueError("No readable text was found")
    except ValueError as exc:
        async with tx(ws) as t:
            await t.update("document_versions", v["id"], status="failed", error=str(exc)[:300])
            await notify(t, "knowledge", f"Could not read {doc['title']}", str(exc), "/knowledge")
        return
    async with tx(ws) as t:
        await t.run("delete from chunks where version_id=%(v)s", v=v["id"])
        for i, c in enumerate(parts):
            await t.insert("chunks", version_id=v["id"], ordinal=i, **c)
        if not doc["category"]:
            await t.update("documents", doc["id"], category=text.classify(doc["title"], pages[0]["text"]))
        await t.update("document_versions", v["id"], status="pending", error=None, pages=[{"page": x["page"], "ocr": x["ocr"], "chars": len(x["text"])} for x in pages], chunk_count=len(parts), embedded_count=0)
        await notify(t, "knowledge", f"Ready for review: {doc['title']}", f"Version {v['version']} has {len(parts)} passages", "/knowledge")
        await jobs.enqueue(t, "knowledge.embed", {"version_id": str(v["id"])}, key=f"embed:{v['id']}:{len(parts)}")


@jobs.job("knowledge.embed")
async def embed_version(ws: Any, p: dict[str, Any]) -> None:
    while True:
        async with tx(ws) as t:
            rows = await t.all("select id, section, text from chunks where version_id=%(v)s and embedding is null order by ordinal limit 64", v=p["version_id"])
        if not rows:
            return
        got = await gateway.embed(ws, [f"{r['section'] or ''}\n{r['text']}".strip() for r in rows])
        if got is None:
            return  # no embedding key: word search still works, and the document page says so
        async with tx(ws) as t:
            for r, vec in zip(rows, got[0], strict=True):
                await t.run("update chunks set embedding=%(e)s::vector, embedding_model=%(m)s where id=%(i)s", e=str(vec).replace(" ", ""), m=got[1], i=r["id"])
            await t.run("update document_versions set embedded_count=(select count(*) from chunks where version_id=%(v)s and embedding is not null) where id=%(v)s", v=p["version_id"])


async def decide(t: Tx, doc_id: Any, version_id: Any, decision: str, actor: str, note: str | None = None, review_by: date | None = None) -> dict[str, Any]:
    doc, v = await t.get("documents", doc_id, lock=True), await t.get("document_versions", version_id, lock=True)
    if not doc or not v or v["document_id"] != doc["id"]:
        raise Problem(404, "Document not found")
    if v["status"] not in (("pending", "rejected", "superseded") if decision == "verified" else ("pending", "verified")):
        raise Problem(409, f"This version is {v['status']}")
    await t.insert("verifications", document_id=doc_id, version_id=version_id, decision=decision, note=note, actor=actor)
    if decision == "verified":
        if doc["approved_version_id"] and doc["approved_version_id"] != v["id"]:
            await t.update("document_versions", doc["approved_version_id"], status="superseded")
        await t.update("document_versions", version_id, status="verified")
        r = await t.update("documents", doc_id, status="verified", approved_version_id=version_id, review_by=review_by or (doc["review_by"] if doc["review_by"] and doc["review_by"] > date.today() else None))
    else:
        await t.update("document_versions", version_id, status="rejected")
        live = doc["approved_version_id"] and doc["approved_version_id"] != v["id"]
        r = doc if live else await t.update("documents", doc_id, status="rejected", approved_version_id=None)
    assert r
    return r


@jobs.job("knowledge.review", every=3600)
async def expire(ws: Any, _p: dict[str, Any]) -> None:
    async with tx(ws) as t:
        for d in await t.all("update documents set status='needs_review' where status='verified' and review_by < current_date returning title"):
            await notify(t, "knowledge", f"Review needed: {d['title']}", "Its review date passed, so the agent has stopped using it.", "/knowledge")


LIVE = "documents d join chunks k on k.version_id=d.approved_version_id where d.status='verified' and (%(staff)s or d.visibility='agent') and (%(agent)s::text is null or d.agent_ids='[]' or d.agent_ids ? %(agent)s)"
MIN_COSINE, MIN_COVERAGE = 0.40, 0.5


async def search(ws: Any, query: str, *, agent_id: Any = None, limit: int = 5, staff: bool = False) -> dict[str, Any]:
    """Words, spelling-tolerant words and meaning, fused by rank, re-ranked, and cut off below a threshold.
    `conflict` is true when two approved documents give different numbers for the same thing."""
    q = text.terms(query)
    if not q:
        return {"results": [], "conflict": False, "semantic": False}
    vec, semantic, why = None, False, None
    try:
        got = await gateway.embed(ws, [query])
        vec = str(got[0][0]).replace(" ", "") if got else None
        semantic = bool(got)
        why = None if got else "No key is set up for embeddings"
    except gateway.LLMError as exc:
        why = f"Embeddings failed: {exc.kind}"
    base = {"staff": staff, "agent": str(agent_id) if agent_id else None}
    cols = "k.id, k.text, k.section, k.page, k.is_table, k.version_id, d.id document_id, d.title, d.category"
    async with tx(ws) as t:
        lists = [await t.all(f"select {cols} from {LIVE} and k.tsv @@ to_tsquery('simple', %(q)s) order by ts_rank_cd(k.tsv, to_tsquery('simple', %(q)s)) desc limit 30", q=" | ".join(f"{w}:*" for w in q), **base),
                 await t.all(f"select {cols} from {LIVE} and %(s)s <%% k.text order by word_similarity(%(s)s, k.text) desc limit 20", s=" ".join(q), **base)]
        if vec:
            # Every workspace shares the index, so a plain index scan could return only other workspaces' rows and
            # come back short. pgvector 0.8 keeps scanning; older versions compare every passage instead.
            v8 = await t.val("select string_to_array(extversion,'.')::int[] >= array[0,8] from pg_extension where extname='vector'")
            await t.run("select set_config('hnsw.iterative_scan','relaxed_order',true), set_config('hnsw.ef_search','100',true)" if v8 else "select set_config('enable_indexscan','off',true)")
            lists.append(await t.all(f"select {cols}, 1-(k.embedding <=> %(v)s::vector) cosine from {LIVE} and k.embedding is not null order by k.embedding <=> %(v)s::vector limit 30", v=vec, **base))
    pool: dict[Any, dict[str, Any]] = {}
    for rows in lists:
        for rank, r in enumerate(rows):
            x = pool.setdefault(r["id"], {**r, "rrf": 0.0, "cosine": 0.0})
            x["rrf"] += 1 / (60 + rank)
            x["cosine"] = max(x["cosine"], r.get("cosine") or 0)
    for x in pool.values():
        body = set(text.terms(f"{x['title']} {x['section'] or ''} {x['text']}"))
        x["coverage"] = sum(w in body or (len(w) > 4 and any(b.startswith(w[:-1]) or (w.startswith(b) and len(b) > 4) for b in body)) for w in q) / len(q)
        head = set(text.terms(f"{x['title']} {x['section'] or ''}"))
        x["score"] = .45 * x["coverage"] + .4 * x["cosine"] + .1 * (len(head & set(q)) / len(q)) + 1.5 * x["rrf"]
    hits = sorted((x for x in pool.values() if (x["cosine"] >= MIN_COSINE and (x["coverage"] > 0 or x["cosine"] >= .5)) or x["coverage"] >= MIN_COVERAGE), key=lambda x: -x["score"])
    if hits:
        hits = [h for h in hits if h["score"] >= hits[0]["score"] * .6][:limit]
    return {"results": hits, "conflict": _conflict(hits, q), "semantic": semantic, "note": why}


def _conflict(hits: list[dict[str, Any]], q: list[str]) -> bool:
    """Same subject, different documents, different numbers in the sentences that answer the question."""
    from ..agents.claims import numbers

    def lines(h: dict[str, Any]) -> list[tuple[set[str], set[Any]]]:
        out = []
        for s in re.split(r"(?<=[.!?।])\s+|\n", h["text"]):
            w = set(text.terms(s))
            if len(w & set(q)) >= max(1, len(q) * .5) and (n := {(x.value, x.unit) for x in numbers(s)}):
                out.append((w, n))
        return out
    for i, a in enumerate(hits):
        for b in hits[i + 1:]:
            if a["document_id"] == b["document_id"]:
                continue
            for wa, na in lines(a):
                for wb, nb in lines(b):
                    ta, tb = ({w for w in x if not w.isdigit()} for x in (wa, wb))
                    if {u for _, u in na} & {u for _, u in nb} and not na & nb and len(ta & tb) >= .5 * min(len(ta), len(tb)):
                        return True
    return False


async def run_eval(ws: Any, set_id: Any, actor: str, thresholds: dict[str, float]) -> dict[str, Any]:
    """Measured retrieval quality: did the right document come back, first, and did unanswerable questions return nothing?"""
    async with tx(ws) as t:
        cases = await t.all("select * from eval_cases where set_id=%(s)s order by created_at", s=set_id)
        if not cases:
            raise Problem(422, "Add questions to this test set first")
        run = await t.insert("eval_runs", set_id=set_id, thresholds=thresholds, actor=actor)
        assert run
    tally: dict[str, list[float]] = {"recall": [], "precision": [], "first": [], "refusal": [], "conflict": []}
    for c in cases:
        r = await search(ws, f"{c['context'] or ''} {c['question']}".strip())
        docs = [str(x["document_id"]) for x in r["results"]]
        if c["kind"] in ("unanswerable", "outdated"):
            ok = not docs or (c["kind"] == "outdated" and not set(docs) & set(c["expected_document_ids"]))
            tally["refusal"].append(ok)
        elif c["kind"] == "conflict":
            ok = r["conflict"]
            tally["conflict"].append(ok)
        else:
            want = set(c["expected_document_ids"])
            ok = bool(want & set(docs)) and (not c["expected_text"] or any(c["expected_text"].lower() in x["text"].lower() for x in r["results"]))
            tally["recall"].append(ok)
            if docs:
                tally["precision"].append(sum(d in want for d in docs) / len(docs))
            tally["first"].append(bool(docs) and docs[0] in want)
        async with tx(ws) as t:
            await t.insert("eval_results", run_id=run["id"], case_id=c["id"], passed=ok, detail={"documents": docs, "titles": [x["title"] for x in r["results"]], "scores": [round(x["score"], 3) for x in r["results"]], "semantic": r["semantic"]})
    m = {k: round(sum(v) / len(v), 3) for k, v in tally.items() if v} | {"cases": len(cases)}
    async with tx(ws) as t:
        out = await t.update("eval_runs", run["id"], metrics=m, passed=all(m.get(k, 1) >= v for k, v in thresholds.items()))
    assert out
    return out


async def refresh_urls(ws: Any) -> None:
    async with tx(ws) as t:
        docs = await t.all("select * from documents where source_kind='url' and status in ('verified','needs_review')")
    for d in docs:
        try:
            body = await fetch_url(d["source_ref"])
        except (Problem, httpx.HTTPError):
            continue
        async with tx(ws) as t:
            new = security.sha(body) != await t.val("select content_hash from document_versions where document_id=%(d)s order by version desc limit 1", d=d["id"])
            if new:
                f = await storage.save(t, page_name(body), body, "text/html", "knowledge")
                await add_version(t, d, body, file_id=f["id"])


@jobs.job("knowledge.refresh", every=86400)
async def _refresh(ws: Any, _p: dict[str, Any]) -> None:
    await refresh_urls(ws)

