"""Tests for Server-Side PostgreSQL Sessions, Anti-IDOR, Title Lock, and Regenerate."""

from __future__ import annotations

import pytest
from httpx import AsyncClient

from tests.conftest import unique_email


async def _register_user(
    client: AsyncClient,
    cleanup_registry: dict[str, list[str]],
    prefix: str,
) -> dict[str, str]:
    email = unique_email(prefix)
    cleanup_registry["emails"].append(email)
    resp = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "StrongPassword123", "full_name": f"User {prefix}"},
    )
    assert resp.status_code == 201
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


@pytest.mark.asyncio
async def test_sessions_anti_idor_title_lock_what_if_and_regenerate(
    client: AsyncClient,
    cleanup_registry: dict[str, list[str]],
) -> None:
    """Verify JWT, User A vs B 404 isolation, title lock, What-If, and regenerate."""
    assert (await client.get("/api/v1/sessions")).status_code == 401

    headers_a = await _register_user(client, cleanup_registry, "sess_a")
    headers_b = await _register_user(client, cleanup_registry, "sess_b")

    # 1. User A creates session and sends Turn 1 (Inheritance)
    s_resp = await client.post(
        "/api/v1/sessions",
        headers=headers_a,
        json={"study_mode": "EXAM_BAREM_SOLVER"},
    )
    assert s_resp.status_code == 201
    session_id = s_resp.json()["id"]

    t1 = await client.post(
        "/api/v1/study/chat",
        headers=headers_a,
        json={
            "session_id": session_id,
            "query": (
                "Ông A có tài sản riêng 900 triệu đồng, chết không di chúc, "
                "để lại vợ B và 2 con C1, C2."
            ),
        },
    )
    assert t1.status_code == 200
    assert t1.json()["symbolic_anchor"]["net_estate_vnd"] == 900_000_000

    # 2. User A renames & pins session -> title must remain locked across subsequent turns
    custom_title = "Chuyên đề Thừa kế ĐHBK"
    patch_resp = await client.patch(
        f"/api/v1/sessions/{session_id}",
        headers=headers_a,
        json={"title": custom_title, "is_pinned": True},
    )
    assert patch_resp.status_code == 200
    assert patch_resp.json()["title"] == custom_title
    assert patch_resp.json()["is_title_locked"] is True
    assert patch_resp.json()["is_pinned"] is True

    # 3. Anti-IDOR: User B cannot read, rename, delete, chat, or regenerate User A's session
    assert (
        await client.get(f"/api/v1/sessions/{session_id}", headers=headers_b)
    ).status_code == 404
    assert (
        await client.patch(
            f"/api/v1/sessions/{session_id}",
            headers=headers_b,
            json={"title": "Hijacked"},
        )
    ).status_code == 404
    assert (
        await client.delete(f"/api/v1/sessions/{session_id}", headers=headers_b)
    ).status_code == 404
    assert (
        await client.post(
            "/api/v1/study/chat",
            headers=headers_b,
            json={"session_id": session_id, "query": "Đọc trộm ngữ cảnh"},
        )
    ).status_code == 404
    assert (
        await client.put(
            f"/api/v1/sessions/{session_id}/messages/0/regenerate",
            headers=headers_b,
            json={"content": "Đọc trộm"},
        )
    ).status_code == 404

    # 4. Turn 2 What-If reads structured_state from PostgreSQL; title stays locked!
    t2 = await client.post(
        "/api/v1/study/chat",
        headers=headers_a,
        json={
            "session_id": session_id,
            "query": "Giả sử con C1 từ chối nhận di sản theo Điều 620 thì chia lại thế nào?",
        },
    )
    assert t2.status_code == 200
    t2_data = t2.json()
    assert t2_data["title"] == custom_title
    t2_amounts = {
        row["heir_name"]: row["amount_vnd"]
        for row in t2_data["symbolic_anchor"]["structured_table"]
    }
    assert t2_amounts["Con C1"] == 0
    assert t2_amounts["Bà B (Vợ)"] == 450_000_000
    assert t2_amounts["Con C2"] == 450_000_000

    # 5. Turn 3 Topic-Shift Gate resets inheritance state on criminal age query
    t3 = await client.post(
        "/api/v1/study/chat",
        headers=headers_a,
        json={
            "session_id": session_id,
            "query": (
                "T (15 tuổi) phạm tội lừa đảo chiếm đoạt tài sản Khoản 3 Điều 174 "
                "BLHS 2015 có chịu TNHS không?"
            ),
        },
    )
    assert t3.status_code == 200
    assert t3.json()["archetype_mode"] == "CRIMINAL_AGE"
    assert t3.json()["provenance"]["topic_continuity"] == "topic_shifted_domain_switch"

    detail_before = await client.get(f"/api/v1/sessions/{session_id}", headers=headers_a)
    assert len(detail_before.json()["messages"]) == 6  # 3 user + 3 assistant turns (0..5)

    # 6. In-place Regenerate at Turn 2 truncates turns >= 2 & restores Turn 1 state
    regen = await client.put(
        f"/api/v1/sessions/{session_id}/messages/2/regenerate",
        headers=headers_a,
        json={
            "content": (
                "Giả sử phát sinh chi phí mai táng là 90 triệu đồng "
                "thì mỗi người nhận bao nhiêu?"
            ),
        },
    )
    assert regen.status_code == 200
    regen_data = regen.json()
    assert regen_data["turn_index"] == 2
    assert regen_data["title"] == custom_title
    assert regen_data["symbolic_anchor"]["net_estate_vnd"] == 810_000_000
    # Turn 1 C1 was NOT disclaimed; restoring Turn 1 snapshot gives 3 equal shares of 270M!
    regen_amounts = [row["amount_vnd"] for row in regen_data["symbolic_anchor"]["structured_table"]]
    assert regen_amounts == [270_000_000, 270_000_000, 270_000_000]

    detail_after = await client.get(f"/api/v1/sessions/{session_id}", headers=headers_a)
    msgs_after = detail_after.json()["messages"]
    assert len(msgs_after) == 4  # Turns 0, 1, 2, 3 ONLY (no duplicate tail!)
    assert [m["turn_index"] for m in msgs_after] == [0, 1, 2, 3]

    # 7. Delete owned session cleanly
    assert (
        await client.delete(f"/api/v1/sessions/{session_id}", headers=headers_a)
    ).status_code == 204
    assert (
        await client.get(f"/api/v1/sessions/{session_id}", headers=headers_a)
    ).status_code == 404
