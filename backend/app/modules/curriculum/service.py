"""Curriculum service assembling consistent chapter and search DTOs."""

from __future__ import annotations

from collections import defaultdict

from app.modules.curriculum.repository import CurriculumRepository
from app.modules.curriculum.schemas import (
    CurriculumChaptersResponse,
    CurriculumChapterSummary,
    CurriculumSearchHit,
    CurriculumSearchRequest,
    CurriculumSearchResponse,
    CurriculumUnitItem,
)


class CurriculumService:
    """Provides structured curriculum navigation and search."""

    def __init__(self, repo: CurriculumRepository) -> None:
        self._repo = repo

    async def list_chapters(self) -> CurriculumChaptersResponse:
        units = await self._repo.list_all_units()
        grouped: dict[int, list[CurriculumUnitItem]] = defaultdict(list)
        titles: dict[int, str] = {}
        for unit in units:
            titles[unit.chapter_number] = unit.chapter_title
            grouped[unit.chapter_number].append(
                CurriculumUnitItem(
                    id=unit.id,
                    unit_code=unit.unit_code,
                    chapter_number=unit.chapter_number,
                    chapter_title=unit.chapter_title,
                    section_title=unit.section_title,
                    unit_type=unit.unit_type,
                    content=unit.content,
                    legal_basis=list(unit.legal_basis or []),
                )
            )
        chapters = [
            CurriculumChapterSummary(
                chapter_number=ch_num,
                chapter_title=titles[ch_num],
                units=grouped[ch_num],
            )
            for ch_num in sorted(grouped.keys())
        ]
        return CurriculumChaptersResponse(total_units=len(units), chapters=chapters)

    async def search(self, payload: CurriculumSearchRequest) -> CurriculumSearchResponse:
        rows = await self._repo.search_units(
            query=payload.query,
            chapter_number=payload.chapter_number,
            top_k=payload.top_k,
        )
        hits = [
            CurriculumSearchHit(
                id=unit.id,
                unit_code=unit.unit_code,
                chapter_number=unit.chapter_number,
                chapter_title=unit.chapter_title,
                section_title=unit.section_title,
                unit_type=unit.unit_type,
                content=unit.content,
                legal_basis=list(unit.legal_basis or []),
                rank_score=score,
            )
            for unit, score in rows
        ]
        return CurriculumSearchResponse(
            query=payload.query,
            total_found=len(hits),
            hits=hits,
        )
