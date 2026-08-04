"""Corpus service: citation extraction, temporal warning assembly, and hybrid search."""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import date

from fastapi import HTTPException, status

from app.core.telemetry import start_span
from app.models.legal_corpus import DocumentStatus, LegalDocument
from app.modules.corpus.embedding_provider import EmbeddingProvider
from app.modules.corpus.repository import CorpusRepository
from app.modules.corpus.schemas import (
    ArticleListResponse,
    ClauseItem,
    CorpusSearchHit,
    CorpusSearchRequest,
    CorpusSearchResponse,
    DocumentIngestRequest,
    DocumentIngestResponse,
    LegalArticleDetailResponse,
    LegalArticleSummary,
    LegalDocumentSummary,
    TemporalWarning,
)
from app.modules.corpus.text_normalizer import fold_vietnamese_accents

_LAW_ALIASES: tuple[tuple[str, str], ...] = (
    ("bo luat dan su", "BLDS2015"),
    ("blds", "BLDS2015"),
    ("bo luat hinh su", "BLHS2015"),
    ("blhs", "BLHS2015"),
    ("bo luat to tung hinh su", "BLTTHS2015"),
    ("bltths", "BLTTHS2015"),
    ("bo luat lao dong", "BLLD2019"),
    ("blld", "BLLD2019"),
    ("hon nhan va gia dinh", "HNGD2014"),
    ("hngd", "HNGD2014"),
    ("hien phap", "HP2013"),
    ("xu ly vi pham hanh chinh", "XLVPHC2012"),
    ("xlvphc", "XLVPHC2012"),
    ("phong chong tham nhung", "PCTN2018"),
    ("pctn", "PCTN2018"),
    ("ban hanh van ban quy pham phap luat nam 2025", "VBQPPL2025"),
    ("ban hanh van ban quy pham phap luat 2025", "VBQPPL2025"),
    ("64/2025/qh15", "VBQPPL2025"),
    ("ban hanh van ban quy pham phap luat nam 2015", "VBQPPL2015"),
    ("ban hanh van ban quy pham phap luat 2015", "VBQPPL2015"),
    ("80/2015/qh13", "VBQPPL2015"),
    ("vbqppl", "VBQPPL2025"),
    ("282/2025/nd-cp", "ND2822025"),
    ("144/2021/nd-cp", "ND1442021"),
    ("168/2024/nd-cp", "ND1682024"),
    ("trat tu an toan giao thong", "TTATGTDB2024"),
    ("36/2024/qh15", "TTATGTDB2024"),
    ("to chuc toa an nhan dan", "TCTAND2024"),
    ("dat dai nam 2024", "LDD2024"),
    ("dat dai 2024", "LDD2024"),
    ("dat dai nam 2013", "LDD2013"),
    ("dat dai 2013", "LDD2013"),
    ("luat dat dai", "LDD2024"),
)

_CIT_RX = re.compile(
    r"(?:khoan\s+(\d{1,2})\s+)?dieu\s+(\d{1,4})(?:\s+([^\n.;,]{2,65}))?",
    flags=re.IGNORECASE,
)


def extract_query_citations(query: str) -> list[tuple[str, int, int | None]]:
    """Extract canonical (law_code, article_number, optional_clause_number) pairs from query."""
    folded = fold_vietnamese_accents(query)
    global_laws = [code for alias, code in _LAW_ALIASES if alias in folded]
    results: list[tuple[str, int, int | None]] = []
    seen: set[tuple[str, int, int | None]] = set()

    for match in _CIT_RX.finditer(folded):
        clause_num = int(match.group(1)) if match.group(1) else None
        art_num = int(match.group(2))
        tail = (match.group(3) or "").strip()
        matched_law: str | None = None
        for alias, code in _LAW_ALIASES:
            if alias in tail:
                matched_law = code
                break
        if matched_law is None and len(global_laws) == 1:
            matched_law = global_laws[0]
        if matched_law is not None:
            item = (matched_law, art_num, clause_num)
            if item not in seen:
                seen.add(item)
                results.append(item)
    return results


def build_temporal_warning(
    *,
    law_code: str,
    status_val: DocumentStatus,
    effective_from: date,
    effective_to: date | None,
    superseded_by_code: str | None,
) -> TemporalWarning | None:
    """Create explicit warning metadata if a cited statute is superseded or repealed."""
    if status_val == DocumentStatus.ACTIVE:
        return None
    if superseded_by_code:
        msg = (
            f"Văn bản {law_code} đã hết hiệu lực ({status_val.value})"
            f"{f' từ sau ngày {effective_to.isoformat()}' if effective_to else ''}. "
            f"Đã được thay thế bởi {superseded_by_code}."
        )
    else:
        msg = f"Văn bản {law_code} hiện ở trạng thái {status_val.value}."
    return TemporalWarning(
        law_code=law_code,
        status=status_val,
        effective_from=effective_from,
        effective_to=effective_to,
        superseded_by_code=superseded_by_code,
        message=msg,
    )


