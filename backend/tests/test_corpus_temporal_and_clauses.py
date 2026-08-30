"""Database and API verification for 2025-2026 legal corpus and temporal warnings."""

from __future__ import annotations

import os

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select

from app.core.config import get_settings
from app.db.session import build_async_engine, build_session_factory
from app.models.legal_corpus import DocumentStatus, LegalArticle, LegalClause, LegalDocument


@pytest.mark.asyncio
async def test_postgresql_corpus_zero_truncations_zero_synthetic_and_2025_updates() -> None:
    """Direct PostgreSQL audit verifying Gate G2 legal corpus invariants."""
    settings = get_settings()
    engine = build_async_engine(settings.database_url)
    factory = build_session_factory(engine)
    try:
        async with factory() as session:
            trunc_count = (
                await session.execute(
                    select(func.count(LegalArticle.id)).where(
                        LegalArticle.full_text.contains("...")
                    )
                )
            ).scalar_one()
            assert trunc_count == 0

            synthetic_count = (
                await session.execute(
                    select(func.count(LegalArticle.id)).where(
                        LegalArticle.full_text.contains("Thuộc danh mục tội phạm tại Khoản 2")
                    )
                )
            ).scalar_one()
            assert synthetic_count == 0

            clause_count = (await session.execute(select(func.count(LegalClause.id)))).scalar_one()
            assert clause_count >= 500

            docs = {
                doc.code: doc
                for doc in (await session.execute(select(LegalDocument))).scalars().all()
            }
            assert docs["ND1442021"].status == DocumentStatus.SUPERSEDED
            assert docs["ND1442021"].superseded_by_code == "ND2822025"
            assert docs["ND2822025"].status == DocumentStatus.ACTIVE

            assert docs["VBQPPL2015"].status == DocumentStatus.SUPERSEDED
            assert docs["VBQPPL2015"].superseded_by_code == "VBQPPL2025"
            assert docs["VBQPPL2025"].status == DocumentStatus.ACTIVE

            assert docs["LDD2013"].status == DocumentStatus.SUPERSEDED
            assert docs["LDD2013"].superseded_by_code == "LDD2024"
            assert docs["LDD2024"].status == DocumentStatus.ACTIVE
            assert docs["TTATGTDB2024"].status == DocumentStatus.ACTIVE
            assert docs["ND1682024"].status == DocumentStatus.ACTIVE
            assert docs["TCTAND2024"].status == DocumentStatus.ACTIVE

            # Verify Law 86/2025/QH15 death-penalty abolition on Art. 353 & 354
            art_353 = (
                await session.execute(
                    select(LegalArticle).where(LegalArticle.article_code == "BLHS2015_D353")
                )
            ).scalar_one()
            art_354 = (
                await session.execute(
                    select(LegalArticle).where(LegalArticle.article_code == "BLHS2015_D354")
                )
            ).scalar_one()
            assert "tử hình" not in art_353.full_text.lower()
            assert "tử hình" not in art_354.full_text.lower()
            assert "tù chung thân" in art_353.full_text.lower()
            assert "tù chung thân" in art_354.full_text.lower()
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_clause_hierarchy_lookup_and_superseded_temporal_warning(client: AsyncClient) -> None:
    """Lookup returns Khoan/Diem clauses on BLDS 644 and temporal warning on repealed ND1442021."""
    login = await client.post(
        "/api/v1/auth/login",
        json={"email": "student@vietlaw.edu.vn", "password": os.environ["SEED_DEFAULT_PASSWORD"]},
    )
    assert login.status_code == 200
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

    resp_644 = await client.get(
        "/api/v1/corpus/lookup?law_code=BLDS2015&article_number=644",
        headers=headers,
    )
    assert resp_644.status_code == 200
    d644 = resp_644.json()
    assert d644["temporal_warning"] is None
    clause_paths = [c["clause_path"] for c in d644["clauses"]]
    assert any(p.startswith("BLDS2015:D644:K1") for p in clause_paths)
    assert any(p.startswith("BLDS2015:D644:K2") for p in clause_paths)

    resp_nd144 = await client.get(
        "/api/v1/corpus/lookup?law_code=ND1442021&article_number=7",
        headers=headers,
    )
    assert resp_nd144.status_code == 200
    d144 = resp_nd144.json()
    assert d144["temporal_warning"] is not None
    assert d144["temporal_warning"]["status"] == "SUPERSEDED"
    assert d144["temporal_warning"]["superseded_by_code"] == "ND2822025"
