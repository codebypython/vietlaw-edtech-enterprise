"""Pydantic schemas for hierarchical citation verification and guardrail audit responses."""

from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, Field

from app.modules.corpus.schemas import TemporalWarning


class CitationVerificationStatus(str, Enum):
    """Canonical verification classification for each extracted statutory citation."""

    VERIFIED_ACTIVE = "VERIFIED_ACTIVE"
    WARN_SUPERSEDED = "WARN_SUPERSEDED"
    UNVERIFIED_CLAUSE = "UNVERIFIED_CLAUSE"
    UNVERIFIED_ARTICLE = "UNVERIFIED_ARTICLE"
    EXTERNAL_STATUTE = "EXTERNAL_STATUTE"


class AuditedCitation(BaseModel):
    """Structured citation verification entry consumed by SSE and Wave 3 Frontend."""

    raw_mention: str
    law_code: str | None = None
    article_number: int | None = None
    clause_number: int | None = None
    point_letter: str | None = None
    clause_path: str | None = None
    status: CitationVerificationStatus
    superseded_by_code: str | None = None
    temporal_warning: TemporalWarning | None = None
    detail: str


class GuardrailAuditResult(BaseModel):
    """Full sub-10ms guardrail audit report across citations, CJK leaks, and symbolic anchors."""

    total_citations: int
    verified_active_count: int
    warn_superseded_count: int
    unverified_clause_count: int
    unverified_article_count: int
    external_statute_count: int
    precision: float
    has_cjk_leak: bool
    cjk_snippets: list[str] = Field(default_factory=list)
    anchor_consistent: bool
    anchor_discrepancies: list[str] = Field(default_factory=list)
    severe_violation: bool
    latency_ms: float
    citations: list[AuditedCitation] = Field(default_factory=list)
    verified_citations: list[str] = Field(default_factory=list)
    unverified_citations: list[str] = Field(default_factory=list)
    superseded_warnings: list[str] = Field(default_factory=list)
