"""Admin and Lecturer LLM Gateway status router."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Request

from app.core.http_headers import no_cache_headers
from app.models.user import User, UserRole
from app.modules.auth.dependencies import require_roles
from app.modules.llm_gateway.gateway import LLMGateway
from app.modules.llm_gateway.schemas import LLMStatusResponse

admin_llm_router = APIRouter(
    prefix="/api/v1/admin/llm",
    tags=["Admin LLM"],
    dependencies=[Depends(no_cache_headers)],
)


def get_llm_gateway(request: Request) -> LLMGateway:
    """Retrieve the lifespan-managed LLMGateway from app.state."""
    gateway: LLMGateway = request.app.state.llm_gateway
    return gateway


@admin_llm_router.get("/status", response_model=LLMStatusResponse)
async def get_llm_status(
    _: Annotated[User, Depends(require_roles(UserRole.LECTURER, UserRole.ADMIN))],
    gateway: Annotated[LLMGateway, Depends(get_llm_gateway)],
) -> LLMStatusResponse:
    return await gateway.check_status()
