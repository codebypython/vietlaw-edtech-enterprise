"""Async PostgreSQL repository for Curriculum chapters and search."""

from __future__ import annotations

import re

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.legal_corpus import CurriculumUnit
from app.modules.corpus.text_normalizer import fold_vietnamese_accents

_SAFE_ALNUM_RE = re.compile(r"[a-z0-9]+")


def _safe_curriculum_tsquery(query: str) -> str:
    tokens = [t for t in _SAFE_ALNUM_RE.findall(fold_vietnamese_accents(query)) if len(t) >= 2]
    unique = list(dict.fromkeys(tokens))[:16]
    return " | ".join(unique)


class CurriculumRepository:
    """Encapsulated curriculum queries."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_all_units(self) -> list[CurriculumUnit]:
        stmt = select(CurriculumUnit).order_by(
            CurriculumUnit.chapter_number.asc(),
            CurriculumUnit.unit_type.asc(),
            CurriculumUnit.unit_code.asc(),
        )
        return list((await self._session.execute(stmt)).scalars().all())

    async def search_units(
        self,
        *,
        query: str,
        chapter_number: int | None,
        top_k: int,
    ) -> list[tuple[CurriculumUnit, float]]:
        ts_expr = _safe_curriculum_tsquery(query)
        if not ts_expr:
            return []
        ts_q = func.to_tsquery("simple", ts_expr)
        rank_col = func.ts_rank_cd(CurriculumUnit.search_tsv, ts_q).label("rank_score")
        stmt = select(CurriculumUnit, rank_col).where(CurriculumUnit.search_tsv.op("@@")(ts_q))
        if chapter_number is not None:
            stmt = stmt.where(CurriculumUnit.chapter_number == chapter_number)
        stmt = stmt.order_by(rank_col.desc()).limit(top_k)
        rows = (await self._session.execute(stmt)).all()
        return [(row[0], round(float(row[1] or 0.0), 6)) for row in rows]
