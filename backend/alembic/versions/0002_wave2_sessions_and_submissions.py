"""Wave 2 schema additions: title lock, pinned/order indexes, message uniqueness, and student_submissions.

Revision ID: 0002_wave2_sessions_submissions
Revises: 0001_initial_edtech_core
Create Date: 2026-11-25 14:00:00
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0002_wave2_sessions_submissions"
down_revision: Union[str, None] = "0001_initial_edtech_core"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "study_sessions",
        sa.Column(
            "is_title_locked",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )
    op.create_index(
        "idx_study_sessions_user_pinned_updated",
        "study_sessions",
        ["user_id", "is_pinned", "updated_at"],
    )
    op.create_unique_constraint(
        "uq_study_messages_session_turn",
        "study_messages",
        ["session_id", "turn_index"],
    )

    op.create_table(
        "student_submissions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "session_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("study_sessions.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("question_text", sa.Text(), nullable=False),
        sa.Column("student_draft", sa.Text(), nullable=False),
        sa.Column("rubric_hint", sa.Text(), nullable=True),
        sa.Column("archetype_code", sa.String(length=32), nullable=False),
        sa.Column("total_score", sa.Float(), nullable=False),
        sa.Column("rubric_breakdown", postgresql.JSONB(), nullable=False),
        sa.Column("citation_audit", postgresql.JSONB(), nullable=False),
        sa.Column("feedback_markdown", sa.Text(), nullable=False),
        sa.Column("telemetry", postgresql.JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "idx_student_submissions_user_created",
        "student_submissions",
        ["user_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index("idx_student_submissions_user_created", table_name="student_submissions")
    op.drop_table("student_submissions")
    op.drop_constraint("uq_study_messages_session_turn", "study_messages", type_="unique")
    op.drop_index("idx_study_sessions_user_pinned_updated", table_name="study_sessions")
    op.drop_column("study_sessions", "is_title_locked")
