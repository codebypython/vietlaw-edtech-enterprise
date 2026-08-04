"""Async repository for User persistence."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.errors import rethrow_as_persistence_error
from app.models.user import User, UserRole


class UserRepository:
    """Encapsulated database queries for the users table."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def find_by_email(self, email: str) -> User | None:
        normalized = email.strip().lower()
        stmt = select(User).where(func.lower(User.email) == normalized)
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def find_by_id(self, user_id: UUID) -> User | None:
        stmt = select(User).where(User.id == user_id)
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def create_user(
        self,
        *,
        email: str,
        password_hash: str,
        full_name: str,
        role: UserRole,
    ) -> User:
        normalized_email = email.strip().lower()
        user = User(
            email=normalized_email,
            password_hash=password_hash,
            full_name=full_name,
            role=role,
            is_active=True,
        )
        self._session.add(user)
        try:
            await self._session.commit()
            await self._session.refresh(user)
            return user
        except Exception as exc:
            await self._session.rollback()
            rethrow_as_persistence_error(
                exc,
                operation="create_user",
                context={"email": normalized_email, "role": role.value},
            )
