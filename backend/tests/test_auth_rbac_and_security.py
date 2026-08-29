"""Auth, RBAC, constant-time verification, anti-cache, rate-limiting, and validation tests."""

from __future__ import annotations

import os
from unittest.mock import patch

import pytest
from httpx import AsyncClient

from tests.conftest import unique_email


@pytest.mark.asyncio
async def test_protected_routes_require_jwt(client: AsyncClient) -> None:
    """Every functional endpoint must reject unauthenticated callers with HTTP 401."""
    assert (await client.get("/api/v1/users/me")).status_code == 401
    assert (await client.get("/api/v1/corpus/documents")).status_code == 401
    assert (await client.get("/api/v1/corpus/articles")).status_code == 401
    assert (
        await client.get("/api/v1/corpus/lookup?law_code=BLDS2015&article_number=644")
    ).status_code == 401
    assert (
        await client.post("/api/v1/corpus/search", json={"query": "chia thừa kế"})
    ).status_code == 401
    assert (await client.get("/api/v1/curriculum/chapters")).status_code == 401
    assert (
        await client.post("/api/v1/curriculum/search", json={"query": "quy phạm pháp luật"})
    ).status_code == 401


@pytest.mark.asyncio
async def test_register_whitespace_rejection_and_duplicate_email_422(
    client: AsyncClient,
    cleanup_registry: dict[str, list[str]],
) -> None:
    """Reject whitespace-only fields at DTO layer and map uq_users_email collision to HTTP 422."""
    bad_resp = await client.post(
        "/api/v1/auth/register",
        json={"email": "bad@example.com", "password": "ValidPassword123", "full_name": "   "},
    )
    assert bad_resp.status_code == 422

    email = unique_email("student")
    cleanup_registry["emails"].append(email)

    ok_resp = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "ValidPassword123", "full_name": "Nguyễn Văn An"},
    )
    assert ok_resp.status_code == 201
    assert ok_resp.headers.get("cache-control") == "no-store"
    body = ok_resp.json()
    assert body["user"]["role"] == "STUDENT"
    assert body["user"]["email"] == email.lower()
    assert body["access_token"]
    assert body["refresh_token"]

    dup_resp = await client.post(
        "/api/v1/auth/register",
        json={"email": email.upper(), "password": "ValidPassword123", "full_name": "Duplicate"},
    )
    assert dup_resp.status_code == 422
    assert dup_resp.json()["detail"]["constraint"] == "uq_users_email"


@pytest.mark.asyncio
async def test_constant_time_unknown_user_login_and_refresh_rotation_logout(
    client: AsyncClient,
    cleanup_registry: dict[str, list[str]],
) -> None:
    """Verify dummy-hash password check for unknown emails, atomic refresh rotation, and logout."""
    with patch("app.modules.auth.service.verify_password", return_value=False) as spy_verify:
        bad_login = await client.post(
            "/api/v1/auth/login",
            json={"email": "nonexistent_user@example.com", "password": "WrongPassword123"},
        )
        assert bad_login.status_code == 401
        assert bad_login.headers.get("cache-control") == "no-store"
        assert spy_verify.call_count == 1

    email = unique_email("rot")
    cleanup_registry["emails"].append(email)
    reg = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "StrongPassword123", "full_name": "Trần Thị Bình"},
    )
    assert reg.status_code == 201
    tokens_1 = reg.json()

    me_resp = await client.get(
        "/api/v1/users/me",
        headers={"Authorization": f"Bearer {tokens_1['access_token']}"},
    )
    assert me_resp.status_code == 200
    assert me_resp.headers.get("cache-control") == "no-store"
    assert me_resp.json()["email"] == email

    ref_resp = await client.post(
        "/api/v1/auth/refresh",
        json={"refresh_token": tokens_1["refresh_token"]},
    )
    assert ref_resp.status_code == 200
    tokens_2 = ref_resp.json()
    assert tokens_2["refresh_token"] != tokens_1["refresh_token"]

    # Replaying consumed refresh token must fail with 401
    replay_resp = await client.post(
        "/api/v1/auth/refresh",
        json={"refresh_token": tokens_1["refresh_token"]},
    )
    assert replay_resp.status_code == 401

    # Logout revokes current refresh token
    logout_resp = await client.post(
        "/api/v1/auth/logout",
        json={"refresh_token": tokens_2["refresh_token"]},
    )
    assert logout_resp.status_code == 204

    post_logout_ref = await client.post(
        "/api/v1/auth/refresh",
        json={"refresh_token": tokens_2["refresh_token"]},
    )
    assert post_logout_ref.status_code == 401


@pytest.mark.asyncio
async def test_rbac_enforcement_and_redis_rate_limiting(
    client: AsyncClient,
    cleanup_registry: dict[str, list[str]],
) -> None:
    """Students receive 403 on admin routes; Admins succeed; auth rate limit enforces 429."""
    seed_pw = os.environ["SEED_DEFAULT_PASSWORD"]

    student_login = await client.post(
        "/api/v1/auth/login",
        json={"email": "student@vietlaw.edu.vn", "password": seed_pw},
    )
    assert student_login.status_code == 200
    student_token = student_login.json()["access_token"]

    forbidden_user_create = await client.post(
        "/api/v1/admin/users",
        headers={"Authorization": f"Bearer {student_token}"},
        json={
            "email": unique_email("blocked"),
            "password": "ValidPassword123",
            "full_name": "Unauthorized Lecturer",
            "role": "LECTURER",
        },
    )
    assert forbidden_user_create.status_code == 403

    admin_login = await client.post(
        "/api/v1/auth/login",
        json={"email": "admin@vietlaw.edu.vn", "password": seed_pw},
    )
    assert admin_login.status_code == 200
    admin_token = admin_login.json()["access_token"]

    lecturer_email = unique_email("lec")
    cleanup_registry["emails"].append(lecturer_email)
    created_lec = await client.post(
        "/api/v1/admin/users",
        headers={"Authorization": f"Bearer {admin_token}"},
        json={
            "email": lecturer_email,
            "password": "LecturerPassword123",
            "full_name": "PGS.TS Nguyễn Minh",
            "role": "LECTURER",
        },
    )
    assert created_lec.status_code == 201
    assert created_lec.json()["role"] == "LECTURER"

    # Rate limit test on auth_login (configured as 5 RPM in .env.test; 2 logins already used above)
    statuses = []
    for _ in range(5):
        r = await client.post(
            "/api/v1/auth/login",
            json={"email": "unknown_rate@example.com", "password": "BadPassword123"},
        )
        statuses.append(r.status_code)
    assert 429 in statuses
