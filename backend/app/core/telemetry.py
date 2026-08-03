"""Production Observability: X-Request-ID correlation, structured JSON logs, OTel & metrics."""

from __future__ import annotations

import json
import logging
import math
import re
import threading
import time
from collections import deque
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlparse, urlunparse
from uuid import uuid4

from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SimpleSpanProcessor, SpanExporter
from opentelemetry.trace import Span, Tracer

from app.core.config import Settings

REQUEST_ID_CTX: ContextVar[str | None] = ContextVar("vietlaw_request_id", default=None)
TELEMETRY_CTX: ContextVar[TelemetryRuntime | None] = ContextVar(
    "vietlaw_telemetry_runtime", default=None
)

_SAFE_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_AUTH_HEADER_SECRET_RE = re.compile(
    r"((?:Bearer|Basic)\s+)[A-Za-z0-9._~+/=-]+",
    flags=re.IGNORECASE,
)
_URI_CRED_RE = re.compile(
    r"([a-z][a-z0-9+.-]*://[^:/\s@]*:)([^@\s]+)(@)",
    flags=re.IGNORECASE,
)
_KV_KEY_PATTERN = (
    r"[\"']?(?:[a-z0-9_]*?(?:api[_-]?key|password|secret(?:_key)?|refresh[_-]?token|access[_-]?token))[\"']?"
    r"\s*[=:]\s*"
)
_KV_QUOTED_SECRET_RE = re.compile(
    rf"({_KV_KEY_PATTERN})([\"'])(?:\\.|(?!\2).)*\2",
    flags=re.IGNORECASE,
)
_KV_UNQUOTED_SECRET_RE = re.compile(
    rf"({_KV_KEY_PATTERN})([^\s,;\"'}}\]\\]+)",
    flags=re.IGNORECASE,
)


def sanitize_request_id(raw: str | None) -> str:
    """Accept safe ASCII correlation IDs <= 64 chars; generate UUIDv4 otherwise."""
    if raw is not None:
        candidate = raw.strip()
        if _SAFE_REQUEST_ID_RE.fullmatch(candidate):
            return candidate
    return str(uuid4())


def get_current_request_id() -> str | None:
    return REQUEST_ID_CTX.get()


def get_active_telemetry() -> TelemetryRuntime | None:
    return TELEMETRY_CTX.get()


def redact_log_secrets(text: str) -> str:
    """Scrub accidental Bearer/Basic tokens, URI credentials, or key-value secrets from logs."""
    cleaned = _AUTH_HEADER_SECRET_RE.sub(r"\1[REDACTED]", text)
    cleaned = _URI_CRED_RE.sub(r"\1[REDACTED]\3", cleaned)
    cleaned = _KV_QUOTED_SECRET_RE.sub(r"\1\2[REDACTED]\2", cleaned)
    cleaned = _KV_UNQUOTED_SECRET_RE.sub(r"\1[REDACTED]", cleaned)
    return cleaned


class _SecretRedactingTextFormatter(logging.Formatter):
    """Text formatter that scrubs accidental secrets from messages and tracebacks."""

    def format(self, record: logging.LogRecord) -> str:
        return redact_log_secrets(super().format(record))


class _RequestContextFilter(logging.Filter):
    """Ensure every LogRecord carries a non-missing request_id attribute."""

    def filter(self, record: logging.LogRecord) -> bool:
        if not hasattr(record, "request_id") or getattr(record, "request_id", None) is None:
            record.request_id = REQUEST_ID_CTX.get() or "-"
        return True


