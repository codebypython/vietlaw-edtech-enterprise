"""Pydantic schemas for 3 pedagogical modes, SSE chat, draft grading, and exam extraction."""

from __future__ import annotations

from datetime import date
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.core.validators import NoNullByte
from app.modules.guardrail.schemas import GuardrailAuditResult
from app.modules.sessions.schemas import NonBlankPrompt, StudyMode
from app.modules.study.mode_router import ExamArchetype


class StudyChatRequest(BaseModel):
    """Unified request for POST /api/v1/study/chat (JSON or SSE stream)."""

    model_config = ConfigDict(extra="forbid")

    session_id: UUID | None = None
    query: NonBlankPrompt
    study_mode: StudyMode = StudyMode.EXAM_BAREM_SOLVER
    archetype_mode: str = Field(default="AUTO", max_length=32)
    stream: bool = False
    enable_self_repair: bool = True
    as_of_date: date | None = None


class StudyChatResponse(BaseModel):
    """Non-streaming response for POST /api/v1/study/chat and in-place regenerate."""

    session_id: UUID
    turn_index: int
    study_mode: StudyMode
    archetype_mode: ExamArchetype
    title: str
    answer: str
    reasoning_trace: str = ""
    provenance: dict[str, Any] = Field(default_factory=dict)
    symbolic_anchor: dict[str, Any] | None = None
    citation_audit: GuardrailAuditResult
    telemetry: dict[str, Any] = Field(default_factory=dict)
    was_repaired: bool = False


class StudyGradeRequest(BaseModel):
    """Request for STUDENT_DRAFT_GRADER mode (POST /api/v1/study/grade)."""

    model_config = ConfigDict(extra="forbid")

    question: NonBlankPrompt
    student_draft: NonBlankPrompt
    rubric_hint: (
        Annotated[str, Field(max_length=2000), NoNullByte] | None
    ) = None
    session_id: UUID | None = None
    archetype_mode: Annotated[str, Field(default="AUTO", max_length=32), NoNullByte] = "AUTO"
    stream: bool = False


class RubricCriterionScore(BaseModel):
    """Single grading rubric item scored against DUT Barem or statutory rules."""

    criterion: str
    max_points: float
    awarded_points: float
    status: Literal["PASS", "PARTIAL", "MISSING", "ERROR"]
    comment: str


class StudyGradeResponse(BaseModel):
    """Structured evaluation returned by STUDENT_DRAFT_GRADER."""

    submission_id: UUID
    archetype_mode: ExamArchetype
    total_score: float
    max_score: float = 10.0
    criteria: list[RubricCriterionScore]
    errors_detected: list[str] = Field(default_factory=list)
    missing_elements: list[str] = Field(default_factory=list)
    suggestions: list[str] = Field(default_factory=list)
    citation_audit: GuardrailAuditResult
    feedback_markdown: str
    telemetry: dict[str, Any] = Field(default_factory=dict)


class ExtractedQuestionItem(BaseModel):
    """Single extracted exam question preserving shared case context."""

    index: int
    section_title: str | None = None
    question_text: str
    full_prompt: str
    detected_archetype: ExamArchetype


class DocumentExtractResponse(BaseModel):
    """Response from POST /api/v1/study/extract-document."""

    filename: str
    file_type: Literal["txt", "md", "docx", "pdf"]
    byte_size: int
    total_characters: int
    normalized_text: str
    shared_context: str | None = None
    questions_count: int
    questions: list[ExtractedQuestionItem]
