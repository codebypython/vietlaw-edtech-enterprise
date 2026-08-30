"""Hybrid PostgreSQL search, temporal as_of_date filtering, and runtime ingestion tests."""

from __future__ import annotations

import os
from uuid import uuid4

import pytest
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_hybrid_search_temporal_filtering_and_like_escaping(client: AsyncClient) -> None:
    """Default search excludes SUPERSEDED laws; as_of_date recovers historical laws."""
    login = await client.post(
        "/api/v1/auth/login",
        json={"email": "student@vietlaw.edu.vn", "password": os.environ["SEED_DEFAULT_PASSWORD"]},
    )
    assert login.status_code == 200
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

    # 1. Default active-only search on BLDS 644
    search_active = await client.post(
        "/api/v1/corpus/search",
        headers=headers,
        json={"query": "Khoản 1 Điều 644 Bộ luật Dân sự hai phần ba suất thừa kế", "top_k": 5},
    )
    assert search_active.status_code == 200
    data = search_active.json()
    assert data["embedding_backend"] == "deterministic_ngram_384d"
    assert data["total_found"] >= 1
    assert all(hit["status"] == "ACTIVE" for hit in data["hits"])
    assert any(
        hit["law_code"] == "BLDS2015" and hit["article_number"] == 644 for hit in data["hits"]
    )

    # 2. Default search excludes ND1442021, whereas as_of_date=2023-06-01 includes it
    search_now_144 = await client.post(
        "/api/v1/corpus/search",
        headers=headers,
        json={"query": "Nghị định 144/2021/NĐ-CP", "law_code": "ND1442021", "top_k": 5},
    )
    assert search_now_144.status_code == 200
    assert search_now_144.json()["total_found"] == 0

    search_2023 = await client.post(
        "/api/v1/corpus/search",
        headers=headers,
        json={
            "query": "trật tự công cộng Điều 7",
            "law_code": "ND1442021",
            "as_of_date": "2023-06-01",
            "top_k": 5,
        },
    )
    assert search_2023.status_code == 200
    hits_2023 = search_2023.json()["hits"]
    assert len(hits_2023) >= 1
    assert hits_2023[0]["law_code"] == "ND1442021"
    assert hits_2023[0]["temporal_warning"]["superseded_by_code"] == "ND2822025"

    # 3. Escaped SQL LIKE wildcard check ('%' must match literal %, not all rows)
    like_pct = await client.get(
        "/api/v1/corpus/articles?q=%25&limit=50",
        headers=headers,
    )
    assert like_pct.status_code == 200
    assert like_pct.json()["total"] < 50


@pytest.mark.asyncio
async def test_dynamic_runtime_ingestion_and_supersede_workflow(
    client: AsyncClient,
    cleanup_registry: dict[str, list[str]],
) -> None:
    """Lecturer/Admin can ingest new statutes at runtime and mark documents superseded."""
    seed_pw = os.environ["SEED_DEFAULT_PASSWORD"]
    lec_login = await client.post(
        "/api/v1/auth/login",
        json={"email": "lecturer@vietlaw.edu.vn", "password": seed_pw},
    )
    assert lec_login.status_code == 200
    lec_headers = {"Authorization": f"Bearer {lec_login.json()['access_token']}"}

    doc_code = f"TESTLAW_{uuid4().hex[:6].upper()}"
    cleanup_registry["doc_codes"].append(doc_code)

    before_docs = (await client.get("/api/v1/corpus/documents", headers=lec_headers)).json()
    before_count = len(before_docs)

    ingest_resp = await client.post(
        "/api/v1/admin/corpus/documents",
        headers=lec_headers,
        json={
            "code": doc_code,
            "title": "Quy chế Học vụ Đại học Bách khoa năm 2026",
            "doc_type": "Quy chế",
            "official_number": "999/QĐ-ĐHBK",
            "issuing_body": "Đại học Bách khoa Đà Nẵng",
            "effective_from": "2026-01-01",
            "status": "ACTIVE",
            "articles": [
                {
                    "article_number": 10,
                    "title": "Điều 10. Liêm chính học thuật",
                    "chapter_title": "Chương II: Kỷ luật học tập",
                    "full_text": (
                        "1. Sinh viên không được sao chép bài thi dưới mọi hình thức.\n"
                        "a) Phải tự thực hiện bài tập lớn và đồ án chuyên ngành;\n"
                        "b) Trích dẫn đầy đủ nguồn tài liệu tham khảo."
                    ),
                }
            ],
        },
    )
    assert ingest_resp.status_code == 201
    ingest_data = ingest_resp.json()
    assert ingest_data["code"] == doc_code
    assert ingest_data["articles_ingested"] == 1
    assert ingest_data["clauses_generated"] >= 2

    after_docs = (await client.get("/api/v1/corpus/documents", headers=lec_headers)).json()
    assert len(after_docs) == before_count + 1

    # Immediately searchable via Hybrid PG search without server restart
    search_new = await client.post(
        "/api/v1/corpus/search",
        headers=lec_headers,
        json={"query": "liêm chính học thuật sao chép bài thi", "law_code": doc_code, "top_k": 3},
    )
    assert search_new.status_code == 200
    assert search_new.json()["total_found"] >= 1

    # Mark document superseded
    sup_resp = await client.patch(
        f"/api/v1/admin/corpus/documents/{doc_code}/supersede",
        headers=lec_headers,
        json={"superseded_by_code": "VBQPPL2025", "effective_to": "2026-06-30"},
    )
    assert sup_resp.status_code == 200
    assert sup_resp.json()["status"] == "SUPERSEDED"
    assert sup_resp.json()["superseded_by_code"] == "VBQPPL2025"
