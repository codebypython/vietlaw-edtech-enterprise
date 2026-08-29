"""Pytest configuration and real PostgreSQL/Redis integration fixtures."""

from __future__ import annotations

import os
from collections.abc import AsyncGenerator
from pathlib import Path
from uuid import uuid4

import pytest_asyncio
from dotenv import dotenv_values
from httpx import ASGITransport, AsyncClient

# Load .env.test strictly before importing application Settings/create_app
_TEST_ENV_PATH = Path(__file__).resolve().parents[2] / ".env.test"
for key, val in dotenv_values(_TEST_ENV_PATH).items():
    if val is not None:
        os.environ[key] = val

from app.core.config import get_settings  # noqa: E402
from app.main import create_app  # noqa: E402
from app.modules.corpus.repository import CorpusRepository  # noqa: E402

get_settings.cache_clear()


@pytest_asyncio.fixture
async def client() -> AsyncGenerator[AsyncClient, None]:
    """Yield an AsyncClient connected to real PostgreSQL (vietlaw_edtech_test) and Redis (/1)."""
    app = create_app()
    async with app.router.lifespan_context(app):
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://testserver",
        ) as async_client:
            # Flush only Redis test DB (/1) rate-limit/refresh keys cleanly before each test
            await app.state.redis.flushdb()
            yield async_client


@pytest_asyncio.fixture
async def cleanup_registry() -> AsyncGenerator[dict[str, list[str]], None]:
    """Track created test emails and doc codes for strictly scoped CASCADE cleanup."""
    created: dict[str, list[str]] = {"emails": [], "doc_codes": []}
    yield created

    from sqlalchemy import delete

    from app.db.session import build_async_engine, build_session_factory
    from app.models.user import User

    settings = get_settings()
    engine = build_async_engine(settings.database_url)
    factory = build_session_factory(engine)
    try:
        async with factory() as session:
            if created["emails"]:
                await session.execute(
                    delete(User).where(User.email.in_([e.lower() for e in created["emails"]]))
                )
                await session.commit()
            if created["doc_codes"]:
                repo = CorpusRepository(session)
                await repo.delete_documents_by_codes(created["doc_codes"])
    finally:
        await engine.dispose()


def unique_email(prefix: str = "user") -> str:
    return f"{prefix}_{uuid4().hex[:10]}@example.com"