class CorpusService:
    """Business logic for temporal corpus reading, hybrid search, and runtime ingestion."""

    def __init__(
        self,
        *,
        repo: CorpusRepository,
        embedder: EmbeddingProvider,
        on_corpus_mutated: Callable[[], None] | None = None,
    ) -> None:
        self._repo = repo
        self._embedder = embedder
        self._on_corpus_mutated = on_corpus_mutated

    async def list_documents(self) -> list[LegalDocumentSummary]:
        rows = await self._repo.list_documents()
        return [
            LegalDocumentSummary(
                id=doc.id,
                code=doc.code,
                title=doc.title,
                doc_type=doc.doc_type,
                official_number=doc.official_number,
                issuing_body=doc.issuing_body,
                effective_from=doc.effective_from,
                effective_to=doc.effective_to,
                status=doc.status,
                superseded_by_code=doc.superseded_by_code,
                article_count=count,
            )
            for doc, count in rows
        ]

    async def list_articles(
        self,
        *,
        law_code: str | None,
        status_filter: DocumentStatus | None,
        query: str | None,
        limit: int,
        offset: int,
    ) -> ArticleListResponse:
        rows, total = await self._repo.list_articles(
            law_code=law_code,
            status_filter=status_filter,
            query=query,
            limit=limit,
            offset=offset,
        )
        items = [
            LegalArticleSummary(
                id=art.id,
                law_code=doc.code,
                law_title=doc.title,
                article_number=art.article_number,
                article_code=art.article_code,
                title=art.title,
                chapter_title=art.chapter_title,
                full_text=art.full_text,
                status=doc.status,
                effective_from=doc.effective_from,
                effective_to=doc.effective_to,
                superseded_by_code=doc.superseded_by_code,
            )
            for art, doc in rows
        ]
        return ArticleListResponse(items=items, total=total, limit=limit, offset=offset)

    async def lookup_article(
        self,
        *,
        law_code: str,
        article_number: int,
    ) -> LegalArticleDetailResponse:
        res = await self._repo.lookup_article(
            law_code=law_code,
            article_number=article_number,
        )
        if res is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={
                    "error_code": "ARTICLE_NOT_FOUND",
                    "message": f"Article {article_number} in {law_code.upper()} was not found.",
                },
            )
        art, doc, clauses = res
        warning = build_temporal_warning(
            law_code=doc.code,
            status_val=doc.status,
            effective_from=doc.effective_from,
            effective_to=doc.effective_to,
            superseded_by_code=doc.superseded_by_code,
        )
        return LegalArticleDetailResponse(
            article=LegalArticleSummary(
                id=art.id,
                law_code=doc.code,
                law_title=doc.title,
                article_number=art.article_number,
                article_code=art.article_code,
                title=art.title,
                chapter_title=art.chapter_title,
                full_text=art.full_text,
                status=doc.status,
                effective_from=doc.effective_from,
                effective_to=doc.effective_to,
                superseded_by_code=doc.superseded_by_code,
            ),
            clauses=[ClauseItem.model_validate(cl) for cl in clauses],
            temporal_warning=warning,
        )

    async def search(self, payload: CorpusSearchRequest) -> CorpusSearchResponse:
        with start_span(
            "corpus.hybrid_search",
            {
                "corpus.top_k": payload.top_k,
                "corpus.has_as_of_date": payload.as_of_date is not None,
                "corpus.include_superseded": payload.include_superseded,
                "corpus.query_len": len(payload.query),
            },
        ) as span:
            vectors = await self._embedder.embed_texts([payload.query])
            query_vector = vectors[0]
            exact_citations = extract_query_citations(payload.query)
            raw_hits = await self._repo.hybrid_search_clauses_and_articles(
                query=payload.query,
                query_vector=query_vector,
                top_k=payload.top_k,
                law_code=payload.law_code,
                include_superseded=payload.include_superseded,
                as_of_date=payload.as_of_date,
                exact_citations=exact_citations,
            )
            hits = [
                CorpusSearchHit(
                    hit_level=hit.hit_level,
                    law_code=hit.law_code,
                    law_title=hit.law_title,
                    article_number=hit.article_number,
                    article_code=hit.article_code,
                    clause_path=hit.clause_path,
                    clause_number=hit.clause_number,
                    point_letter=hit.point_letter,
                    title=hit.title,
                    snippet=hit.snippet,
                    status=hit.status,
                    effective_from=hit.effective_from,
                    effective_to=hit.effective_to,
                    superseded_by_code=hit.superseded_by_code,
                    temporal_warning=build_temporal_warning(
                        law_code=hit.law_code,
                        status_val=hit.status,
                        effective_from=hit.effective_from,
                        effective_to=hit.effective_to,
                        superseded_by_code=hit.superseded_by_code,
                    ),
                    fts_score=hit.fts_score,
                    vector_score=hit.vector_score,
                    rrf_score=hit.rrf_score,
                    match_sources=hit.match_sources,
                )
                for hit in raw_hits
            ]
            span.set_attribute("corpus.total_found", len(hits))
            span.set_attribute("corpus.embedding_backend", self._embedder.backend_name)
            return CorpusSearchResponse(
                query=payload.query,
                as_of_date=payload.as_of_date,
                include_superseded=payload.include_superseded,
                embedding_backend=self._embedder.backend_name,
                total_found=len(hits),
                hits=hits,
            )

    async def ingest_document(self, payload: DocumentIngestRequest) -> DocumentIngestResponse:
        doc, art_count, clause_count = await self._repo.upsert_document_with_articles(
            payload=payload,
            embedder=self._embedder,
        )
        if self._on_corpus_mutated is not None:
            self._on_corpus_mutated()
        return DocumentIngestResponse(
            document_id=doc.id,
            code=doc.code,
            status=doc.status,
            articles_ingested=art_count,
            clauses_generated=clause_count,
            source_sha256=doc.source_sha256,
            updated_at=doc.updated_at,
        )

    async def supersede_document(
        self,
        *,
        code: str,
        superseded_by_code: str,
        effective_to: date,
    ) -> LegalDocument:
        doc = await self._repo.mark_document_superseded(
            code=code,
            superseded_by_code=superseded_by_code,
            effective_to=effective_to,
        )
        if doc is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={
                    "error_code": "DOCUMENT_NOT_FOUND",
                    "message": f"Legal document '{code.upper()}' was not found.",
                },
            )
        if self._on_corpus_mutated is not None:
            self._on_corpus_mutated()
        return doc
