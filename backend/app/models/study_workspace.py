"""Server-side study session, message, and student draft submission ORM models."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class StudySession(Base):
    """User-owned multi-turn legal study workspace session."""

    __tablename__ = "study_sessions"
    __table_args__ = (
        Index("idx_study_sessions_user_updated", "user_id", "updated_at"),
        Index("idx_study_sessions_user_pinned_updated", "user_id", "is_pinned", "updated_at"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    is_title_locked: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    study_mode: Mapped[str] = mapped_column(String(32), nullable=False, default="EXAM_BAREM_SOLVER")
    is_pinned: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    structured_state: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(UTC),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(UTC),
        onupdate=lambda: datetime.now(UTC),
    )

    messages: Mapped[list[StudyMessage]] = relationship(
        back_populates="session",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    submissions: Mapped[list[StudentSubmission]] = relationship(
        back_populates="session",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class StudyMessage(Base):
    """Individual conversation turn stored with provenance and telemetry snapshots."""

    __tablename__ = "study_messages"
    __table_args__ = (
        UniqueConstraint("session_id", "turn_index", name="uq_study_messages_session_turn"),
        Index("idx_study_messages_session_order", "session_id", "turn_index"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    session_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("study_sessions.id", ondelete="CASCADE"),
        nullable=False,
    )
    turn_index: Mapped[int] = mapped_column(Integer, nullable=False)
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    reasoning_trace: Mapped[str | None] = mapped_column(Text, nullable=True)
    provenance: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    telemetry: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(UTC),
    )

    session: Mapped[StudySession] = relationship(back_populates="messages")


class StudentSubmission(Base):
    """Persisted student draft grading evaluation with rubric breakdown and citation audit."""

    __tablename__ = "student_submissions"
    __table_args__ = (Index("idx_student_submissions_user_created", "user_id", "created_at"),)

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    session_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("study_sessions.id", ondelete="CASCADE"),
        nullable=True,
    )
    question_text: Mapped[str] = mapped_column(Text, nullable=False)
    student_draft: Mapped[str] = mapped_column(Text, nullable=False)
    rubric_hint: Mapped[str | None] = mapped_column(Text, nullable=True)
    archetype_code: Mapped[str] = mapped_column(String(32), nullable=False)
    total_score: Mapped[float] = mapped_column(Float, nullable=False)
    rubric_breakdown: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    citation_audit: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    feedback_markdown: Mapped[str] = mapped_column(Text, nullable=False)
    telemetry: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(UTC),
    )

    session: Mapped[StudySession | None] = relationship(back_populates="submissions")
