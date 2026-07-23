"""CLI script to idempotently seed PostgreSQL with 2025-2026 corpus and RBAC users."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
from datetime import date
from pathlib import Path

from dotenv import dotenv_values
from sqlalchemy import delete, func, select

from app.core.config import get_settings
from app.core.security import hash_password
from app.db.session import build_async_engine, build_session_factory
from app.models.legal_corpus import CurriculumUnit, DocumentStatus, LegalDocument
from app.models.user import User, UserRole
from app.modules.corpus.embedding_provider import build_embedding_provider
from app.modules.corpus.repository import CorpusRepository
from app.modules.corpus.schemas import ArticleIngestInput, DocumentIngestRequest
from app.modules.corpus.text_normalizer import build_dual_search_text, normalize_nfc

SEEDS_DIR = Path(__file__).resolve().parents[2] / "data" / "seeds"


async def seed_all() -> dict[str, int]:
    settings = get_settings()
    repo_root = Path(__file__).resolve().parents[3]
    env_candidate = repo_root / (
        ".env.test" if settings.database_url.endswith("_test") else ".env"
    )
    file_seed_pw = (
        dotenv_values(env_candidate).get("SEED_DEFAULT_PASSWORD")
        if env_candidate.exists()
        else None
    )
    explicit_pw = (os.environ.get("SEED_DEFAULT_PASSWORD") or file_seed_pw or "").strip()
    if settings.app_env.strip().lower() == "production" and not explicit_pw:
        raise RuntimeError(
            "SEED_DEFAULT_PASSWORD must be explicitly configured when seeding in production."
        )
    default_pw = explicit_pw or "VietLawDev_2026_Strong"

    engine = build_async_engine(settings.database_url)
    session_factory = build_session_factory(engine)
    embedder = build_embedding_provider(settings)

    statutes_path = SEEDS_DIR / "canonical_statutes_2026.json"
    curriculum_path = SEEDS_DIR / "canonical_curriculum_2026.json"

    statutes_data = json.loads(statutes_path.read_text(encoding="utf-8"))
    curriculum_data = json.loads(curriculum_path.read_text(encoding="utf-8"))
    docs_count = 0
    articles_count = 0
    clauses_count = 0

    try:
        # 1. Seed initial demo/RBAC accounts idempotently
        async with session_factory() as session:
            seed_users = [
                ("admin@vietlaw.edu.vn", "Quan tri vien He thong", UserRole.ADMIN),
                ("lecturer@vietlaw.edu.vn", "Giang vien Phap luat Dai cuong", UserRole.LECTURER),
                ("student@vietlaw.edu.vn", "Sinh vien On thi DUT", UserRole.STUDENT),
            ]
            for email, full_name, role in seed_users:
                exists = (
                    await session.execute(select(User).where(User.email == email))
                ).scalar_one_or_none()
                if exists is None:
                    session.add(
                        User(
                            email=email,
                            password_hash=hash_password(default_pw),
                            full_name=full_name,
                            role=role,
                            is_active=True,
                        )
                    )
                else:
                    exists.password_hash = hash_password(default_pw)
                    exists.full_name = full_name
                    exists.role = role
                    exists.is_active = True
            await session.commit()

        # 2. Seed legal documents, articles, and clauses
        async with session_factory() as session:
            repo = CorpusRepository(session)
            for doc_entry in statutes_data["documents"]:
                req = DocumentIngestRequest(
                    code=doc_entry["code"],
                    title=doc_entry["title"],
                    doc_type=doc_entry["doc_type"],
                    official_number=doc_entry["official_number"],
                    issuing_body=doc_entry["issuing_body"],
                    effective_from=date.fromisoformat(doc_entry["effective_from"]),
                    effective_to=(
                        date.fromisoformat(doc_entry["effective_to"])
                        if doc_entry.get("effective_to")
                        else None
                    ),
                    status=DocumentStatus(doc_entry["status"]),
                    superseded_by_code=doc_entry.get("superseded_by_code"),
                    articles=[
                        ArticleIngestInput(
                            article_number=int(art["article_number"]),
                            title=art["title"],
                            chapter_title=art.get("chapter_title", ""),
                            full_text=art["full_text"],
                        )
                        for art in doc_entry["articles"]
                    ],
                )
                _, a_cnt, c_cnt = await repo.upsert_document_with_articles(
                    payload=req,
                    embedder=embedder,
                )
                docs_count += 1
                articles_count += a_cnt
                clauses_count += c_cnt

        # 3. Seed curriculum units
        unit_texts = [
            (
                f"{normalize_nfc(u['chapter_title'])} "
                f"{normalize_nfc(u['section_title'])}\n{normalize_nfc(u['content'])}"
            )
            for u in curriculum_data["units"]
        ]
        unit_vectors = await embedder.embed_texts(unit_texts)
        async with session_factory() as session:
            await session.execute(delete(CurriculumUnit))
            for idx, unit in enumerate(curriculum_data["units"]):
                dual = build_dual_search_text(unit_texts[idx])
                session.add(
                    CurriculumUnit(
                        unit_code=normalize_nfc(unit["unit_code"]),
                        chapter_number=int(unit["chapter_number"]),
                        chapter_title=normalize_nfc(unit["chapter_title"]),
                        section_title=normalize_nfc(unit["section_title"]),
                        unit_type=normalize_nfc(unit["unit_type"]),
                        content=normalize_nfc(unit["content"]),
                        legal_basis=list(unit.get("legal_basis", [])),
                        norm_text=dual,
                        search_tsv=func.to_tsvector("simple", dual),
                        embedding=unit_vectors[idx],
                    )
                )
            await session.commit()

        return {
            "documents": docs_count,
            "articles": articles_count,
            "clauses": clauses_count,
            "curriculum_units": len(curriculum_data["units"]),
        }
    finally:
        await engine.dispose()


async def count_existing_documents() -> int:
    settings = get_settings()
    engine = build_async_engine(settings.database_url)
    session_factory = build_session_factory(engine)
    try:
        async with session_factory() as session:
            doc_count = (await session.execute(select(func.count(LegalDocument.id)))).scalar_one()
            return int(doc_count)
    finally:
        await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed VietLaw 2025-2026 legal corpus & RBAC users")
    parser.add_argument(
        "--if-empty",
        action="store_true",
        help="Skip seeding when legal_documents already contains rows.",
    )
    args = parser.parse_args()
    if args.if_empty:
        existing = asyncio.run(count_existing_documents())
        if existing > 0:
            print(f"SEED_SKIPPED: corpus already populated (documents={existing})")
            return
    stats = asyncio.run(seed_all())
    print(f"SEED_COMPLETE: {json.dumps(stats)}")


if __name__ == "__main__":
    main()
