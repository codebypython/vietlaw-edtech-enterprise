"""Authentication and Admin user provisioning routers."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Response, status
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.http_headers import no_cache_headers
from app.core.rate_limit import rate_limit_by_ip
from app.db.redis_client import get_redis
from app.db.session import get_db_session
from app.models.user import User, UserRole
from app.modules.auth.dependencies import require_roles
from app.modules.auth.repository import UserRepository
from app.modules.auth.schemas import (
    AdminCreateUserRequest,
    LoginRequest,
    LogoutRequest,
    RefreshRequest,
    RegisterRequest,
    TokenPairResponse,
    UserResponse,
    to_user_response,
)
from app.modules.auth.service import AuthService

auth_router = APIRouter(
    prefix="/api/v1/auth",
    tags=["Authentication"],
    dependencies=[Depends(no_cache_headers)],
)

admin_users_router = APIRouter(
    prefix="/api/v1/admin/users",
    tags=["Admin Users"],
    dependencies=[Depends(no_cache_headers)],
)


def _build_auth_service(
    db: Annotated[AsyncSession, Depends(get_db_session)],
    redis: Annotated[Redis, Depends(get_redis)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> AuthService:
    return AuthService(repo=UserRepository(db), redis=redis, settings=settings)


@auth_router.post(
    "/register",
    response_model=TokenPairResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(rate_limit_by_ip("auth_register", lambda s: s.rate_limit_auth_rpm))],
)
async def register(
    payload: RegisterRequest,
    service: Annotated[AuthService, Depends(_build_auth_service)],
) -> TokenPairResponse:
    return await service.register_student(
        email=str(payload.email),
        password=payload.password,
        full_name=payload.full_name,
    )


@auth_router.post(
    "/login",
    response_model=TokenPairResponse,
    dependencies=[Depends(rate_limit_by_ip("auth_login", lambda s: s.rate_limit_auth_rpm))],
)
async def login(
    payload: LoginRequest,
    service: Annotated[AuthService, Depends(_build_auth_service)],
) -> TokenPairResponse:
    return await service.login(email=str(payload.email), password=payload.password)


@auth_router.post(
    "/refresh",
    response_model=TokenPairResponse,
    dependencies=[Depends(rate_limit_by_ip("auth_refresh", lambda s: s.rate_limit_auth_rpm))],
)
async def refresh_tokens(
    payload: RefreshRequest,
    service: Annotated[AuthService, Depends(_build_auth_service)],
) -> TokenPairResponse:
    return await service.refresh(refresh_token=payload.refresh_token)


@auth_router.post(
    "/logout",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(rate_limit_by_ip("auth_logout", lambda s: s.rate_limit_auth_rpm))],
)
async def logout(
    payload: LogoutRequest,
    service: Annotated[AuthService, Depends(_build_auth_service)],
) -> Response:
    await service.logout(refresh_token=payload.refresh_token)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@admin_users_router.post("", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
async def admin_create_user(
    payload: AdminCreateUserRequest,
    _: Annotated[User, Depends(require_roles(UserRole.ADMIN))],
    service: Annotated[AuthService, Depends(_build_auth_service)],
) -> UserResponse:
    user = await service.create_privileged_user(
        email=str(payload.email),
        password=payload.password,
        full_name=payload.full_name,
        role=payload.role,
    )
    return to_user_response(user)