class StructuredJsonFormatter(logging.Formatter):
    """Single-line JSON log formatter enriched with request_id and OpenTelemetry trace IDs."""

    def format(self, record: logging.LogRecord) -> str:
        span = trace.get_current_span()
        span_ctx = span.get_span_context() if span is not None else None
        has_valid_trace = bool(span_ctx is not None and span_ctx.is_valid)
        trace_id = (
            f"{span_ctx.trace_id:032x}"
            if has_valid_trace and span_ctx
            else getattr(record, "trace_id", None)
        )
        span_id = (
            f"{span_ctx.span_id:016x}"
            if has_valid_trace and span_ctx
            else getattr(record, "span_id", None)
        )

        raw_req_id = getattr(record, "request_id", None)
        req_id = (
            raw_req_id
            if isinstance(raw_req_id, str) and raw_req_id != "-"
            else REQUEST_ID_CTX.get()
        )

        payload: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, tz=UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": redact_log_secrets(record.getMessage()),
            "request_id": req_id,
            "trace_id": trace_id,
            "span_id": span_id,
        }
        for opt_key in ("method", "path", "status_code", "duration_ms"):
            opt_val = getattr(record, opt_key, None)
            if opt_val is not None:
                payload[opt_key] = opt_val
        if record.exc_info:
            payload["exception"] = redact_log_secrets(self.formatException(record.exc_info))
        return json.dumps(payload, ensure_ascii=False)


def configure_logging(settings: Settings) -> None:
    """Configure structured JSON or text logging idempotently on the vietlaw logger."""
    vietlaw_logger = logging.getLogger("vietlaw")
    vietlaw_logger.setLevel(getattr(logging, settings.log_level, logging.INFO))

    for handler in list(vietlaw_logger.handlers):
        if getattr(handler, "_vietlaw_managed", False):
            vietlaw_logger.removeHandler(handler)
            handler.close()

    stream_handler = logging.StreamHandler()
    stream_handler._vietlaw_managed = True  # type: ignore[attr-defined]
    stream_handler.addFilter(_RequestContextFilter())

    if settings.resolved_log_format == "json":
        stream_handler.setFormatter(StructuredJsonFormatter())
    else:
        stream_handler.setFormatter(
            _SecretRedactingTextFormatter(
                "%(asctime)s %(levelname)s %(name)s [req=%(request_id)s] %(message)s"
            )
        )

    vietlaw_logger.addHandler(stream_handler)


def _percentile_95(samples: Sequence[float]) -> float:
    if not samples:
        return 0.0
    ordered = sorted(samples)
    idx = min(len(ordered) - 1, max(0, math.ceil(0.95 * len(ordered)) - 1))
    return round(ordered[idx], 3)


def normalize_otlp_traces_endpoint(raw_endpoint: str) -> str | None:
    """Normalize base OTLP HTTP endpoints (http://host:4318) to /v1/traces."""
    cleaned = raw_endpoint.strip()
    if not cleaned:
        return None
    parsed = urlparse(cleaned)
    if not parsed.path or parsed.path == "/":
        return urlunparse(parsed._replace(path="/v1/traces"))
    return cleaned


