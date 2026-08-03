"""FastAPI application entrypoint, lifespan resource management, and Wave 1-4 routers."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from typing import Any

import httpx
from fastapi import FastAPI, Request, status
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import func, select, text

from app.core.config import get_settings
from app.core.http_headers import (
    apply_response_security_headers,
    security_and_cache_headers_middleware,
)
from app.core.telemetry import TelemetryRuntime, configure_logging
from app.db.redis_client import build_redis_client
from app.db.session import build_async_engine, build_session_factory
from app.models.legal_corpus import LegalDocument
from app.modules.auth.router import admin_users_router, auth_router
from app.modules.corpus.router import admin_corpus_router, corpus_router
from app.modules.curriculum.router import curriculum_router
from app.modules.guardrail.corpus_index import CorpusCitationIndex
from app.modules.llm_gateway.gateway import LLMGateway
from app.modules.llm_gateway.router import admin_llm_router
from app.modules.sessions.router import sessions_router
from app.modules.study.router import study_router
from app.modules.symbolic.router import verify_router
from app.modules.telemetry.router import admin_telemetry_router
from app.modules.users.router import users_router

logger = logging.getLogger("vietlaw.api")
_SENSITIVE_INPUT_KEYS = frozenset(
    {"password", "refresh_token", "access_token", "token", "api_key", "jwt_secret_key", "secret"}
)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    configure_logging(settings)
    telemetry = TelemetryRuntime(settings)
    engine = build_async_engine(settings.database_url)
    session_factory = build_session_factory(engine)
    redis_client = build_redis_client(settings.redis_url)
    http_client = httpx.AsyncClient(
        limits=httpx.Limits(max_connections=100, max_keepalive_connections=20),
        timeout=settings.llm_timeout_seconds,
    )
    llm_gateway = LLMGateway(settings=settings, http_client=http_client)
    citation_index = CorpusCitationIndex()

    app.state.settings = settings
    app.state.telemetry = telemetry
    app.state.db_engine = engine
    app.state.db_session_factory = session_factory
    app.state.redis = redis_client
    app.state.http_client = http_client
    app.state.llm_gateway = llm_gateway
    app.state.citation_index = citation_index
    try:
        yield
    finally:
        await http_client.aclose()
        await redis_client.aclose()
        await engine.dispose()
        telemetry.shutdown()


def _is_sensitive_key(key: Any) -> bool:
    k_lower = str(key).lower()
    if k_lower in _SENSITIVE_INPUT_KEYS:
        return True
    return k_lower.endswith(("_password", "_secret", "_secret_key", "_api_key", "_token"))


def _redact_value(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            k: ("[REDACTED]" if _is_sensitive_key(k) else _redact_value(v))
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [_redact_value(item) for item in value]
    return value


def _redact_validation_errors(errors: Sequence[Any]) -> list[Any]:
    sanitized: list[Any] = []
    for err in errors:
        if not isinstance(err, dict):
            sanitized.append(err)
            continue
        copy_err = dict(err)
        loc = copy_err.get("loc") or ()
        if "input" in copy_err:
            if any(_is_sensitive_key(p) for p in loc):
                copy_err["input"] = "[REDACTED]"
            else:
                copy_err["input"] = _redact_value(copy_err["input"])
        if isinstance(copy_err.get("ctx"), dict):
            copy_err["ctx"] = _redact_value(copy_err["ctx"])
        sanitized.append(copy_err)
    return sanitized


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
        expose_headers=[
            "X-RateLimit-Limit",
            "X-RateLimit-Remaining",
            "X-RateLimit-Reset",
            "Retry-After",
            "X-Request-ID",
        ],
    )
    app.middleware("http")(security_and_cache_headers_middleware)

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(
        request: Request,
        exc: RequestValidationError,
    ) -> JSONResponse:
        req_id = getattr(request.state, "request_id", None)
        headers = {"X-Request-ID": str(req_id)} if req_id else None
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            content={"detail": jsonable_encoder(_redact_validation_errors(exc.errors()))},
            headers=headers,
        )

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(
        request: Request,
        exc: Exception,
    ) -> JSONResponse:
        req_id = getattr(request.state, "request_id", None)
        trace_id = getattr(request.state, "trace_id", None)
        span_id = getattr(request.state, "span_id", None)
        logger.error(
            "Unhandled API error on %s %s [request_id=%s]: %s",
            request.method,
            request.url.path,
            req_id or "-",
            type(exc).__name__,
            extra={
                "request_id": str(req_id) if req_id else "-",
                "trace_id": trace_id,
                "span_id": span_id,
                "method": request.method,
                "path": request.url.path,
                "status_code": 500,
            },
            exc_info=exc,
        )
        response = JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={
                "detail": {
                    "error_code": "INTERNAL_SERVER_ERROR",
                    "message": "An unexpected internal server error occurred.",
                }
            },
        )
        apply_response_security_headers(
            request,
            response,
            str(req_id) if req_id else None,
        )
        response.headers["Cache-Control"] = "no-store"
        origin = request.headers.get("origin")
        if origin and origin in settings.cors_origins_list:
            response.headers["Access-Control-Allow-Origin"] = origin
            response.headers["Access-Control-Allow-Credentials"] = "true"
            response.headers["Access-Control-Expose-Headers"] = (
                "X-RateLimit-Limit, X-RateLimit-Remaining, X-RateLimit-Reset, "
                "Retry-After, X-Request-ID"
            )
            response.headers["Vary"] = "Origin"
        return response

    app.include_router(auth_router)
    app.include_router(users_router)
    app.include_router(admin_users_router)
    app.include_router(corpus_router)
    app.include_router(admin_corpus_router)
    app.include_router(curriculum_router)
    app.include_router(admin_llm_router)
    app.include_router(admin_telemetry_router)
    app.include_router(verify_router)
    app.include_router(sessions_router)
    app.include_router(study_router)

    @app.get("/api/v1/health/live", tags=["Health"])
    async def health_live() -> dict[str, str]:
        return {"status": "alive", "version": settings.app_version}

    @app.get("/api/v1/health/ready", tags=["Health"])
    async def health_ready(request: Request) -> JSONResponse:
        checks: dict[str, Any] = {
            "postgres": False,
            "pgvector": False,
            "redis": False,
            "seeded_documents": 0,
            "llm_provider": request.app.state.llm_gateway.provider_name,
        }
        try:
            async with request.app.state.db_session_factory() as session:
                await session.execute(text("SELECT 1"))
                checks["postgres"] = True
                ext = (
                    await session.execute(
                        text("SELECT extname FROM pg_extension WHERE extname = 'vector'")
                    )
                ).scalar_one_or_none()
                checks["pgvector"] = ext == "vector"
                doc_count = (
                    await session.execute(select(func.count(LegalDocument.id)))
                ).scalar_one()
                checks["seeded_documents"] = int(doc_count)
        except Exception as exc:
            checks["postgres_error"] = type(exc).__name__

        try:
            pong = await request.app.state.redis.ping()
            checks["redis"] = bool(pong)
        except Exception as exc:
            checks["redis_error"] = type(exc).__name__

        ready = bool(checks["postgres"] and checks["pgvector"] and checks["redis"])
        code = status.HTTP_200_OK if ready else status.HTTP_503_SERVICE_UNAVAILABLE
        return JSONResponse(
            status_code=code,
            content={"status": "ready" if ready else "degraded", "checks": checks},
        )

    return app


app = create_app()
