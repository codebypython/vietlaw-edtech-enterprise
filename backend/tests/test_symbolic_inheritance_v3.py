"""Tests for Next-Gen Inheritance Symbolic Solver (Art. 651 Orders 1-3, 652, 620, 621, 643, 644)."""

from __future__ import annotations

import os

import pytest
from httpx import AsyncClient


async def _student_headers(client: AsyncClient) -> dict[str, str]:
    login = await client.post(
        "/api/v1/auth/login",
        json={
            "email": "student@vietlaw.edu.vn",
            "password": os.environ["SEED_DEFAULT_PASSWORD"],
        },
    )
    assert login.status_code == 200
    return {"Authorization": f"Bearer {login.json()['access_token']}"}


@pytest.mark.asyncio
async def test_verify_inheritance_requires_jwt(client: AsyncClient) -> None:
    resp = await client.post(
        "/api/v1/verify/inheritance",
        json={"query": "Ông A có tài sản riêng 600 triệu đồng, chết không di chúc."},
    )
    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_order_2_and_order_3_cascade_and_no_art_644_leak(client: AsyncClient) -> None:
    """Cascade cleanly to Order 2/3 without dividing by zero or citing Art. 644."""
    headers = await _student_headers(client)

    # Order 2 natural text: single, parents dead, no children, 2 siblings
    r_ord2 = await client.post(
        "/api/v1/verify/inheritance",
        headers=headers,
        json={
            "query": (
                "Ông A độc thân có tài sản riêng 800 triệu đồng, cha mẹ đều đã mất, "
                "không có con, chỉ còn em trai E và chị gái F. Ông A chết không để lại di chúc."
            )
        },
    )
    assert r_ord2.status_code == 200
    d2 = r_ord2.json()
    res2 = d2["result"]
    assert res2["net_estate_vnd"] == 800_000_000
    assert res2["intestate_order_used"] == 2
    assert res2["art_644_applied"] is False
    assert res2["conservation_verified"] is True
    assert all("644" not in c for c in res2["citations"])
    assert "644" not in d2["solution_text"]
    amounts = [a["amount_vnd"] for a in res2["allocations"]]
    assert sorted(amounts) == [400_000_000, 400_000_000]

    # Order 3 direct state: uncle/aunt
    r_ord3 = await client.post(
        "/api/v1/verify/inheritance",
        headers=headers,
        json={
            "case_state": {
                "deceased_name": "Ông A",
                "tai_san_rieng_vnd": 900_000_000,
                "has_valid_will": False,
                "heirs": [
                    {"id": "u1", "name": "Chú ruột U1", "relation": "UNCLE_AUNT"},
                    {"id": "u2", "name": "Cô ruột U2", "relation": "UNCLE_AUNT"},
                    {"id": "u3", "name": "Cậu ruột U3", "relation": "UNCLE_AUNT"},
                ],
            }
        },
    )
    assert r_ord3.status_code == 200
    res3 = r_ord3.json()["result"]
    assert res3["intestate_order_used"] == 3
    assert res3["art_644_applied"] is False
    assert [a["amount_vnd"] for a in res3["allocations"]] == [300_000_000, 300_000_000, 300_000_000]


