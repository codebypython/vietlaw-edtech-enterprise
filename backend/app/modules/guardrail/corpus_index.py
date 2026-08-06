"""Lightweight in-memory citation index synced from PostgreSQL for <10ms guardrail audits."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import date

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.legal_corpus import DocumentStatus, LegalArticle, LegalClause, LegalDocument


@dataclass(frozen=True)
class IndexedDocument:
    code: str
    title: str
    status: DocumentStatus
    effective_from: date
    effective_to: date | None
    superseded_by_code: str | None


@dataclass(frozen=True)
class IndexedArticle:
    law_code: str
    article_number: int
    title: str
    clause_numbers: frozenset[int]
    point_paths: frozenset[tuple[int, str]]


class CorpusCitationIndex:
    """Thread/async-safe snapshot of Document -> Article -> Clause -> Point keys in PostgreSQL."""

    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._loaded = False
        self._docs: dict[str, IndexedDocument] = {}
        self._articles: dict[tuple[str, int], IndexedArticle] = {}

    @property
    def is_loaded(self) -> bool:
        return self._loaded

    def invalidate(self) -> None:
        """Mark snapshot stale so the next audit refreshes from PostgreSQL."""
        self._loaded = False

    async def ensure_loaded(self, db: AsyncSession) -> None:
        if self._loaded:
            return
        async with self._lock:
            if self._loaded:
                return
            await self._reload_locked(db)

    async def refresh(self, db: AsyncSession) -> None:
        async with self._lock:
            await self._reload_locked(db)

    async def _reload_locked(self, db: AsyncSession) -> None:
        doc_rows = (
            await db.execute(
                select(
                    LegalDocument.id,
                    LegalDocument.code,
                    LegalDocument.title,
                    LegalDocument.status,
                    LegalDocument.effective_from,
                    LegalDocument.effective_to,
                    LegalDocument.superseded_by_code,
                )
            )
        ).all()
        docs_by_id: dict[object, IndexedDocument] = {}
        docs_by_code: dict[str, IndexedDocument] = {}
        for row in doc_rows:
            item = IndexedDocument(
                code=row[1].upper(),
                title=row[2],
                status=row[3],
                effective_from=row[4],
                effective_to=row[5],
                superseded_by_code=row[6].upper() if row[6] else None,
            )
            docs_by_id[row[0]] = item
            docs_by_code[item.code] = item

        art_rows = (
            await db.execute(
                select(
                    LegalArticle.id,
                    LegalArticle.document_id,
                    LegalArticle.article_number,
                    LegalArticle.title,
                )
            )
        ).all()
        clause_rows = (
            await db.execute(
                select(
                    LegalClause.article_id,
                    LegalClause.clause_number,
                    LegalClause.point_letter,
                )
            )
        ).all()

        clause_nums_map: dict[object, set[int]] = {}
        point_map: dict[object, set[tuple[int, str]]] = {}
        for art_id, c_num, p_letter in clause_rows:
            if c_num is not None:
                clause_nums_map.setdefault(art_id, set()).add(int(c_num))
                if p_letter:
                    point_map.setdefault(art_id, set()).add((int(c_num), str(p_letter).lower()))

        articles_map: dict[tuple[str, int], IndexedArticle] = {}
        for art_id, doc_id, art_num, art_title in art_rows:
            doc = docs_by_id.get(doc_id)
            if doc is None:
                continue
            articles_map[(doc.code, int(art_num))] = IndexedArticle(
                law_code=doc.code,
                article_number=int(art_num),
                title=art_title,
                clause_numbers=frozenset(clause_nums_map.get(art_id, ())),
                point_paths=frozenset(point_map.get(art_id, ())),
            )

        self._docs = docs_by_code
        self._articles = articles_map
        self._loaded = True

    def get_document(self, law_code: str) -> IndexedDocument | None:
        return self._docs.get(law_code.upper())

    def get_article(self, law_code: str, article_number: int) -> IndexedArticle | None:
        return self._articles.get((law_code.upper(), article_number))
