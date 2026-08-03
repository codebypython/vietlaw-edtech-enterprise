"""Password hashing (Argon2) with constant-time verification and stateless JWT helpers."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import jwt
from pwdlib import PasswordHash

from app.core.config import Settings

_PASSWORD_HASHER = PasswordHash.recommended()

# Pre-computed once at module import for constant-time unknown-user login verification.
TIMING_SAFE_DUMMY_HASH: str = _PASSWORD_HASHER.hash("timing-safe-dummy-verification-secret-2026")


def hash_password(plain_password: str) -> str:
    """Hash a plain-text password using Argon2id."""
    return _PASSWORD_HASHER.hash(plain_password)


def verify_password(plain_password: str, password_hash: str) -> bool:
    """Verify a plain-text password against an Argon2 hash."""
    try:
        return bool(_PASSWORD_HASHER.verify(plain_password, password_hash))
    except Exception:
        return False


@dataclass(frozen=True)
class AccessTokenClaims:
    user_id: UUID
    email: str
    role: str
    jti: str
    exp: int


@dataclass(frozen=True)
class RefreshTokenClaims:
    user_id: UUID
    jti: str
    exp: int


def create_access_token(
    *,
    user_id: UUID,
    email: str,
    role: str,
    settings: Settings,
) -> tuple[str, int]:
    """Mint a signed stateless JWT access token and return (token, ttl_seconds)."""
    now = datetime.now(UTC)
    ttl_seconds = settings.access_token_expire_minutes * 60
    expires_at = now + timedelta(seconds=ttl_seconds)
    payload: dict[str, Any] = {
        "sub": str(user_id),
        "email": email,
        "role": role,
        "typ": "access",
        "jti": str(uuid4()),
        "iat": int(now.timestamp()),
        "exp": int(expires_at.timestamp()),
    }
    token = jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)
    return token, ttl_seconds


def create_refresh_token(*, user_id: UUID, settings: Settings) -> tuple[str, str, int]:
    """Mint a signed refresh token and return (token, jti, ttl_seconds)."""
    now = datetime.now(UTC)
    ttl_seconds = settings.refresh_token_expire_days * 86400
    expires_at = now + timedelta(seconds=ttl_seconds)
    jti = str(uuid4())
    payload: dict[str, Any] = {
        "sub": str(user_id),
        "typ": "refresh",
        "jti": jti,
        "iat": int(now.timestamp()),
        "exp": int(expires_at.timestamp()),
    }
    token = jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)
    return token, jti, ttl_seconds


def decode_access_token(token: str, settings: Settings) -> AccessTokenClaims:
    """Decode and validate an access JWT."""
    payload = jwt.decode(
        token,
        settings.jwt_secret_key,
        algorithms=[settings.jwt_algorithm],
        options={"require": ["sub", "email", "role", "typ", "jti", "exp"]},
    )
    if payload.get("typ") != "access":
        raise jwt.InvalidTokenError("Token type is not access.")
    return AccessTokenClaims(
        user_id=UUID(str(payload["sub"])),
        email=str(payload["email"]),
        role=str(payload["role"]),
        jti=str(payload["jti"]),
        exp=int(payload["exp"]),
    )


def decode_refresh_token(token: str, settings: Settings) -> RefreshTokenClaims:
    """Decode and validate a refresh JWT."""
    payload = jwt.decode(
        token,
        settings.jwt_secret_key,
        algorithms=[settings.jwt_algorithm],
        options={"require": ["sub", "typ", "jti", "exp"]},
    )
    if payload.get("typ") != "refresh":
        raise jwt.InvalidTokenError("Token type is not refresh.")
    return RefreshTokenClaims(
        user_id=UUID(str(payload["sub"])),
        jti=str(payload["jti"]),
        exp=int(payload["exp"]),
    )