@pytest.mark.asyncio
async def test_complex_holdout_inheritance_cases_and_patch_security(client: AsyncClient) -> None:
    """Verify Art. 652, 620, 621, 643, cash/charity + 644 top-up, and block model_dump patch."""
    headers = await _student_headers(client)

    # 1. Art. 652 Representation
    r_652 = await client.post(
        "/api/v1/verify/inheritance",
        headers=headers,
        json={
            "query": (
                "Ông A có tài sản riêng 1,2 tỷ đồng, chết không để lại di chúc. "
                "Hàng thừa kế gồm vợ là bà B, con gái C2 còn sống, "
                "và con trai C1 đã chết trước ông A "
                "(C1 để lại 2 con đẻ là cháu D1 và D2). Hãy chia thừa kế."
            )
        },
    )
    assert r_652.status_code == 200
    res_652 = r_652.json()["result"]
    assert res_652["net_estate_vnd"] == 1_200_000_000
    assert res_652["art_644_applied"] is False
    assert "Điều 652 BLDS 2015" in res_652["citations"]
    by_name = {a["heir_name"]: a["amount_vnd"] for a in res_652["allocations"]}
    assert by_name["Bà B (Vợ)"] == 400_000_000
    assert by_name["Con C2"] == 400_000_000
    assert by_name["Cháu D1 (Thế vị C1)"] == 200_000_000
    assert by_name["Cháu D2 (Thế vị C1)"] == 200_000_000

    # 2. Art. 620 Disclaimer
    r_620 = await client.post(
        "/api/v1/verify/inheritance",
        headers=headers,
        json={
            "query": (
                "Ông A có tài sản riêng 600 triệu đồng, chết không để lại di chúc. "
                "Hàng thừa kế thứ nhất có vợ B, mẹ đẻ M và 2 con là C1, C2. "
                "Tuy nhiên, con C1 có văn bản từ chối nhận di sản hợp lệ."
            )
        },
    )
    assert r_620.status_code == 200
    res_620 = r_620.json()["result"]
    assert "Điều 620 BLDS 2015" in res_620["citations"]
    assert sorted(a["amount_vnd"] for a in res_620["allocations"]) == [
        0,
        200_000_000,
        200_000_000,
        200_000_000,
    ]

    # 3. Art. 621 Unworthy + Hamilton rounding
    r_621 = await client.post(
        "/api/v1/verify/inheritance",
        headers=headers,
        json={
            "query": (
                "Ông A có tài sản riêng 1 tỷ đồng, chết không để lại di chúc. "
                "Hàng thừa kế gồm vợ B, bố đẻ P và 2 con thành niên là C1, C2. "
                "Biết C1 đã bị Tòa án kết án về hành vi cố ý xâm phạm tính mạng ông A."
            )
        },
    )
    assert r_621.status_code == 200
    res_621 = r_621.json()["result"]
    assert "Điều 621 BLDS 2015" in res_621["citations"]
    assert res_621["conservation_verified"] is True
    assert sum(a["amount_vnd"] for a in res_621["allocations"]) == 1_000_000_000
    assert sorted(a["amount_vnd"] for a in res_621["allocations"]) == [
        0,
        333_333_333,
        333_333_333,
        333_333_334,
    ]

    # 4. Charity gift + Art. 644 compulsory 2/3 top-up
    r_644 = await client.post(
        "/api/v1/verify/inheritance",
        headers=headers,
        json={
            "query": (
                "Ông A có tài sản riêng 1,2 tỷ đồng, lập di chúc hợp pháp tặng 600 triệu "
                "đồng cho Quỹ từ thiện F, phần còn lại không định đoạt. Hàng thừa kế "
                "gồm vợ B và 2 con thành niên có khả năng lao động là C1, C2."
            )
        },
    )
    assert r_644.status_code == 200
    res_644 = r_644.json()["result"]
    assert res_644["art_644_applied"] is True
    assert "Điều 644 BLDS 2015" in res_644["citations"]
    map_644 = {a["heir_name"]: a["amount_vnd"] for a in res_644["allocations"]}
    assert map_644["Bà B (Vợ)"] == 266_666_667
    assert map_644["Con C1"] == 200_000_000
    assert map_644["Con C2"] == 200_000_000
    assert map_644["Quỹ từ thiện F"] == 533_333_333

    # 5. Art. 643 Predeceased will beneficiary -> pure intestate without citing Art. 644
    r_643 = await client.post(
        "/api/v1/verify/inheritance",
        headers=headers,
        json={
            "query": (
                "Ông A có tài sản riêng 1,2 tỷ đồng, lập di chúc hợp pháp để lại toàn bộ "
                "di sản cho bạn là ông X. Tuy nhiên ông X chết trước ông A. Sau đó "
                "ông A chết, hàng thừa kế còn vợ B và 1 con là chị C."
            )
        },
    )
    assert r_643.status_code == 200
    res_643 = r_643.json()["result"]
    assert "Điều 643 BLDS 2015" in res_643["citations"]
    assert res_643["art_644_applied"] is False
    assert all("644" not in c for c in res_643["citations"])
    map_643 = {a["heir_name"]: a["amount_vnd"] for a in res_643["allocations"]}
    assert map_643["Bà B (Vợ)"] == 600_000_000
    assert map_643["Con C"] == 600_000_000

    # 6. Security: block model_dump overwrite in apply_patches (HTTP 422, NEVER 500)
    bad_patch = await client.post(
        "/api/v1/verify/inheritance",
        headers=headers,
        json={
            "case_state": {
                "deceased_name": "Ông A",
                "tai_san_rieng_vnd": 600_000_000,
                "heirs": [{"id": "c1", "name": "Con C1", "relation": "CHILD"}],
            },
            "patches": [{"op": "SET_FIELD", "field": "model_dump", "value": "pwned"}],
        },
    )
    assert bad_patch.status_code == 422
    assert bad_patch.json()["detail"]["error_code"] == "INVALID_PATCH_OPERATION"
