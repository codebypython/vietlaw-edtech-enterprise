"""Pydantic schemas for EdTech Curriculum Chapters and Search."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.core.validators import NoNullByte

NonBlankQuery = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=2, max_length=500, pattern=r"\S"),
    NoNullByte,
]


class CurriculumUnitItem(BaseModel):
    id: UUID
    unit_code: str
    chapter_number: int
    chapter_title: str
    section_title: str
    unit_type: str
    content: str
    legal_basis: list[str]


class CurriculumChapterSummary(BaseModel):
    chapter_number: int
    chapter_title: str
    units: list[CurriculumUnitItem]


class CurriculumChaptersResponse(BaseModel):
    total_units: int
    chapters: list[CurriculumChapterSummary]


class CurriculumSearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: NonBlankQuery
    chapter_number: int | None = Field(default=None, ge=1, le=20)
    top_k: int = Field(default=8, ge=1, le=30)


class CurriculumSearchHit(BaseModel):
    id: UUID
    unit_code: str
    chapter_number: int
    chapter_title: str
    section_title: str
    unit_type: str
    content: str
    legal_basis: list[str]
    rank_score: float


class CurriculumSearchResponse(BaseModel):
    query: str
    total_found: int
    hits: list[CurriculumSearchHit]
