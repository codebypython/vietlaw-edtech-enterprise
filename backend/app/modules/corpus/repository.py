"""Async PostgreSQL repository for Temporal Legal Corpus, Hybrid Search, and Ingestion."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import UTC, date, datetime

from sqlalchemy import and_, delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement

from app.db.errors import rethrow_as_persistence_error
from app.models.legal_corpus import (
    DocumentStatus,
    LegalArticle,
    LegalClause,
    LegalDocument,
)
from app.modules.corpus.clause_splitter import split_article_into_clauses
from app.modules.corpus.embedding_provider import EmbeddingProvider
from app.modules.corpus.schemas import DocumentIngestRequest
from app.modules.corpus.text_normalizer import (
    build_dual_search_text,
    escape_sql_like,
    fold_vietnamese_accents,
    normalize_nfc,
)

_SAFE_ALNUM_RE = re.compile(r"[a-z0-9]+")
_VI_STOPWORDS = frozenset(
    {
        "la",
        "va",
        "cua",
        "cho",
        "theo",
        "quy",
        "dinh",
        "ve",
        "tai",
        "trong",
        "khi",
        "neu",
        "thi",
        "co",
        "khong",
        "duoc",
        "bi",
        "nguoi",
        "nao",
        "nhu",
        "the",
        "bao",
        "nhieu",
        "nhung",
        "cac",
        "mot",
        "voi",
        "tu",
        "den",
        "hay",
        "hoac",
        "phai",
        "khac",
        "sau",
        "truoc",
    }
)


def _build_safe_or_tsquery(query: str) -> str:
    folded = fold_vietnamese_accents(query)
    tokens = [tok for tok in _SAFE_ALNUM_RE.findall(folded) if len(tok) >= 2]
    filtered = [tok for tok in tokens if tok not in _VI_STOPWORDS]
    chosen = filtered if filtered else tokens
    unique_tokens = list(dict.fromkeys(chosen))[:18]
    if not unique_tokens:
        return ""
    return " | ".join(unique_tokens)


@dataclass(frozen=True)
class RawHybridHit:
    hit_level: str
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
    fts_score: float
    vector_score: float
    rrf_score: float
    match_sources: list[str]


@dataclass
class _RrfBucket:
    hit_level: str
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
    fts_score: float = 0.0
    vector_score: float = 0.0
    rrf_score: float = 0.0
    match_sources: list[str] = field(default_factory=list)


class CorpusRepository:
    """PostgreSQL async repository for temporal legal corpus operations."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_documents(self) -> list[tuple[LegalDocument, int]]:
        stmt = (
            select(LegalDocument, func.count(LegalArticle.id))
            .outerjoin(LegalArticle, LegalArticle.document_id == LegalDocument.id)
            .group_by(LegalDocument.id)
            .order_by(LegalDocument.status.asc(), LegalDocument.code.asc())
        )
        rows = (await self._session.execute(stmt)).all()
        return [(row[0], int(row[1])) for row in rows]

    async def get_document_by_code(self, code: str) -> LegalDocument | None:
        normalized_code = normalize_nfc(code).upper()
        stmt = select(LegalDocument).where(LegalDocument.code == normalized_code)
        return (await self._session.execute(stmt)).scalar_one_or_none()

    async def list_articles(
        self,
        *,
        law_code: str | None,
        status_filter: DocumentStatus | None,
        query: str | None,
        limit: int,
        offset: int,
    ) -> tuple[list[tuple[LegalArticle, LegalDocument]], int]:
        conditions: list[ColumnElement[bool]] = []
        if law_code:
            conditions.append(LegalDocument.code == normalize_nfc(law_code).upper())
        if status_filter is not None:
            conditions.append(LegalDocument.status == status_filter)
        if query and query.strip():
            escaped = escape_sql_like(normalize_nfc(query.strip()))
            folded_escaped = escape_sql_like(fold_vietnamese_accents(query.strip()))
            pattern = f"%{escaped}%"
            folded_pattern = f"%{folded_escaped}%"
            conditions.append(
                or_(
                    LegalArticle.title.ilike(pattern, escape="\\"),
                    LegalArticle.full_text.ilike(pattern, escape="\\"),
                    LegalArticle.norm_text.ilike(folded_pattern, escape="\\"),
                )
            )

        base_stmt = select(LegalArticle, LegalDocument).join(
            LegalDocument, LegalArticle.document_id == LegalDocument.id
        )
        count_stmt = select(func.count(LegalArticle.id)).join(
            LegalDocument, LegalArticle.document_id == LegalDocument.id
        )
        if conditions:
            where_clause = and_(*conditions)
            base_stmt = base_stmt.where(where_clause)
            count_stmt = count_stmt.where(where_clause)

        total = int((await self._session.execute(count_stmt)).scalar_one())
        stmt = (
            base_stmt.order_by(LegalDocument.code.asc(), LegalArticle.article_number.asc())
            .limit(limit)
            .offset(offset)
        )
        rows = (await self._session.execute(stmt)).all()
        return [(row[0], row[1]) for row in rows], total

    async def lookup_article(
        self,
        *,
        law_code: str,
        article_number: int,
    ) -> tuple[LegalArticle, LegalDocument, list[LegalClause]] | None:
        normalized_code = normalize_nfc(law_code).upper()
        stmt = (
            select(LegalArticle, LegalDocument)
            .join(LegalDocument, LegalArticle.document_id == LegalDocument.id)
            .where(
                LegalDocument.code == normalized_code,
                LegalArticle.article_number == article_number,
            )
        )
        row = (await self._session.execute(stmt)).first()
        if row is None:
            return None
        article, document = row[0], row[1]
        clauses_stmt = (
            select(LegalClause)
            .where(LegalClause.article_id == article.id)
            .order_by(
                LegalClause.clause_number.asc().nullsfirst(),
                LegalClause.point_letter.asc().nullsfirst(),
            )
        )
        clauses = list((await self._session.execute(clauses_stmt)).scalars().all())
        return article, document, clauses

    def _temporal_conditions(
        self,
        *,
        law_code: str | None,
        include_superseded: bool,
        as_of_date: date | None,
    ) -> list[ColumnElement[bool]]:
        conditions: list[ColumnElement[bool]] = []
        if law_code:
            conditions.append(LegalDocument.code == normalize_nfc(law_code).upper())
        if as_of_date is not None:
            conditions.append(LegalDocument.effective_from <= as_of_date)
            conditions.append(
                or_(
                    LegalDocument.effective_to.is_(None),
                    LegalDocument.effective_to >= as_of_date,
                )
            )
        elif not include_superseded:
            conditions.append(LegalDocument.status == DocumentStatus.ACTIVE)
        return conditions

    async def hybrid_search_clauses_and_articles(
        self,
        *,
        query: str,
        query_vector: list[float],
        top_k: int,
        law_code: str | None,
        include_superseded: bool,
        as_of_date: date | None,
        exact_citations: list[tuple[str, int, int | None]],
    ) -> list[RawHybridHit]:
        temporal_conds = self._temporal_conditions(
            law_code=law_code,
            include_superseded=include_superseded,
            as_of_date=as_of_date,
        )
        candidate_limit = max(top_k * 4, 24)
        rrf_k = 60.0

        buckets: dict[str, _RrfBucket] = {}

        def _register_candidate(
            *,
            key: str,
            hit_level: str,
            doc: LegalDocument,
            art: LegalArticle,
            clause: LegalClause | None,
            source_name: str,
            rank_idx: int,
            fts_val: float = 0.0,
            vec_val: float = 0.0,
            weight: float = 1.0,
        ) -> None:
            entry = buckets.get(key)
            if entry is None:
                entry = _RrfBucket(
                    hit_level=hit_level,
                    law_code=doc.code,
                    law_title=doc.title,
                    article_number=art.article_number,
                    article_code=art.article_code,
                    clause_path=clause.clause_path if clause else None,
                    clause_number=clause.clause_number if clause else None,
                    point_letter=clause.point_letter if clause else None,
                    title=art.title,
                    snippet=clause.content if clause else art.full_text,
                    status=doc.status,
                    effective_from=doc.effective_from,
                    effective_to=doc.effective_to,
                    superseded_by_code=doc.superseded_by_code,
                )
                buckets[key] = entry
            entry.fts_score = max(entry.fts_score, fts_val)
            entry.vector_score = max(entry.vector_score, vec_val)
            entry.rrf_score += weight / (rrf_k + rank_idx)
            if source_name not in entry.match_sources:
                entry.match_sources.append(source_name)

        # 1. Exact citation retrieval (highest weight)
        for idx, (cit_law, cit_art, cit_clause) in enumerate(exact_citations, start=1):
            exact_conds = list(temporal_conds)
            exact_conds.append(LegalDocument.code == cit_law)
            exact_conds.append(LegalArticle.article_number == cit_art)
            if cit_clause is not None:
                stmt_c = (
                    select(LegalClause, LegalArticle, LegalDocument)
                    .join(LegalArticle, LegalClause.article_id == LegalArticle.id)
                    .join(LegalDocument, LegalArticle.document_id == LegalDocument.id)
                    .where(*exact_conds, LegalClause.clause_number == cit_clause)
                )
                for c_row in (await self._session.execute(stmt_c)).all():
                    _register_candidate(
                        key=c_row[0].clause_path,
                        hit_level="clause",
                        doc=c_row[2],
                        art=c_row[1],
                        clause=c_row[0],
                        source_name="exact_citation",
                        rank_idx=idx,
                        fts_val=1.0,
                        weight=3.0,
                    )
            else:
                stmt_a = (
                    select(LegalArticle, LegalDocument)
                    .join(LegalDocument, LegalArticle.document_id == LegalDocument.id)
                    .where(*exact_conds)
                )
                for a_row in (await self._session.execute(stmt_a)).all():
                    _register_candidate(
                        key=a_row[0].article_code,
                        hit_level="article",
                        doc=a_row[1],
                        art=a_row[0],
                        clause=None,
                        source_name="exact_citation",
                        rank_idx=idx,
                        fts_val=1.0,
                        weight=2.8,
                    )

        # 2. PostgreSQL GIN FTS on Clauses + Articles
        ts_expr = _build_safe_or_tsquery(query)
        if ts_expr:
            ts_q = func.to_tsquery("simple", ts_expr)
            clause_rank = func.ts_rank_cd(LegalClause.search_tsv, ts_q).label("fts_rank")
            stmt_fts_c = (
                select(LegalClause, LegalArticle, LegalDocument, clause_rank)
                .join(LegalArticle, LegalClause.article_id == LegalArticle.id)
                .join(LegalDocument, LegalArticle.document_id == LegalDocument.id)
                .where(*temporal_conds, LegalClause.search_tsv.op("@@")(ts_q))
                .order_by(clause_rank.desc())
                .limit(candidate_limit)
            )
            for idx, row in enumerate((await self._session.execute(stmt_fts_c)).all(), start=1):
                _register_candidate(
                    key=row[0].clause_path,
                    hit_level="clause",
                    doc=row[2],
                    art=row[1],
                    clause=row[0],
                    source_name="fts_clause",
                    rank_idx=idx,
                    fts_val=round(float(row[3] or 0.0), 6),
                    weight=1.2,
                )

            art_rank = func.ts_rank_cd(LegalArticle.search_tsv, ts_q).label("fts_rank")
            stmt_fts_a = (
                select(LegalArticle, LegalDocument, art_rank)
                .join(LegalDocument, LegalArticle.document_id == LegalDocument.id)
                .where(*temporal_conds, LegalArticle.search_tsv.op("@@")(ts_q))
                .order_by(art_rank.desc())
                .limit(candidate_limit)
            )
            for idx, row in enumerate((await self._session.execute(stmt_fts_a)).all(), start=1):
                _register_candidate(
                    key=row[0].article_code,
                    hit_level="article",
                    doc=row[1],
                    art=row[0],
                    clause=None,
                    source_name="fts_article",
                    rank_idx=idx,
                    fts_val=round(float(row[2] or 0.0), 6),
                    weight=1.0,
                )

        # 3. pgvector Cosine Similarity on Clauses + Articles
        clause_dist = LegalClause.embedding.cosine_distance(query_vector).label("vec_dist")
        stmt_vec_c = (
            select(LegalClause, LegalArticle, LegalDocument, clause_dist)
            .join(LegalArticle, LegalClause.article_id == LegalArticle.id)
            .join(LegalDocument, LegalArticle.document_id == LegalDocument.id)
            .where(*temporal_conds)
            .order_by(clause_dist.asc())
            .limit(candidate_limit)
        )
        for idx, row in enumerate((await self._session.execute(stmt_vec_c)).all(), start=1):
            sim = max(0.0, 1.0 - float(row[3] or 1.0))
            _register_candidate(
                key=row[0].clause_path,
                hit_level="clause",
                doc=row[2],
                art=row[1],
                clause=row[0],
                source_name="pgvector_clause",
                rank_idx=idx,
                vec_val=round(sim, 6),
                weight=1.0,
            )

        art_dist = LegalArticle.embedding.cosine_distance(query_vector).label("vec_dist")
        stmt_vec_a = (
            select(LegalArticle, LegalDocument, art_dist)
            .join(LegalDocument, LegalArticle.document_id == LegalDocument.id)
            .where(*temporal_conds)
            .order_by(art_dist.asc())
            .limit(candidate_limit)
        )
        for idx, row in enumerate((await self._session.execute(stmt_vec_a)).all(), start=1):
            sim = max(0.0, 1.0 - float(row[2] or 1.0))
            _register_candidate(
                key=row[0].article_code,
                hit_level="article",
                doc=row[1],
                art=row[0],
                clause=None,
                source_name="pgvector_article",
                rank_idx=idx,
                vec_val=round(sim, 6),
                weight=0.9,
            )

        ranked = sorted(buckets.values(), key=lambda item: item.rrf_score, reverse=True)[:top_k]

        return [
            RawHybridHit(
                hit_level=item.hit_level,
                law_code=item.law_code,
                law_title=item.law_title,
                article_number=item.article_number,
                article_code=item.article_code,
                clause_path=item.clause_path,
                clause_number=item.clause_number,
                point_letter=item.point_letter,
                title=item.title,
                snippet=item.snippet,
                status=item.status,
                effective_from=item.effective_from,
                effective_to=item.effective_to,
                superseded_by_code=item.superseded_by_code,
                fts_score=round(item.fts_score, 6),
                vector_score=round(item.vector_score, 6),
                rrf_score=round(item.rrf_score, 6),
                match_sources=item.match_sources,
            )
            for item in ranked
        ]

    async def upsert_document_with_articles(
        self,
        *,
        payload: DocumentIngestRequest,
        embedder: EmbeddingProvider,
    ) -> tuple[LegalDocument, int, int]:
        normalized_code = normalize_nfc(payload.code).upper()
        canonical_json = json.dumps(
            payload.model_dump(mode="json"),
            ensure_ascii=False,
            sort_keys=True,
        )
        source_sha = hashlib.sha256(canonical_json.encode("utf-8")).hexdigest()
        now = datetime.now(UTC)

        try:
            existing = await self.get_document_by_code(normalized_code)
            if existing is None:
                doc = LegalDocument(
                    code=normalized_code,
                    title=normalize_nfc(payload.title),
                    doc_type=normalize_nfc(payload.doc_type),
                    official_number=normalize_nfc(payload.official_number),
                    issuing_body=normalize_nfc(payload.issuing_body),
                    effective_from=payload.effective_from,
                    effective_to=payload.effective_to,
                    status=payload.status,
                    superseded_by_code=(
                        normalize_nfc(payload.superseded_by_code).upper()
                        if payload.superseded_by_code
                        else None
                    ),
                    source_sha256=source_sha,
                    created_at=now,
                    updated_at=now,
                )
                self._session.add(doc)
                await self._session.flush()
            else:
                doc = existing
                doc.title = normalize_nfc(payload.title)
                doc.doc_type = normalize_nfc(payload.doc_type)
                doc.official_number = normalize_nfc(payload.official_number)
                doc.issuing_body = normalize_nfc(payload.issuing_body)
                doc.effective_from = payload.effective_from
                doc.effective_to = payload.effective_to
                doc.status = payload.status
                doc.superseded_by_code = (
                    normalize_nfc(payload.superseded_by_code).upper()
                    if payload.superseded_by_code
                    else None
                )
                doc.source_sha256 = source_sha
                doc.updated_at = now
                await self._session.execute(
                    delete(LegalArticle).where(LegalArticle.document_id == doc.id)
                )
                await self._session.flush()

            article_texts = [
                f"{normalize_nfc(a.title)}\n{normalize_nfc(a.full_text)}" for a in payload.articles
            ]
            article_vectors = await embedder.embed_texts(article_texts)

            all_clauses: list[tuple[int, str, int | None, str | None, str, str]] = []
            for a_idx, art_in in enumerate(payload.articles):
                parsed_clauses = split_article_into_clauses(
                    law_code=normalized_code,
                    article_number=art_in.article_number,
                    article_title=normalize_nfc(art_in.title),
                    full_text=normalize_nfc(art_in.full_text),
                )
                for cl in parsed_clauses:
                    all_clauses.append(
                        (
                            a_idx,
                            cl.clause_path,
                            cl.clause_number,
                            cl.point_letter,
                            cl.content,
                            build_dual_search_text(cl.content),
                        )
                    )

            clause_vectors = await embedder.embed_texts([c[4] for c in all_clauses])

            article_objs: list[LegalArticle] = []
            for a_idx, art_in in enumerate(payload.articles):
                art_title = normalize_nfc(art_in.title)
                art_body = normalize_nfc(art_in.full_text)
                dual_art = build_dual_search_text(
                    f"{normalized_code} {doc.title} {art_title} {art_body}"
                )
                article_obj = LegalArticle(
                    document_id=doc.id,
                    chapter_title=normalize_nfc(art_in.chapter_title),
                    article_number=art_in.article_number,
                    article_code=f"{normalized_code}_D{art_in.article_number}",
                    title=art_title,
                    full_text=art_body,
                    norm_text=dual_art,
                    search_tsv=func.to_tsvector("simple", dual_art),
                    embedding=article_vectors[a_idx],
                )
                self._session.add(article_obj)
                article_objs.append(article_obj)

            await self._session.flush()

            for c_idx, (a_idx, c_path, c_num, pt_letter, c_content, c_dual) in enumerate(
                all_clauses
            ):
                clause_obj = LegalClause(
                    article_id=article_objs[a_idx].id,
                    clause_number=c_num,
                    point_letter=pt_letter,
                    clause_path=c_path,
                    content=c_content,
                    norm_text=c_dual,
                    search_tsv=func.to_tsvector("simple", c_dual),
                    embedding=clause_vectors[c_idx],
                )
                self._session.add(clause_obj)

            await self._session.commit()
            await self._session.refresh(doc)
            return doc, len(article_objs), len(all_clauses)
        except Exception as exc:
            await self._session.rollback()
            rethrow_as_persistence_error(
                exc,
                operation="upsert_document_with_articles",
                context={"code": normalized_code},
            )

    async def mark_document_superseded(
        self,
        *,
        code: str,
        superseded_by_code: str,
        effective_to: date,
    ) -> LegalDocument | None:
        doc = await self.get_document_by_code(code)
        if doc is None:
            return None
        doc.status = DocumentStatus.SUPERSEDED
        doc.superseded_by_code = normalize_nfc(superseded_by_code).upper()
        doc.effective_to = effective_to
        doc.updated_at = datetime.now(UTC)
        try:
            await self._session.commit()
            await self._session.refresh(doc)
            return doc
        except Exception as exc:
            await self._session.rollback()
            rethrow_as_persistence_error(
                exc,
                operation="mark_document_superseded",
                context={"code": doc.code, "superseded_by": doc.superseded_by_code},
            )

    async def delete_documents_by_codes(self, codes: list[str]) -> int:
        if not codes:
            return 0
        upper_codes = [c.strip().upper() for c in codes if c.strip()]
        stmt = delete(LegalDocument).where(LegalDocument.code.in_(upper_codes))
        res = await self._session.execute(stmt)
        await self._session.commit()
        return int(res.rowcount or 0)
