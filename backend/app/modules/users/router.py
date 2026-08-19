"""Authenticated user profile endpoints."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends

from app.core.http_headers import no_cache_headers
from app.models.user import User
from app.modules.auth.dependencies import get_current_user
from app.modules.auth.schemas import UserResponse, to_user_response

users_router = APIRouter(
    prefix="/api/v1/users",
    tags=["Users"],
    dependencies=[Depends(no_cache_headers)],
)


@users_router.get("/me", response_model=UserResponse)
async def get_my_profile(
    current_user: Annotated[User, Depends(get_current_user)],
) -> UserResponse:
    return to_user_response(current_user)
