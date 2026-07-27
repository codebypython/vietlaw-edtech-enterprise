"""Pydantic schemas and pure DTO mappers for authentication and user profiles."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, StringConstraints

from app.core.validators import NoNullByte
from app.models.user import User, UserRole

NonBlankName = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=2, max_length=150, pattern=r"\S"),
    NoNullByte,
]
NonBlankPassword = Annotated[
    str,
    StringConstraints(min_length=8, max_length=128, pattern=r"\S"),
    NoNullByte,
]
NonBlankToken = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=20, max_length=2048, pattern=r"\S"),
    NoNullByte,
]


class RegisterRequest(BaseModel):
    """Public self-registration DTO (always creates a STUDENT account)."""

    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    password: NonBlankPassword
    full_name: NonBlankName


class AdminCreateUserRequest(BaseModel):
    """Admin-only user provisioning DTO supporting LECTURER and ADMIN roles."""

    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    password: NonBlankPassword
    full_name: NonBlankName
    role: UserRole


class LoginRequest(BaseModel):
    """Login credentials DTO."""

    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    password: NonBlankPassword


class RefreshRequest(BaseModel):
    """Refresh token rotation DTO."""

    model_config = ConfigDict(extra="forbid")

    refresh_token: NonBlankToken


class LogoutRequest(BaseModel):
    """Logout refresh token revocation DTO."""

    model_config = ConfigDict(extra="forbid")

    refresh_token: NonBlankToken


class UserResponse(BaseModel):
    """Public representation of an authenticated user."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    email: str
    full_name: str
    role: UserRole
    is_active: bool
    created_at: datetime


class TokenPairResponse(BaseModel):
    """Stateless access + refresh token pair DTO."""

    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserResponse


def to_user_response(user: User) -> UserResponse:
    """Pure mapper from ORM User to UserResponse."""
    return UserResponse.model_validate(user)


def to_token_pair_response(
    *,
    user: User,
    access_token: str,
    refresh_token: str,
    expires_in: int,
) -> TokenPairResponse:
    """Pure DTO mapper requiring pre-signed tokens (zero signing side effects)."""
    return TokenPairResponse(
        access_token=access_token,
        refresh_token=refresh_token,
        token_type="bearer",
        expires_in=expires_in,
        user=to_user_response(user),
    )
