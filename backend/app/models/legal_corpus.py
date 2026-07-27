"""Temporal and hierarchical Vietnamese legal corpus ORM models (Document -> Article -> Clause)."""

from __future__ import annotations

from datetime import UTC, date, datetime
from enum import Enum
from typing import Any
from uuid import UUID, uuid4

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import ENUM as PG_ENUM
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

EMBEDDING_DIM = 384


class DocumentStatus(str, Enum):
    """Temporal validity status of a legal normative document."""

    ACTIVE = "ACTIVE"
    SUPERSEDED = "SUPERSEDED"
    REPEALED = "REPEALED"


class LegalDocument(Base):
    """Top-level statutory act, code, decree, or circular with temporal bounds."""

    __tablename__ = "legal_documents"
    __table_args__ = (UniqueConstraint("code", name="uq_legal_documents_code"),)

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    code: Mapped[str] = mapped_column(String(32), nullable=False)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    doc_type: Mapped[str] = mapped_column(String(48), nullable=False)
    official_number: Mapped[str] = mapped_column(String(120), nullable=False)
    issuing_body: Mapped[str] = mapped_column(String(150), nullable=False)
    effective_from: Mapped[date] = mapped_column(Date, nullable=False)
    effective_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    status: Mapped[DocumentStatus] = mapped_column(
        PG_ENUM(DocumentStatus, name="document_status_enum", create_type=False),
        nullable=False,
        default=DocumentStatus.ACTIVE,
    )
    superseded_by_code: Mapped[str | None] = mapped_column(String(32), nullable=True)
    source_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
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

    articles: Mapped[list[LegalArticle]] = relationship(
        back_populates="document",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class LegalArticle(Base):
    """Individual statutory Article (Dieu) belonging to a LegalDocument."""

    __tablename__ = "legal_articles"
    __table_args__ = (
        UniqueConstraint("document_id", "article_number", name="uq_legal_articles_doc_num"),
        Index("ix_legal_articles_tsv", "search_tsv", postgresql_using="gin"),
        Index(
            "ix_legal_articles_embedding_hnsw",
            "embedding",
            postgresql_using="hnsw",
            postgresql_with={"m": 16, "ef_construction": 64},
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    document_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("legal_documents.id", ondelete="CASCADE"),
        nullable=False,
    )
    chapter_title: Mapped[str] = mapped_column(String(300), nullable=False, default="")
    article_number: Mapped[int] = mapped_column(Integer, nullable=False)
    article_code: Mapped[str] = mapped_column(String(48), nullable=False)
    title: Mapped[str] = mapped_column(String(350), nullable=False)
    full_text: Mapped[str] = mapped_column(Text, nullable=False)
    norm_text: Mapped[str] = mapped_column(Text, nullable=False)
    search_tsv: Mapped[Any] = mapped_column(TSVECTOR, nullable=False)
    embedding: Mapped[Any] = mapped_column(Vector(EMBEDDING_DIM), nullable=False)

    document: Mapped[LegalDocument] = relationship(back_populates="articles")
    clauses: Mapped[list[LegalClause]] = relationship(
        back_populates="article",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class LegalClause(Base):
    """Fine-grained Clause (Khoan) / Point (Diem) under a LegalArticle."""

    __tablename__ = "legal_clauses"
    __table_args__ = (
        UniqueConstraint("clause_path", name="uq_legal_clauses_path"),
        Index("idx_legal_clauses_article_order", "article_id", "clause_number", "point_letter"),
        Index("ix_legal_clauses_tsv", "search_tsv", postgresql_using="gin"),
        Index(
            "ix_legal_clauses_embedding_hnsw",
            "embedding",
            postgresql_using="hnsw",
            postgresql_with={"m": 16, "ef_construction": 64},
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    article_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("legal_articles.id", ondelete="CASCADE"),
        nullable=False,
    )
    clause_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    point_letter: Mapped[str | None] = mapped_column(String(8), nullable=True)
    clause_path: Mapped[str] = mapped_column(String(64), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    norm_text: Mapped[str] = mapped_column(Text, nullable=False)
    search_tsv: Mapped[Any] = mapped_column(TSVECTOR, nullable=False)
    embedding: Mapped[Any] = mapped_column(Vector(EMBEDDING_DIM), nullable=False)

    article: Mapped[LegalArticle] = relationship(back_populates="clauses")


class CurriculumUnit(Base):
    """Structured EdTech textbook unit (theory, principle, barem rubric)."""

    __tablename__ = "curriculum_units"
    __table_args__ = (
        UniqueConstraint("unit_code", name="uq_curriculum_units_code"),
        Index("idx_curriculum_units_chapter_type", "chapter_number", "unit_type"),
        Index("ix_curriculum_units_tsv", "search_tsv", postgresql_using="gin"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    unit_code: Mapped[str] = mapped_column(String(80), nullable=False)
    chapter_number: Mapped[int] = mapped_column(Integer, nullable=False)
    chapter_title: Mapped[str] = mapped_column(String(300), nullable=False)
    section_title: Mapped[str] = mapped_column(String(350), nullable=False)
    unit_type: Mapped[str] = mapped_column(String(24), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    legal_basis: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    norm_text: Mapped[str] = mapped_column(Text, nullable=False)
    search_tsv: Mapped[Any] = mapped_column(TSVECTOR, nullable=False)
    embedding: Mapped[Any] = mapped_column(Vector(EMBEDDING_DIM), nullable=False)
