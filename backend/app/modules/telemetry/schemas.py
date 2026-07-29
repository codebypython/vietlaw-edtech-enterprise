"""Pydantic response schemas for Admin Telemetry status."""

from __future__ import annotations

from pydantic import BaseModel


class TelemetryStatusResponse(BaseModel):
    """Operational metrics and OpenTelemetry configuration snapshot (ADMIN only)."""

    otel_enabled: bool
    otlp_configured: bool
    service_name: str
    app_version: str
    log_format: str
    uptime_seconds: float
    requests_total: int
    status_2xx: int
    status_4xx: int
    status_429: int
    status_5xx: int
    symbolic_solves_total: int
    guardrail_audits_total: int
    guardrail_repairs_total: int
    recent_latency_p95_ms: float
    recent_guardrail_p95_ms: float
