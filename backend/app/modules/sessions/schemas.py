"""Pydantic schemas for server-side study sessions, messages, and in-place regeneration."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Annotated, Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.core.validators import NoNullByte

NonBlankTitle = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=200, pattern=r"\S"),
    NoNullByte,
]
NonBlankPrompt = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=2, max_length=12000, pattern=r"\S"),
    NoNullByte,
]


class StudyMode(str, Enum):
    """Three pedagogical EdTech interaction modes."""

    EXAM_BAREM_SOLVER = "EXAM_BAREM_SOLVER"
    STUDENT_DRAFT_GRADER = "STUDENT_DRAFT_GRADER"
    FLEXIBLE_LEGAL_QA = "FLEXIBLE_LEGAL_QA"


class SessionCreateRequest(BaseModel):
    """Create a new server-owned study session."""

    model_config = ConfigDict(extra="forbid")

    title: NonBlankTitle | None = None
    study_mode: StudyMode = StudyMode.EXAM_BAREM_SOLVER


class SessionUpdateRequest(BaseModel):
    """Patch title (locks auto-overwrite), pin state, or active study mode."""

    model_config = ConfigDict(extra="forbid")

    title: NonBlankTitle | None = None
    is_pinned: bool | None = None
    study_mode: StudyMode | None = None


class RegenerateRequest(BaseModel):
    """Edit or re-run an existing conversation turn in place."""

    model_config = ConfigDict(extra="forbid")

    content: NonBlankPrompt | None = None
    study_mode: StudyMode | None = None
    archetype_mode: str = Field(default="AUTO", max_length=32)
    stream: bool = False
    enable_self_repair: bool = True


class StudyMessageItem(BaseModel):
    """Serialized conversation turn stored in PostgreSQL."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    turn_index: int
    role: str
    content: str
    reasoning_trace: str | None = None
    provenance: dict[str, Any] = Field(default_factory=dict)
    telemetry: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class SessionSummary(BaseModel):
    """Paginated study session summary."""

    id: UUID
    title: str
    is_title_locked: bool
    study_mode: str
    is_pinned: bool
    message_count: int
    created_at: datetime
    updated_at: datetime


class SessionListResponse(BaseModel):
    """Paginated list of user-owned study sessions."""

    items: list[SessionSummary]
    total: int
    limit: int
    offset: int


class SessionDetailResponse(BaseModel):
    """Full study session details including structured state and ordered message turns."""

    id: UUID
    title: str
    is_title_locked: bool
    study_mode: str
    is_pinned: bool
    structured_state: dict[str, Any] = Field(default_factory=dict)
    messages: list[StudyMessageItem] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime
