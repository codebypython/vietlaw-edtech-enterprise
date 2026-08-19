"""ADMIN-only operational telemetry & OpenTelemetry status endpoint."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Request

from app.core.http_headers import no_cache_headers
from app.core.telemetry import TelemetryRuntime
from app.models.user import User, UserRole
from app.modules.auth.dependencies import require_roles
from app.modules.telemetry.schemas import TelemetryStatusResponse

admin_telemetry_router = APIRouter(
    prefix="/api/v1/admin/telemetry",
    tags=["Admin Telemetry"],
    dependencies=[Depends(no_cache_headers)],
)


@admin_telemetry_router.get("/status", response_model=TelemetryStatusResponse)
async def get_telemetry_status(
    _: Annotated[User, Depends(require_roles(UserRole.ADMIN))],
    request: Request,
) -> TelemetryStatusResponse:
    runtime: TelemetryRuntime = request.app.state.telemetry
    return TelemetryStatusResponse.model_validate(runtime.snapshot_dict())
