"""Pydantic schemas for Legal Corpus, Clause Lookup, Temporal Warnings, and Hybrid Search."""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.core.validators import NoNullByte
from app.models.legal_corpus import DocumentStatus

NonBlankShort = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=32, pattern=r"\S"),
    NoNullByte,
]
NonBlankMedium = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=2, max_length=350, pattern=r"\S"),
    NoNullByte,
]
NonBlankLong = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=5, max_length=50000, pattern=r"\S"),
    NoNullByte,
]
NonBlankQuery = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=2, max_length=2000, pattern=r"\S"),
    NoNullByte,
]


class ClauseItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    clause_number: int | None
    point_letter: str | None
    clause_path: str
    content: str


class TemporalWarning(BaseModel):
    law_code: str
    status: DocumentStatus
    effective_from: date
    effective_to: date | None
    superseded_by_code: str | None
    message: str


class LegalDocumentSummary(BaseModel):
    id: UUID
    code: str
    title: str
    doc_type: str
    official_number: str
    issuing_body: str
    effective_from: date
    effective_to: date | None
    status: DocumentStatus
    superseded_by_code: str | None
    article_count: int


class LegalArticleSummary(BaseModel):
    id: UUID
    law_code: str
    law_title: str
    article_number: int
    article_code: str
    title: str
    chapter_title: str
    full_text: str
    status: DocumentStatus
    effective_from: date
    effective_to: date | None
    superseded_by_code: str | None


class LegalArticleDetailResponse(BaseModel):
    article: LegalArticleSummary
    clauses: list[ClauseItem]
    temporal_warning: TemporalWarning | None = None


class ArticleListResponse(BaseModel):
    items: list[LegalArticleSummary]
    total: int
    limit: int
    offset: int


class CorpusSearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: NonBlankQuery
    top_k: int = Field(default=6, ge=1, le=25)
    law_code: str | None = Field(default=None, max_length=32)
    include_superseded: bool = Field(default=False)
    as_of_date: date | None = Field(default=None)


class CorpusSearchHit(BaseModel):
    hit_level: str  # "clause" | "article"
    law_code: str
    law_title: str
    article_number: int
    article_code: str
    clause_path: str | None
    clause_number: int | None
    point_letter: str | None
    title: str
    snippet: str
    status: DocumentStatus
    effective_from: date
    effective_to: date | None
    superseded_by_code: str | None
    temporal_warning: TemporalWarning | None = None
    fts_score: float
    vector_score: float
    rrf_score: float
    match_sources: list[str]


class CorpusSearchResponse(BaseModel):
    query: str
    as_of_date: date | None
    include_superseded: bool
    embedding_backend: str
    total_found: int
    hits: list[CorpusSearchHit]


class ArticleIngestInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    article_number: int = Field(..., ge=1, le=2000)
    title: NonBlankMedium
    chapter_title: Annotated[str, Field(default="", max_length=300), NoNullByte] = ""
    full_text: NonBlankLong


class DocumentIngestRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: NonBlankShort
    title: NonBlankMedium
    doc_type: NonBlankShort
    official_number: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=2, max_length=120, pattern=r"\S"),
    ]
    issuing_body: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=2, max_length=150, pattern=r"\S"),
    ]
    effective_from: date
    effective_to: date | None = None
    status: DocumentStatus = DocumentStatus.ACTIVE
    superseded_by_code: str | None = Field(default=None, max_length=32)
    articles: list[ArticleIngestInput] = Field(..., min_length=1, max_length=500)


class DocumentIngestResponse(BaseModel):
    document_id: UUID
    code: str
    status: DocumentStatus
    articles_ingested: int
    clauses_generated: int
    source_sha256: str
    updated_at: datetime


class SupersedeDocumentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    superseded_by_code: NonBlankShort
    effective_to: date
