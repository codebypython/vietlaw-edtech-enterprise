"""SQLAlchemy declarative base and shared database utilities."""

from __future__ import annotations

from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    """Shared declarative base for all PostgreSQL ORM models."""
