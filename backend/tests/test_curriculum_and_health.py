"""Curriculum integrity, updated 2025 court/traffic lessons, and real health probes."""

from __future__ import annotations

import os

import pytest
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_health_live_and_ready_against_real_postgres_and_redis(client: AsyncClient) -> None:
    live = await client.get("/api/v1/health/live")
    assert live.status_code == 200
    assert live.json()["status"] == "alive"

    ready = await client.get("/api/v1/health/ready")
    assert ready.status_code == 200
    body = ready.json()
    assert body["status"] == "ready"
    assert body["checks"]["postgres"] is True
    assert body["checks"]["pgvector"] is True
    assert body["checks"]["redis"] is True
    assert body["checks"]["seeded_documents"] >= 17


@pytest.mark.asyncio
async def test_curriculum_chapters_schema_and_2025_legal_accuracy(client: AsyncClient) -> None:
    """Verify uniform legal_basis arrays and updated 3-tier court/2024 traffic content."""
    login = await client.post(
        "/api/v1/auth/login",
        json={"email": "student@vietlaw.edu.vn", "password": os.environ["SEED_DEFAULT_PASSWORD"]},
    )
    assert login.status_code == 200
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

    chapters_resp = await client.get("/api/v1/curriculum/chapters", headers=headers)
    assert chapters_resp.status_code == 200
    payload = chapters_resp.json()
    assert payload["total_units"] == 71
    assert len(payload["chapters"]) >= 5

    all_units = [u for ch in payload["chapters"] for u in ch["units"]]
    assert all(isinstance(u["legal_basis"], list) for u in all_units)
    assert all("..." not in u["content"] for u in all_units)

    by_code = {u["unit_code"]: u for u in all_units}
    assert "3 cấp" in by_code["TH_CH02_SEC05_JUDICIAL_COURTS"]["content"].lower()
    assert "168/2024/nđ-cp" in by_code["TH_CH04_SEC02_QPPL_EXPRESSION"]["content"].lower()

    search_resp = await client.post(
        "/api/v1/curriculum/search",
        headers=headers,
        json={"query": "Tòa án nhân dân khu vực 3 cấp", "top_k": 5},
    )
    assert search_resp.status_code == 200
    s_body = search_resp.json()
    assert s_body["total_found"] >= 1
    assert any(hit["unit_code"] == "TH_CH02_SEC05_JUDICIAL_COURTS" for hit in s_body["hits"])
