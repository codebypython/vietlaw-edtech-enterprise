"""Atomic Redis-backed rate limiter supporting IP-scoped and user-scoped buckets."""

from __future__ import annotations

import ipaddress
import logging
from collections.abc import Awaitable, Callable, Sequence
from typing import Annotated, cast

from fastapi import Depends, HTTPException, Request, Response, status
from redis.asyncio import Redis

from app.core.config import Settings, get_settings
from app.db.redis_client import get_redis
from app.models.user import User
from app.modules.auth.dependencies import get_current_user

logger = logging.getLogger("vietlaw.rate_limit")

# Atomic INCR + conditional EXPIRE inside Redis Lua VM (prevents ttl=-1 permanent locks).
_ATOMIC_INCR_EXPIRE_LUA = """
local current = redis.call("INCR", KEYS[1])
if current == 1 then
    redis.call("EXPIRE", KEYS[1], tonumber(ARGV[1]))
    return {current, tonumber(ARGV[1])}
end
local ttl = redis.call("TTL", KEYS[1])
if ttl < 0 then
    redis.call("EXPIRE", KEYS[1], tonumber(ARGV[1]))
    ttl = tonumber(ARGV[1])
end
return {current, ttl}
"""


def _is_trusted_proxy(ip_str: str, trusted_entries: set[str]) -> bool:
    if not trusted_entries:
        return False
    if "*" in trusted_entries or ip_str in trusted_entries:
        return True
    try:
        addr = ipaddress.ip_address(ip_str)
    except ValueError:
        return False
    for entry in trusted_entries:
        try:
            if "/" in entry:
                if addr in ipaddress.ip_network(entry, strict=False):
                    return True
            elif addr == ipaddress.ip_address(entry):
                return True
        except ValueError:
            continue
    return False


def extract_client_ip(request: Request, settings: Settings) -> str:
    """Extract client IP without blindly trusting spoofable X-Forwarded-For."""
    peer_ip = request.client.host if request.client else "unknown"
    trusted = settings.trusted_proxy_set
    if _is_trusted_proxy(peer_ip, trusted):
        forwarded_for = request.headers.get("x-forwarded-for", "")
        if forwarded_for:
            hops = [hop.strip() for hop in forwarded_for.split(",") if hop.strip()]
            for hop in reversed(hops):
                if not _is_trusted_proxy(hop, trusted):
                    return hop
            if hops:
                return hops[0]
    return peer_ip


async def enforce_rate_limit(
    *,
    redis: Redis,
    scope: str,
    subject: str,
    limit_per_minute: int,
    response: Response,
    request: Request | None = None,
) -> None:
    """Atomically increment per-minute counter in Redis and enforce HTTP 429 when exceeded."""
    key = f"rl:{scope}:{subject}"
    res = await cast(
        Awaitable[Sequence[int]],
        redis.eval(_ATOMIC_INCR_EXPIRE_LUA, 1, key, "60"),
    )
    count = int(res[0])
    ttl = max(1, int(res[1]))

    remaining = max(0, limit_per_minute - count)
    rl_headers = {
        "X-RateLimit-Limit": str(limit_per_minute),
        "X-RateLimit-Remaining": str(remaining),
        "X-RateLimit-Reset": str(ttl),
    }
    for header_name, header_val in rl_headers.items():
        response.headers[header_name] = header_val
    if request is not None:
        request.state.rate_limit_headers = rl_headers

    if count > limit_per_minute:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail={
                "error_code": "RATE_LIMIT_EXCEEDED",
                "message": f"Rate limit exceeded for {scope}. Retry after {ttl}s.",
            },
            headers={**rl_headers, "Retry-After": str(ttl)},
        )


def rate_limit_by_ip(scope: str, get_limit: Callable[[Settings], int]) -> Callable[..., object]:
    """FastAPI dependency enforcing an IP-scoped per-minute limit (for auth endpoints)."""

    async def _dependency(
        request: Request,
        response: Response,
        redis: Annotated[Redis, Depends(get_redis)],
        settings: Annotated[Settings, Depends(get_settings)],
    ) -> None:
        subject = f"ip:{extract_client_ip(request, settings)}"
        await enforce_rate_limit(
            redis=redis,
            scope=scope,
            subject=subject,
            limit_per_minute=get_limit(settings),
            response=response,
            request=request,
        )

    return _dependency


def rate_limit_by_user(scope: str, get_limit: Callable[[Settings], int]) -> Callable[..., object]:
    """FastAPI dependency enforcing an authenticated user-scoped per-minute limit."""

    async def _dependency(
        request: Request,
        response: Response,
        current_user: Annotated[User, Depends(get_current_user)],
        redis: Annotated[Redis, Depends(get_redis)],
        settings: Annotated[Settings, Depends(get_settings)],
    ) -> None:
        subject = f"u:{current_user.id}"
        await enforce_rate_limit(
            redis=redis,
            scope=scope,
            subject=subject,
            limit_per_minute=get_limit(settings),
            response=response,
            request=request,
        )

    return _dependency
