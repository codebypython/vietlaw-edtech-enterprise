"""Stateless authentication, Redis refresh token rotation, and constant-time login service."""

from __future__ import annotations

import asyncio

import jwt
from redis.asyncio import Redis

from app.core.config import Settings
from app.core.exceptions import AppError, unauthorized_error
from app.core.security import (
    TIMING_SAFE_DUMMY_HASH,
    create_access_token,
    create_refresh_token,
    decode_refresh_token,
    hash_password,
    verify_password,
)
from app.models.user import User, UserRole
from app.modules.auth.repository import UserRepository
from app.modules.auth.schemas import TokenPairResponse, to_token_pair_response


class AuthService:
    """Handles registration, login, refresh rotation, and logout revocation."""

    def __init__(self, *, repo: UserRepository, redis: Redis, settings: Settings) -> None:
        self._repo = repo
        self._redis = redis
        self._settings = settings

    @staticmethod
    def _refresh_key(jti: str) -> str:
        return f"rt:{jti}"

    async def _issue_token_pair(self, user: User) -> TokenPairResponse:
        access_token, expires_in = create_access_token(
            user_id=user.id,
            email=user.email,
            role=user.role.value,
            settings=self._settings,
        )
        refresh_token, refresh_jti, refresh_ttl = create_refresh_token(
            user_id=user.id,
            settings=self._settings,
        )
        await self._redis.setex(self._refresh_key(refresh_jti), refresh_ttl, str(user.id))
        return to_token_pair_response(
            user=user,
            access_token=access_token,
            refresh_token=refresh_token,
            expires_in=expires_in,
        )

    async def register_student(
        self,
        *,
        email: str,
        password: str,
        full_name: str,
    ) -> TokenPairResponse:
        password_hash = await asyncio.to_thread(hash_password, password)
        user = await self._repo.create_user(
            email=email,
            password_hash=password_hash,
            full_name=full_name,
            role=UserRole.STUDENT,
        )
        return await self._issue_token_pair(user)

    async def create_privileged_user(
        self,
        *,
        email: str,
        password: str,
        full_name: str,
        role: UserRole,
    ) -> User:
        password_hash = await asyncio.to_thread(hash_password, password)
        return await self._repo.create_user(
            email=email,
            password_hash=password_hash,
            full_name=full_name,
            role=role,
        )

    async def login(self, *, email: str, password: str) -> TokenPairResponse:
        user = await self._repo.find_by_email(email)
        # Constant-time check against a real Argon2 hash prevents email enumeration.
        candidate_hash = user.password_hash if user is not None else TIMING_SAFE_DUMMY_HASH
        password_ok = await asyncio.to_thread(verify_password, password, candidate_hash)

        if user is None or not password_ok:
            raise unauthorized_error("Invalid email or password.")
        if not user.is_active:
            raise AppError(
                status_code=403,
                error_code="ACCOUNT_DISABLED",
                detail="Account is inactive. Contact an administrator.",
            )
        return await self._issue_token_pair(user)

    async def refresh(self, *, refresh_token: str) -> TokenPairResponse:
        try:
            claims = decode_refresh_token(refresh_token, self._settings)
        except (jwt.PyJWTError, ValueError, TypeError) as exc:
            raise unauthorized_error("Invalid or expired refresh token.") from exc

        key = self._refresh_key(claims.jti)
        stored_user_id = await self._redis.getdel(key)
        if stored_user_id is None or stored_user_id != str(claims.user_id):
            raise unauthorized_error("Refresh token has been revoked or already rotated.")

        user = await self._repo.find_by_id(claims.user_id)
        if user is None or not user.is_active:
            raise unauthorized_error("User account is unavailable.")

        return await self._issue_token_pair(user)

    async def logout(self, *, refresh_token: str) -> None:
        try:
            claims = decode_refresh_token(refresh_token, self._settings)
        except (jwt.PyJWTError, ValueError, TypeError) as exc:
            raise unauthorized_error("Invalid or expired refresh token.") from exc
        await self._redis.delete(self._refresh_key(claims.jti))