class TelemetryRuntime:
    """Lifespan-scoped OpenTelemetry TracerProvider and thread-safe operational counters."""

    def __init__(self, settings: Settings) -> None:
        self.service_name = settings.otel_service_name.strip() or "vietlaw-edtech-api"
        self.app_version = settings.app_version
        self.otel_enabled = bool(settings.otel_enabled)
        self.otlp_endpoint = normalize_otlp_traces_endpoint(
            settings.otel_exporter_otlp_endpoint
        )
        self.log_format = settings.resolved_log_format

        self._started_monotonic = time.monotonic()
        self._lock = threading.Lock()
        self._requests_total = 0
        self._status_2xx = 0
        self._status_4xx = 0
        self._status_429 = 0
        self._status_5xx = 0
        self._symbolic_solves_total = 0
        self._guardrail_audits_total = 0
        self._guardrail_repairs_total = 0
        self._recent_latencies_ms: deque[float] = deque(maxlen=512)
        self._recent_guardrail_latencies_ms: deque[float] = deque(maxlen=512)

        resource = Resource.create(
            {
                "service.name": self.service_name,
                "service.version": self.app_version,
                "deployment.environment": settings.app_env,
            }
        )
        self._tracer_provider = TracerProvider(resource=resource)
        if self.otel_enabled and self.otlp_endpoint:
            exporter = OTLPSpanExporter(endpoint=self.otlp_endpoint)
            self._tracer_provider.add_span_processor(BatchSpanProcessor(exporter))
        self._tracer: Tracer = self._tracer_provider.get_tracer(
            "vietlaw.api", self.app_version
        )

    @property
    def tracer(self) -> Tracer:
        return self._tracer

    def attach_span_exporter(self, exporter: SpanExporter) -> None:
        """Attach an extra SpanExporter (e.g., InMemorySpanExporter in tests)."""
        self._tracer_provider.add_span_processor(SimpleSpanProcessor(exporter))

    def shutdown(self) -> None:
        self._tracer_provider.shutdown()

    def record_http_request(self, *, status_code: int, duration_ms: float) -> None:
        with self._lock:
            self._requests_total += 1
            if 200 <= status_code < 300:
                self._status_2xx += 1
            elif status_code == 429:
                self._status_429 += 1
                self._status_4xx += 1
            elif 400 <= status_code < 500:
                self._status_4xx += 1
            elif status_code >= 500:
                self._status_5xx += 1
            self._recent_latencies_ms.append(max(0.0, float(duration_ms)))

    def record_symbolic_solve(self) -> None:
        with self._lock:
            self._symbolic_solves_total += 1

    def record_guardrail_audit(self, latency_ms: float) -> None:
        with self._lock:
            self._guardrail_audits_total += 1
            self._recent_guardrail_latencies_ms.append(max(0.0, float(latency_ms)))

    def record_guardrail_repair(self) -> None:
        with self._lock:
            self._guardrail_repairs_total += 1

    def snapshot_dict(self) -> dict[str, Any]:
        with self._lock:
            req_samples = list(self._recent_latencies_ms)
            gr_samples = list(self._recent_guardrail_latencies_ms)
            return {
                "otel_enabled": self.otel_enabled,
                "otlp_configured": bool(self.otel_enabled and self.otlp_endpoint),
                "service_name": self.service_name,
                "app_version": self.app_version,
                "log_format": self.log_format,
                "uptime_seconds": round(time.monotonic() - self._started_monotonic, 2),
                "requests_total": self._requests_total,
                "status_2xx": self._status_2xx,
                "status_4xx": self._status_4xx,
                "status_429": self._status_429,
                "status_5xx": self._status_5xx,
                "symbolic_solves_total": self._symbolic_solves_total,
                "guardrail_audits_total": self._guardrail_audits_total,
                "guardrail_repairs_total": self._guardrail_repairs_total,
                "recent_latency_p95_ms": _percentile_95(req_samples),
                "recent_guardrail_p95_ms": _percentile_95(gr_samples),
            }


@contextmanager
def start_span(
    name: str,
    attributes: dict[str, Any] | None = None,
) -> Iterator[Span]:
    """Open a child OpenTelemetry span on active TelemetryRuntime (safe no-op if absent)."""
    runtime = TELEMETRY_CTX.get()
    tracer = runtime.tracer if runtime is not None else trace.get_tracer("vietlaw.api")
    with tracer.start_as_current_span(name) as span:
        if attributes:
            for k, v in attributes.items():
                if v is not None:
                    span.set_attribute(k, v)
        yield span


def record_symbolic_solve() -> None:
    runtime = TELEMETRY_CTX.get()
    if runtime is not None:
        runtime.record_symbolic_solve()


def record_guardrail_audit(latency_ms: float) -> None:
    runtime = TELEMETRY_CTX.get()
    if runtime is not None:
        runtime.record_guardrail_audit(latency_ms)


def record_guardrail_repair() -> None:
    runtime = TELEMETRY_CTX.get()
    if runtime is not None:
        runtime.record_guardrail_repair()
