"""Authenticated Server-Side Sessions CRUD and In-Place Turn Regeneration router."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response, status
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.rate_limit import rate_limit_by_user
from app.db.session import get_db_session
from app.models.user import User
from app.modules.auth.dependencies import get_current_user
from app.modules.guardrail.corpus_index import CorpusCitationIndex
from app.modules.llm_gateway.gateway import LLMGateway
from app.modules.sessions.repository import SessionRepository
from app.modules.sessions.schemas import (
    RegenerateRequest,
    SessionCreateRequest,
    SessionDetailResponse,
    SessionListResponse,
    SessionSummary,
    SessionUpdateRequest,
    StudyMessageItem,
)
from app.modules.study.schemas import StudyChatResponse
from app.modules.study.service import StudyService

sessions_router = APIRouter(prefix="/api/v1/sessions", tags=["Study Sessions"])


def _get_session_repo(
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> SessionRepository:
    return SessionRepository(db)


def _get_study_service(
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> StudyService:
    gateway: LLMGateway = request.app.state.llm_gateway
    index: CorpusCitationIndex = request.app.state.citation_index
    return StudyService(
        db=db,
        session_factory=request.app.state.db_session_factory,
        settings=settings,
        gateway=gateway,
        citation_index=index,
        telemetry=getattr(request.app.state, "telemetry", None),
    )


@sessions_router.get("", response_model=SessionListResponse)
async def list_sessions(
    current_user: Annotated[User, Depends(get_current_user)],
    repo: Annotated[SessionRepository, Depends(_get_session_repo)],
    q: Annotated[str | None, Query(max_length=200)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> SessionListResponse:
    rows, total = await repo.list_sessions(
        user_id=current_user.id,
        q=q,
        limit=limit,
        offset=offset,
    )
    items = [
        SessionSummary(
            id=sess.id,
            title=sess.title,
            is_title_locked=sess.is_title_locked,
            study_mode=sess.study_mode,
            is_pinned=sess.is_pinned,
            message_count=count,
            created_at=sess.created_at,
            updated_at=sess.updated_at,
        )
        for sess, count in rows
    ]
    return SessionListResponse(items=items, total=total, limit=limit, offset=offset)


@sessions_router.post("", response_model=SessionSummary, status_code=status.HTTP_201_CREATED)
async def create_session(
    payload: SessionCreateRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    repo: Annotated[SessionRepository, Depends(_get_session_repo)],
) -> SessionSummary:
    sess = await repo.create_session(
        user_id=current_user.id,
        title=payload.title,
        study_mode=payload.study_mode.value,
    )
    return SessionSummary(
        id=sess.id,
        title=sess.title,
        is_title_locked=sess.is_title_locked,
        study_mode=sess.study_mode,
        is_pinned=sess.is_pinned,
        message_count=0,
        created_at=sess.created_at,
        updated_at=sess.updated_at,
    )


@sessions_router.get("/{session_id}", response_model=SessionDetailResponse)
async def get_session_detail(
    session_id: UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    repo: Annotated[SessionRepository, Depends(_get_session_repo)],
) -> SessionDetailResponse:
    sess, messages = await repo.get_owned_session_with_messages(
        session_id=session_id,
        user_id=current_user.id,
    )
    return SessionDetailResponse(
        id=sess.id,
        title=sess.title,
        is_title_locked=sess.is_title_locked,
        study_mode=sess.study_mode,
        is_pinned=sess.is_pinned,
        structured_state=sess.structured_state or {},
        messages=[StudyMessageItem.model_validate(m) for m in messages],
        created_at=sess.created_at,
        updated_at=sess.updated_at,
    )


@sessions_router.patch("/{session_id}", response_model=SessionSummary)
async def update_session(
    session_id: UUID,
    payload: SessionUpdateRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    repo: Annotated[SessionRepository, Depends(_get_session_repo)],
) -> SessionSummary:
    sess, count = await repo.update_session(
        session_id=session_id,
        user_id=current_user.id,
        title=payload.title,
        is_pinned=payload.is_pinned,
        study_mode=payload.study_mode.value if payload.study_mode else None,
    )
    return SessionSummary(
        id=sess.id,
        title=sess.title,
        is_title_locked=sess.is_title_locked,
        study_mode=sess.study_mode,
        is_pinned=sess.is_pinned,
        message_count=count,
        created_at=sess.created_at,
        updated_at=sess.updated_at,
    )


@sessions_router.delete("/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_session(
    session_id: UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    repo: Annotated[SessionRepository, Depends(_get_session_repo)],
) -> Response:
    await repo.delete_owned_session(session_id=session_id, user_id=current_user.id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@sessions_router.put(
    "/{session_id}/messages/{turn_index}/regenerate",
    response_model=StudyChatResponse,
    dependencies=[
        Depends(rate_limit_by_user("study_regenerate", lambda s: s.rate_limit_study_rpm))
    ],
)
async def regenerate_message_in_place(
    session_id: UUID,
    turn_index: int,
    payload: RegenerateRequest,
    request: Request,
    current_user: Annotated[User, Depends(get_current_user)],
    service: Annotated[StudyService, Depends(_get_study_service)],
) -> StudyChatResponse | StreamingResponse:
    wants_stream = payload.stream or (
        "text/event-stream" in request.headers.get("accept", "").lower()
    )
    if not wants_stream:
        return await service.regenerate_json(
            user=current_user,
            session_id=session_id,
            turn_index=turn_index,
            edited_content=payload.content,
            study_mode=payload.study_mode,
            archetype_mode=payload.archetype_mode,
            enable_self_repair=payload.enable_self_repair,
        )

    prepared, effective_prompt = await service.prepare_regenerate_stream(
        user=current_user,
        session_id=session_id,
        turn_index=turn_index,
        edited_content=payload.content,
        study_mode=payload.study_mode,
    )
    return StreamingResponse(
        service.stream_sse_events(
            prepared=prepared,
            raw_query=effective_prompt,
            requested_archetype=payload.archetype_mode,
            enable_self_repair=payload.enable_self_repair,
            as_of_date=None,
        ),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )
