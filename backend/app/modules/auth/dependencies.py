"""FastAPI authentication and RBAC authorization dependencies."""

from __future__ import annotations

from collections.abc import Callable
from typing import Annotated

import jwt
from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.exceptions import forbidden_error, unauthorized_error
from app.core.security import decode_access_token
from app.db.session import get_db_session
from app.models.user import User, UserRole
from app.modules.auth.repository import UserRepository

_bearer_scheme = HTTPBearer(auto_error=False)


async def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer_scheme)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> User:
    """Validate Bearer JWT and return the active User entity."""
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise unauthorized_error("Missing Bearer authentication token.")

    try:
        claims = decode_access_token(credentials.credentials, settings)
    except (jwt.PyJWTError, ValueError, TypeError) as exc:
        raise unauthorized_error("Invalid or expired access token.") from exc

    repo = UserRepository(db)
    user = await repo.find_by_id(claims.user_id)
    if user is None or not user.is_active:
        raise unauthorized_error("Authenticated user is missing or inactive.")
    return user


def require_roles(*allowed_roles: UserRole) -> Callable[..., object]:
    """Build a FastAPI dependency enforcing RBAC role membership."""

    async def _role_guard(
        current_user: Annotated[User, Depends(get_current_user)],
    ) -> User:
        if current_user.role not in allowed_roles:
            raise forbidden_error("You do not have permission to perform this action.")
        return current_user

    return _role_guard
