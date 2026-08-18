"""Authenticated Corpus, Hybrid Search, and Admin Ingestion routers."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.rate_limit import rate_limit_by_user
from app.db.session import get_db_session
from app.models.legal_corpus import DocumentStatus
from app.models.user import User, UserRole
from app.modules.auth.dependencies import get_current_user, require_roles
from app.modules.corpus.embedding_provider import build_embedding_provider
from app.modules.corpus.repository import CorpusRepository
from app.modules.corpus.schemas import (
    ArticleListResponse,
    CorpusSearchRequest,
    CorpusSearchResponse,
    DocumentIngestRequest,
    DocumentIngestResponse,
    LegalArticleDetailResponse,
    LegalDocumentSummary,
    SupersedeDocumentRequest,
)
from app.modules.corpus.service import CorpusService

corpus_router = APIRouter(prefix="/api/v1/corpus", tags=["Legal Corpus"])
admin_corpus_router = APIRouter(prefix="/api/v1/admin/corpus", tags=["Admin Corpus"])


def _build_corpus_service(
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> CorpusService:
    citation_index = getattr(request.app.state, "citation_index", None)
    return CorpusService(
        repo=CorpusRepository(db),
        embedder=build_embedding_provider(settings),
        on_corpus_mutated=citation_index.invalidate if citation_index is not None else None,
    )


@corpus_router.get("/documents", response_model=list[LegalDocumentSummary])
async def list_documents(
    _: Annotated[User, Depends(get_current_user)],
    service: Annotated[CorpusService, Depends(_build_corpus_service)],
) -> list[LegalDocumentSummary]:
    return await service.list_documents()


@corpus_router.get("/articles", response_model=ArticleListResponse)
async def list_articles(
    _: Annotated[User, Depends(get_current_user)],
    service: Annotated[CorpusService, Depends(_build_corpus_service)],
    law_code: Annotated[str | None, Query(max_length=32)] = None,
    status_filter: Annotated[DocumentStatus | None, Query(alias="status")] = None,
    q: Annotated[str | None, Query(max_length=200)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ArticleListResponse:
    return await service.list_articles(
        law_code=law_code,
        status_filter=status_filter,
        query=q,
        limit=limit,
        offset=offset,
    )


@corpus_router.get("/lookup", response_model=LegalArticleDetailResponse)
async def lookup_article(
    _: Annotated[User, Depends(get_current_user)],
    service: Annotated[CorpusService, Depends(_build_corpus_service)],
    law_code: Annotated[str, Query(min_length=2, max_length=32)],
    article_number: Annotated[int, Query(ge=1, le=2000)],
) -> LegalArticleDetailResponse:
    return await service.lookup_article(
        law_code=law_code,
        article_number=article_number,
    )


@corpus_router.post(
    "/search",
    response_model=CorpusSearchResponse,
    dependencies=[Depends(rate_limit_by_user("corpus_search", lambda s: s.rate_limit_search_rpm))],
)
async def search_corpus(
    payload: CorpusSearchRequest,
    _: Annotated[User, Depends(get_current_user)],
    service: Annotated[CorpusService, Depends(_build_corpus_service)],
) -> CorpusSearchResponse:
    return await service.search(payload)


@admin_corpus_router.post(
    "/documents",
    response_model=DocumentIngestResponse,
    status_code=status.HTTP_201_CREATED,
)
async def ingest_document(
    payload: DocumentIngestRequest,
    _: Annotated[User, Depends(require_roles(UserRole.LECTURER, UserRole.ADMIN))],
    service: Annotated[CorpusService, Depends(_build_corpus_service)],
) -> DocumentIngestResponse:
    return await service.ingest_document(payload)


@admin_corpus_router.patch(
    "/documents/{code}/supersede",
    response_model=LegalDocumentSummary,
)
async def supersede_document(
    code: str,
    payload: SupersedeDocumentRequest,
    _: Annotated[User, Depends(require_roles(UserRole.LECTURER, UserRole.ADMIN))],
    service: Annotated[CorpusService, Depends(_build_corpus_service)],
) -> LegalDocumentSummary:
    doc = await service.supersede_document(
        code=code,
        superseded_by_code=payload.superseded_by_code,
        effective_to=payload.effective_to,
    )
    docs = await service.list_documents()
    for summary in docs:
        if summary.id == doc.id:
            return summary
    return LegalDocumentSummary(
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
        article_count=0,
    )
