"""Tests for Criminal Age Solver (Art. 12(2) catalog, DB penalty, Art. 417 BLTTHS)."""

from __future__ import annotations

import os

import pytest
from httpx import AsyncClient

from app.modules.symbolic.criminal_age_solver import ART_12_CLAUSE_2_CATALOG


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


def test_art_12_clause_2_exact_28_crime_catalog() -> None:
    """Confirm exact 28-article Art. 12(2) catalog (no 174/175; includes 265..304)."""
    assert len(ART_12_CLAUSE_2_CATALOG) == 28
    assert 174 not in ART_12_CLAUSE_2_CATALOG
    assert 175 not in ART_12_CLAUSE_2_CATALOG
    for art in (265, 266, 286, 287, 289, 290, 299, 303, 304):
        assert art in ART_12_CLAUSE_2_CATALOG


@pytest.mark.asyncio
async def test_criminal_age_28_catalog_db_lookup_and_art_417(client: AsyncClient) -> None:
    """Verify Art. 174 non-liability, Art. 290(3) & Art. 123 DB penalty resolution, and Art. 417."""
    assert (
        await client.post(
            "/api/v1/verify/criminal-age",
            json={"query": "Nam 15 tuổi giết người"},
        )
    ).status_code == 401

    headers = await _student_headers(client)

    # 1. 15yo committing Art. 174 Fraud (very serious) -> NOT liable
    r_174 = await client.post(
        "/api/v1/verify/criminal-age",
        headers=headers,
        json={
            "query": (
                "T (15 tuổi) thực hiện hành vi lừa đảo chiếm đoạt tài sản theo Khoản 3 Điều 174 "
                "Bộ luật Hình sự 2015 (tội rất nghiêm trọng). "
                "T có phải chịu trách nhiệm hình sự không?"
            )
        },
    )
    assert r_174.status_code == 200
    d_174 = r_174.json()["result"]
    assert d_174["in_art_12_clause_2_catalog"] is False
    assert d_174["liable_for_criminal_responsibility"] is False

    # 2. 15yo committing Art. 290(3) (cyber fraud 300M) -> DB resolves VERY_SERIOUS
    r_290 = await client.post(
        "/api/v1/verify/criminal-age",
        headers=headers,
        json={
            "query": (
                "D (15 tuổi) sử dụng mạng máy tính chiếm đoạt tài sản trị giá 300 triệu đồng "
                "theo Khoản 3 Điều 290 BLHS 2015."
            )
        },
    )
    assert r_290.status_code == 200
    d_290 = r_290.json()["result"]
    assert d_290["resolved_from_db"] is True
    assert d_290["severity_resolved"] == "VERY_SERIOUS"
    assert d_290["in_art_12_clause_2_catalog"] is True
    assert d_290["liable_for_criminal_responsibility"] is True

    # 3. 'Nam 15 tuổi giết người' without severity phrase -> DB resolves D123 -> LIABLE
    r_murder = await client.post(
        "/api/v1/verify/criminal-age",
        headers=headers,
        json={"query": "Nam 15 tuổi giết người"},
    )
    assert r_murder.status_code == 200
    d_m = r_murder.json()["result"]
    assert d_m["resolved_from_db"] is True
    assert d_m["matched_article_blhs"] == 123
    assert d_m["severity_resolved"] == "EXTREMELY_SERIOUS"
    assert d_m["liable_for_criminal_responsibility"] is True

    # 4. Art. 417 BLTTHS 2015 — year-only birth (2010, offense 15/06/2025 -> 2010-12-31)
    r_417_year = await client.post(
        "/api/v1/verify/criminal-age",
        headers=headers,
        json={
            "query": (
                "Bị can Q chỉ xác định được sinh năm 2010. Ngày 15/06/2025, Q thực hiện hành vi "
                "cố ý gây thương tích thuộc Khoản 3 Điều 134 BLHS 2015."
            )
        },
    )
    assert r_417_year.status_code == 200
    d_y = r_417_year.json()["result"]
    assert d_y["art_417_applied"] is True
    assert 14.0 <= d_y["age_years"] < 15.0
    assert d_y["severity_resolved"] == "VERY_SERIOUS"
    assert d_y["liable_for_criminal_responsibility"] is True

    # 5. Art. 417 BLTTHS 2015 — month-only birth (08/2009, offense 10/08/2025 -> 2009-08-31)
    r_417_month = await client.post(
        "/api/v1/verify/criminal-age",
        headers=headers,
        json={
            "query": (
                "S (sinh tháng 08/2009, không rõ ngày sinh) "
                "thực hiện hành vi chống người thi hành công vụ "
                "vào ngày 10/08/2025 theo Khoản 1 Điều 330 BLHS 2015."
            )
        },
    )
    assert r_417_month.status_code == 200
    d_mo = r_417_month.json()["result"]
    assert d_mo["art_417_applied"] is True
    assert d_mo["age_years"] < 16.0
    assert d_mo["liable_for_criminal_responsibility"] is False

    # 6. Art. 417 BLTTHS 2015 — quarter-only birth (Quý 2 năm 2010 -> DOB 2010-06-30)
    r_417_q = await client.post(
        "/api/v1/verify/criminal-age",
        headers=headers,
        json={"query": "Bị can K sinh quý 2 năm 2010, phạm tội giết người vào ngày 15/07/2025."},
    )
    assert r_417_q.status_code == 200
    d_q = r_417_q.json()["result"]
    assert d_q["art_417_applied"] is True
    assert "2010-06-30" in (d_q["art_417_rule"] or "")
    assert d_q["liable_for_criminal_responsibility"] is True
