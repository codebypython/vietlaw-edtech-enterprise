"""Initial EdTech enterprise schema (PostgreSQL pgvector + tsvector + RBAC + temporal corpus).

Revision ID: 0001_initial_edtech_core
Revises:
Create Date: 2026-11-25 13:10:00
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects import postgresql

revision: str = "0001_initial_edtech_core"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

EMBEDDING_DIM = 384


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector;")
    op.execute("CREATE EXTENSION IF NOT EXISTS unaccent;")
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm;")
    op.execute("CREATE EXTENSION IF NOT EXISTS pgcrypto;")

    user_role_enum = postgresql.ENUM(
        "STUDENT", "LECTURER", "ADMIN", name="user_role_enum", create_type=False
    )
    document_status_enum = postgresql.ENUM(
        "ACTIVE", "SUPERSEDED", "REPEALED", name="document_status_enum", create_type=False
    )
    user_role_enum.create(op.get_bind(), checkfirst=True)
    document_status_enum.create(op.get_bind(), checkfirst=True)

    op.create_table(
        "users",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column("password_hash", sa.String(length=255), nullable=False),
        sa.Column("full_name", sa.String(length=150), nullable=False),
        sa.Column("role", user_role_enum, nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("email", name="uq_users_email"),
    )

    op.create_table(
        "legal_documents",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("code", sa.String(length=32), nullable=False),
        sa.Column("title", sa.String(length=300), nullable=False),
        sa.Column("doc_type", sa.String(length=48), nullable=False),
        sa.Column("official_number", sa.String(length=120), nullable=False),
        sa.Column("issuing_body", sa.String(length=150), nullable=False),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("effective_to", sa.Date(), nullable=True),
        sa.Column("status", document_status_enum, nullable=False),
        sa.Column("superseded_by_code", sa.String(length=32), nullable=True),
        sa.Column("source_sha256", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("code", name="uq_legal_documents_code"),
    )

    op.create_table(
        "legal_articles",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "document_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("legal_documents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("chapter_title", sa.String(length=300), nullable=False, server_default=""),
        sa.Column("article_number", sa.Integer(), nullable=False),
        sa.Column("article_code", sa.String(length=48), nullable=False),
        sa.Column("title", sa.String(length=350), nullable=False),
        sa.Column("full_text", sa.Text(), nullable=False),
        sa.Column("norm_text", sa.Text(), nullable=False),
        sa.Column("search_tsv", postgresql.TSVECTOR(), nullable=False),
        sa.Column("embedding", Vector(EMBEDDING_DIM), nullable=False),
        sa.UniqueConstraint("document_id", "article_number", name="uq_legal_articles_doc_num"),
    )
    op.create_index(
        "ix_legal_articles_tsv",
        "legal_articles",
        ["search_tsv"],
        postgresql_using="gin",
    )
    op.create_index(
        "ix_legal_articles_embedding_hnsw",
        "legal_articles",
        ["embedding"],
        postgresql_using="hnsw",
        postgresql_with={"m": 16, "ef_construction": 64},
        postgresql_ops={"embedding": "vector_cosine_ops"},
    )

    op.create_table(
        "legal_clauses",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "article_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("legal_articles.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("clause_number", sa.Integer(), nullable=True),
        sa.Column("point_letter", sa.String(length=8), nullable=True),
        sa.Column("clause_path", sa.String(length=64), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("norm_text", sa.Text(), nullable=False),
        sa.Column("search_tsv", postgresql.TSVECTOR(), nullable=False),
        sa.Column("embedding", Vector(EMBEDDING_DIM), nullable=False),
        sa.UniqueConstraint("clause_path", name="uq_legal_clauses_path"),
    )
    op.create_index(
        "idx_legal_clauses_article_order",
        "legal_clauses",
        ["article_id", "clause_number", "point_letter"],
    )
    op.create_index(
        "ix_legal_clauses_tsv",
        "legal_clauses",
        ["search_tsv"],
        postgresql_using="gin",
    )
    op.create_index(
        "ix_legal_clauses_embedding_hnsw",
        "legal_clauses",
        ["embedding"],
        postgresql_using="hnsw",
        postgresql_with={"m": 16, "ef_construction": 64},
        postgresql_ops={"embedding": "vector_cosine_ops"},
    )

    op.create_table(
        "curriculum_units",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("unit_code", sa.String(length=80), nullable=False),
        sa.Column("chapter_number", sa.Integer(), nullable=False),
        sa.Column("chapter_title", sa.String(length=300), nullable=False),
        sa.Column("section_title", sa.String(length=350), nullable=False),
        sa.Column("unit_type", sa.String(length=24), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("legal_basis", postgresql.JSONB(), nullable=False),
        sa.Column("norm_text", sa.Text(), nullable=False),
        sa.Column("search_tsv", postgresql.TSVECTOR(), nullable=False),
        sa.Column("embedding", Vector(EMBEDDING_DIM), nullable=False),
        sa.UniqueConstraint("unit_code", name="uq_curriculum_units_code"),
    )
    op.create_index(
        "idx_curriculum_units_chapter_type",
        "curriculum_units",
        ["chapter_number", "unit_type"],
    )
    op.create_index(
        "ix_curriculum_units_tsv",
        "curriculum_units",
        ["search_tsv"],
        postgresql_using="gin",
    )

    op.create_table(
        "study_sessions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column(
            "study_mode",
            sa.String(length=32),
            nullable=False,
            server_default="EXAM_BAREM_SOLVER",
        ),
        sa.Column("is_pinned", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("structured_state", postgresql.JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "idx_study_sessions_user_updated",
        "study_sessions",
        ["user_id", "updated_at"],
    )

    op.create_table(
        "study_messages",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "session_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("study_sessions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("turn_index", sa.Integer(), nullable=False),
        sa.Column("role", sa.String(length=16), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("reasoning_trace", sa.Text(), nullable=True),
        sa.Column("provenance", postgresql.JSONB(), nullable=False),
        sa.Column("telemetry", postgresql.JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "idx_study_messages_session_order",
        "study_messages",
        ["session_id", "turn_index"],
    )


def downgrade() -> None:
    op.drop_index("idx_study_messages_session_order", table_name="study_messages")
    op.drop_table("study_messages")
    op.drop_index("idx_study_sessions_user_updated", table_name="study_sessions")
    op.drop_table("study_sessions")
    op.drop_index("ix_curriculum_units_tsv", table_name="curriculum_units")
    op.drop_index("idx_curriculum_units_chapter_type", table_name="curriculum_units")
    op.drop_table("curriculum_units")
    op.drop_index("ix_legal_clauses_embedding_hnsw", table_name="legal_clauses")
    op.drop_index("ix_legal_clauses_tsv", table_name="legal_clauses")
    op.drop_index("idx_legal_clauses_article_order", table_name="legal_clauses")
    op.drop_table("legal_clauses")
    op.drop_index("ix_legal_articles_embedding_hnsw", table_name="legal_articles")
    op.drop_index("ix_legal_articles_tsv", table_name="legal_articles")
    op.drop_table("legal_articles")
    op.drop_table("legal_documents")
    op.drop_table("users")
    op.execute("DROP TYPE IF EXISTS document_status_enum;")
    op.execute("DROP TYPE IF EXISTS user_role_enum;")
