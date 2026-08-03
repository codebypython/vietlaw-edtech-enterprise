"""Reusable HTTP security response headers, X-Request-ID correlation, and telemetry middleware."""

from __future__ import annotations

import logging
import time
from contextlib import nullcontext
from typing import TYPE_CHECKING

from fastapi import Request, Response
from opentelemetry.trace import SpanKind, Status, StatusCode
from starlette.middleware.base import RequestResponseEndpoint

from app.core.telemetry import (
    REQUEST_ID_CTX,
    TELEMETRY_CTX,
    sanitize_request_id,
)

if TYPE_CHECKING:
    from app.core.telemetry import TelemetryRuntime

_http_logger = logging.getLogger("vietlaw.http")

_SENSITIVE_PREFIXES = (
    "/api/v1/auth",
    "/api/v1/users/me",
    "/api/v1/admin",
    "/api/v1/sessions",
    "/api/v1/study",
)

_SECURITY_HEADERS: tuple[tuple[str, str], ...] = (
    ("X-Content-Type-Options", "nosniff"),
    ("X-Frame-Options", "DENY"),
    ("Referrer-Policy", "strict-origin-when-cross-origin"),
    ("Permissions-Policy", "geolocation=(), microphone=(), camera=()"),
)


def no_cache_headers(response: Response) -> None:
    """Enforce HTTP/1.1 no-store caching on sensitive auth and profile endpoints."""
    response.headers["Cache-Control"] = "no-store"


def apply_response_security_headers(
    request: Request,
    response: Response,
    request_id: str | None = None,
) -> None:
    """Attach X-Request-ID, OWASP security headers, Cache-Control, and rate-limit headers."""
    if request_id:
        response.headers["X-Request-ID"] = request_id
    for header_name, header_val in _SECURITY_HEADERS:
        response.headers.setdefault(header_name, header_val)

    if request.url.path.startswith(_SENSITIVE_PREFIXES):
        response.headers["Cache-Control"] = "no-store"

    rl_headers = getattr(request.state, "rate_limit_headers", None)
    if isinstance(rl_headers, dict):
        for header_name, header_val in rl_headers.items():
            response.headers.setdefault(header_name, str(header_val))


async def security_and_cache_headers_middleware(
    request: Request,
    call_next: RequestResponseEndpoint,
) -> Response:
    """Apply OWASP security headers, X-Request-ID correlation, OTel span & operational metrics."""
    request_id = sanitize_request_id(request.headers.get("x-request-id"))
    request.state.request_id = request_id
    telemetry: TelemetryRuntime | None = getattr(request.app.state, "telemetry", None)

    req_token = REQUEST_ID_CTX.set(request_id)
    tel_token = TELEMETRY_CTX.set(telemetry)
    t0 = time.perf_counter()

    span_cm = (
        telemetry.tracer.start_as_current_span(
            f"{request.method} {request.url.path}",
            kind=SpanKind.SERVER,
        )
        if telemetry is not None
        else nullcontext()
    )

    try:
        with span_cm as span:
            if span is not None:
                span.set_attribute("http.method", request.method)
                span.set_attribute("url.path", request.url.path)
                span.set_attribute("request_id", request_id)
                span_ctx = span.get_span_context()
                if span_ctx.is_valid:
                    request.state.trace_id = f"{span_ctx.trace_id:032x}"
                    request.state.span_id = f"{span_ctx.span_id:016x}"
            try:
                response = await call_next(request)
            except Exception as exc:
                duration_ms = round((time.perf_counter() - t0) * 1000.0, 3)
                if span is not None:
                    span.set_attribute("http.status_code", 500)
                    span.record_exception(exc)
                    span.set_status(Status(StatusCode.ERROR, type(exc).__name__))
                if telemetry is not None:
                    telemetry.record_http_request(status_code=500, duration_ms=duration_ms)
                _http_logger.error(
                    "http_request_error",
                    extra={
                        "request_id": request_id,
                        "method": request.method,
                        "path": request.url.path,
                        "status_code": 500,
                        "duration_ms": duration_ms,
                    },
                )
                raise

            duration_ms = round((time.perf_counter() - t0) * 1000.0, 3)
            route_obj = request.scope.get("route")
            route_path = getattr(route_obj, "path", None) or request.url.path
            if span is not None:
                span.update_name(f"{request.method} {route_path}")
                span.set_attribute("http.route", route_path)
                span.set_attribute("http.status_code", response.status_code)
                if response.status_code >= 500:
                    span.set_status(Status(StatusCode.ERROR))

            apply_response_security_headers(request, response, request_id)

            if telemetry is not None:
                telemetry.record_http_request(
                    status_code=response.status_code,
                    duration_ms=duration_ms,
                )

            _http_logger.info(
                "http_request",
                extra={
                    "request_id": request_id,
                    "method": request.method,
                    "path": request.url.path,
                    "status_code": response.status_code,
                    "duration_ms": duration_ms,
                },
            )
            return response
    finally:
        TELEMETRY_CTX.reset(tel_token)
        REQUEST_ID_CTX.reset(req_token)


# Preserve backward-compatible alias for any callers importing the Wave 1 middleware name.
no_store_auth_middleware = security_and_cache_headers_middleware
