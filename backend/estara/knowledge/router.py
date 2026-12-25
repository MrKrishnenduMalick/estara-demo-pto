from __future__ import annotations

import uuid
from datetime import date
from typing import Any, Literal

import httpx
from fastapi import APIRouter, Form, UploadFile
from pydantic import BaseModel, Field

from ..platform import storage
from ..platform.crud import register
from ..platform.errors import Problem
from ..platform.web import WS
from . import service

router = APIRouter(prefix="/v1/knowledge", tags=["knowledge"])
register("documents", "documents", "knowledge.read", "knowledge.write", "title category review_by visibility agent_ids project_id status", required="title", search="title category", filters="status category visibility project_id", order="updated_at desc", delete="knowledge.verify",
         select="(select jsonb_agg(jsonb_build_object('id',v.id,'version',v.version,'status',v.status,'error',v.error,'chunks',v.chunk_count,'embedded',v.embedded_count,'pages',v.pages,'file_id',v.file_id,'created_at',v.created_at) order by v.version desc) from document_versions v where v.document_id=documents.id) versions, (select name from re_projects p where p.id=documents.project_id) project")
register("eval-sets", "eval_sets", "knowledge.read", "knowledge.write", "name", required="name", order="name", delete="knowledge.write")
register("eval-cases", "eval_cases", "knowledge.read", "knowledge.write", "set_id question language kind expected_document_ids expected_text context", required="set_id question kind", filters="set_id kind", delete="knowledge.write")
register("eval-runs", "eval_runs", "knowledge.read", None, "", filters="set_id")
register("eval-results", "eval_results", "knowledge.read", None, "", filters="run_id", select="(select question from eval_cases c where c.id=eval_results.case_id) question, (select kind from eval_cases c where c.id=eval_results.case_id) kind")


async def _status(t: Any, c: Any, b: dict[str, Any], old: dict[str, Any] | None) -> None:
    if "status" in b:
        if b["status"] not in ("outdated", "archived", "verified"):
            raise Problem(422, "Approve or reject the version instead")
        c.need("knowledge.verify")
        if b["status"] == "verified" and not (old and old["approved_version_id"]):
            raise Problem(409, "Approve a version first")
    if b.get("visibility") == "agent" and old and old["visibility"] == "staff":
        c.need("knowledge.verify")


from ..platform.crud import REG

REG["documents"].before_write = _status


@router.post("/documents")
async def upload(file: UploadFile, c: WS, title: str = Form(""), category: str = Form(""), document_id: str = Form(""), project_id: str = Form("")) -> dict[str, Any]:
    c.need("knowledge.write")
    data = await file.read()
    name = file.filename or "document"
    storage.check_upload(name, data, {"pdf", "docx", "txt", "md", "csv", "json"})
    async with c.tx() as t:
        doc = await t.get("documents", uuid.UUID(document_id), lock=True) if document_id else await t.insert("documents", title=(title or name.rsplit(".", 1)[0])[:200], category=category or None, source_kind="file", source_ref=name, project_id=project_id or None)
        if not doc:
            raise Problem(404, "Document not found")
        f = await storage.save(t, name, data, file.content_type or "", "knowledge", c.user["id"])
        v = await service.add_version(t, doc, data, file_id=f["id"], by=c.user["id"])
        if not v:
            raise Problem(409, "This file is the same as the latest version")
        await c.audit(t, "knowledge.upload", "documents", doc["id"], version=v["version"])
    return {"document": doc, "version": v}


class UrlIn(BaseModel):
    url: str
    title: str = ""
    category: str | None = None


@router.post("/urls")
async def add_url(b: UrlIn, c: WS) -> dict[str, Any]:
    c.need("knowledge.write")
    try:
        body = await service.fetch_url(b.url)
    except httpx.HTTPError:
        raise Problem(422, "That page could not be opened") from None
    from .text import from_html
    title = b.title or from_html(body.decode("utf-8", "replace"))[0] or b.url
    async with c.tx() as t:
        doc = await t.insert("documents", title=title[:200], category=b.category, source_kind="url", source_ref=b.url)
        assert doc
        f = await storage.save(t, service.page_name(body), body, "text/html", "knowledge", c.user["id"])
        v = await service.add_version(t, doc, body, file_id=f["id"], by=c.user["id"])
        await c.audit(t, "knowledge.url", "documents", doc["id"])
    return {"document": doc, "version": v}


class NoteIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    text: str = Field(min_length=10, max_length=200_000)
    category: str | None = None
    document_id: uuid.UUID | None = None


@router.post("/texts")
async def add_text(b: NoteIn, c: WS) -> dict[str, Any]:
    """Facts typed in directly. Reviewed like any other document."""
    c.need("knowledge.write")
    body = b.text.encode()
    async with c.tx() as t:
        doc = await t.get("documents", b.document_id, lock=True) if b.document_id else await t.insert("documents", title=b.title, category=b.category, source_kind="text")
        if not doc:
            raise Problem(404, "Document not found")
        f = await storage.save(t, "note.md", body, "text/markdown", "knowledge", c.user["id"])
        v = await service.add_version(t, doc, body, file_id=f["id"], by=c.user["id"])
        await c.audit(t, "knowledge.text", "documents", doc["id"])
    return {"document": doc, "version": v}


@router.get("/versions/{id}/chunks")
async def chunks(id: uuid.UUID, c: WS) -> list[dict[str, Any]]:
    c.need("knowledge.read")
    async with c.tx() as t:
        return await t.all("select ordinal, section, page, is_table, text, embedding is not null embedded from chunks where version_id=%(v)s order by ordinal limit 1000", v=id)


class Decision(BaseModel):
    version_id: uuid.UUID
    decision: Literal["verified", "rejected"]
    note: str | None = None
    review_by: date | None = None


@router.post("/documents/{id}/decision")
async def decide(id: uuid.UUID, b: Decision, c: WS) -> dict[str, Any]:
    c.need("knowledge.verify")
    if b.review_by and b.review_by <= date.today():
        raise Problem(422, "The review date must be in the future")
    async with c.tx() as t:
        r = await service.decide(t, id, b.version_id, b.decision, c.actor, b.note, b.review_by)
        await c.audit(t, f"knowledge.{b.decision}", "documents", id)
        return r


class Ask(BaseModel):
    query: str = Field(min_length=2, max_length=500)


@router.post("/search")
async def search(b: Ask, c: WS) -> dict[str, Any]:
    c.need("knowledge.read")
    return await service.search(c.ws, b.query, staff=True)


class EvalIn(BaseModel):
    recall: float = Field(.9, ge=0, le=1)
    refusal: float = Field(.9, ge=0, le=1)


@router.post("/eval-sets/{id}/run")
async def run_eval(id: uuid.UUID, b: EvalIn, c: WS) -> dict[str, Any]:
    c.need("knowledge.write")
    return await service.run_eval(c.ws, id, c.actor, {"recall": b.recall, "refusal": b.refusal})
