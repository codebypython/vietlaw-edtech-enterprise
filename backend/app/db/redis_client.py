"""Async Redis client lifecycle and dependency."""

from __future__ import annotations

from typing import cast

from fastapi import Request
from redis.asyncio import Redis


def build_redis_client(redis_url: str) -> Redis:
    """Create an async Redis connection pool."""
    return cast(Redis, Redis.from_url(redis_url, encoding="utf-8", decode_responses=True))


async def get_redis(request: Request) -> Redis:
    """Return the lifespan-managed async Redis client."""
    client: Redis = request.app.state.redis
    return client
