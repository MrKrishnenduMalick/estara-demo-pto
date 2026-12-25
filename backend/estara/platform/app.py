"""Shared FastAPI setup: errors in plain words, security headers, request ids, log masking."""
from __future__ import annotations

import logging
import re
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import psycopg
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from . import db
from .config import settings
from .errors import Problem
from .security import mask

log = logging.getLogger("estara")


class _Mask(logging.Filter):
    def filter(self, r: logging.LogRecord) -> bool:
        r.msg, r.args = mask(re.sub(r"(token=|/hooks/|/stream/)[\w-]+", r"\1***", r.getMessage())), ()
        return True


def setup_logging() -> None:
    h = logging.StreamHandler()
    h.setFormatter(logging.Formatter('{"at":"%(asctime)s","level":"%(levelname)s","logger":"%(name)s","message":"%(message)s"}'))
    h.addFilter(_Mask())
    logging.basicConfig(level=logging.INFO, handlers=[h], force=True)
    # Pipecat logs through loguru, and at its usual level that includes every word spoken. Keep warnings only, masked.
    from loguru import logger
    logger.remove()
    logger.add(lambda m: logging.getLogger("pipecat").warning(str(m).strip()), level="WARNING", format="{name}: {message}")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("uvicorn.access").disabled = True


def problem(status: int, message: str, **extra: Any) -> JSONResponse:
    return JSONResponse({"error": message, **extra}, status)


def make_app(title: str) -> FastAPI:
    setup_logging()

    @asynccontextmanager
    async def life(_a: FastAPI) -> AsyncIterator[None]:
        await db.pool()
        yield
        from ..llm import gateway
        await gateway.close()
        await db.close()

    prod = settings().environment == "production"
    app = FastAPI(title=title, lifespan=life, docs_url=None if prod else "/docs", redoc_url=None, openapi_url=None if prod else "/openapi.json")

    @app.middleware("http")
    async def around(request: Request, call_next: Any) -> Any:
        rid, t0 = uuid.uuid4().hex[:12], time.monotonic()
        if int(request.headers.get("content-length") or 0) > (settings().upload_max_mb + 1) * 1024 * 1024:
            return problem(413, "That is too large")
        if "chunked" in request.headers.get("transfer-encoding", "") and "hooks/" not in request.url.path:
            return problem(411, "Send the size of the request")  # otherwise the limit above could be avoided
        r = await call_next(request)
        r.headers.update({"X-Request-Id": rid, "X-Content-Type-Options": "nosniff", "Referrer-Policy": "strict-origin-when-cross-origin", "X-Frame-Options": "DENY", "Cache-Control": r.headers.get("Cache-Control", "no-store")})
        if prod:
            r.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        if request.url.path != "/health":
            log.info("%s %s %s %dms %s", request.method, request.url.path, r.status_code, (time.monotonic() - t0) * 1000, rid)
        return r

    @app.exception_handler(Problem)
    async def _p(_r: Request, e: Problem) -> JSONResponse:
        return problem(e.status, e.message, **e.extra)

    @app.exception_handler(RequestValidationError)
    async def _v(_r: Request, e: RequestValidationError) -> JSONResponse:
        f = [".".join(str(x) for x in i["loc"][1:]) for i in e.errors()]
        return problem(422, "Please check: " + ", ".join(sorted(set(f))) if f else "Please check the form", fields=f)

    @app.exception_handler(psycopg.Error)
    async def _d(_r: Request, e: psycopg.Error) -> JSONResponse:
        x = psycopg.errors
        if isinstance(e, x.UniqueViolation):
            return problem(409, "That already exists")
        if isinstance(e, x.ForeignKeyViolation):
            return problem(409, "A linked record does not exist, or is still in use")
        if isinstance(e, x.CheckViolation | x.NotNullViolation | x.DataError | x.UndefinedFunction | x.DatatypeMismatch | x.InvalidTextRepresentation):
            return problem(422, "One of the values is not allowed here")
        log.exception("database error")
        return problem(503 if isinstance(e, psycopg.OperationalError) else 500, "Something went wrong on our side. Please try again.")

    @app.exception_handler(Exception)
    async def _e(_r: Request, e: Exception) -> JSONResponse:
        log.error("unhandled %s", type(e).__name__, exc_info=e)
        return problem(500, "Something went wrong on our side. Please try again.")

    @app.get("/health")
    async def health() -> dict[str, Any]:
        async with db.tx() as t:
            await t.val("select 1")
        return {"ok": True}

    return app


def add_cors(app: FastAPI) -> None:
    app.add_middleware(CORSMiddleware, allow_origins=settings().origins, allow_methods=["*"], allow_headers=["authorization", "content-type", "x-workspace-id"], expose_headers=["content-disposition"])
