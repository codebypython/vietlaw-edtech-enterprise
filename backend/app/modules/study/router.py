"""Authenticated Study Chat (JSON/SSE), Grader, and Exam Document Extraction routers."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import APIRouter, Depends, File, Request, UploadFile
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.rate_limit import rate_limit_by_user
from app.db.session import get_db_session
from app.models.user import User
from app.modules.auth.dependencies import get_current_user
from app.modules.guardrail.corpus_index import CorpusCitationIndex
from app.modules.llm_gateway.gateway import LLMGateway
from app.modules.study.document_extractor import extract_exam_document
from app.modules.study.schemas import (
    DocumentExtractResponse,
    StudyChatRequest,
    StudyChatResponse,
    StudyGradeRequest,
    StudyGradeResponse,
)
from app.modules.study.service import StudyService

study_router = APIRouter(prefix="/api/v1/study", tags=["Study Workspace"])


def _build_study_service(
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


@study_router.post(
    "/chat",
    response_model=StudyChatResponse,
    dependencies=[Depends(rate_limit_by_user("study_chat", lambda s: s.rate_limit_study_rpm))],
)
async def study_chat(
    payload: StudyChatRequest,
    request: Request,
    current_user: Annotated[User, Depends(get_current_user)],
    service: Annotated[StudyService, Depends(_build_study_service)],
) -> StudyChatResponse | StreamingResponse:
    wants_stream = payload.stream or (
        "text/event-stream" in request.headers.get("accept", "").lower()
    )
    if not wants_stream:
        return await service.execute_chat_json(user=current_user, payload=payload)

    prepared = await service.prepare_chat_stream(
        user=current_user,
        payload=payload,
    )
    return StreamingResponse(
        service.stream_sse_events(
            prepared=prepared,
            raw_query=payload.query,
            requested_archetype=payload.archetype_mode,
            enable_self_repair=payload.enable_self_repair,
            as_of_date=payload.as_of_date,
        ),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )


@study_router.post(
    "/grade",
    response_model=StudyGradeResponse,
    dependencies=[Depends(rate_limit_by_user("study_grade", lambda s: s.rate_limit_study_rpm))],
)
async def study_grade(
    payload: StudyGradeRequest,
    request: Request,
    current_user: Annotated[User, Depends(get_current_user)],
    service: Annotated[StudyService, Depends(_build_study_service)],
) -> StudyGradeResponse | StreamingResponse:
    result = await service.grade_submission(user=current_user, payload=payload)
    wants_stream = payload.stream or (
        "text/event-stream" in request.headers.get("accept", "").lower()
    )
    if not wants_stream:
        return result

    async def _grade_sse() -> AsyncIterator[str]:
        meta = {
            "submission_id": str(result.submission_id),
            "study_mode": "STUDENT_DRAFT_GRADER",
            "archetype_mode": result.archetype_mode.value,
        }
        prov = {
            "criteria": [c.model_dump(mode="json") for c in result.criteria],
            "total_score": result.total_score,
        }
        done_payload = {
            "submission_id": str(result.submission_id),
            "total_score": result.total_score,
            "telemetry": result.telemetry,
        }
        yield f"event: session_meta\ndata: {json.dumps(meta, ensure_ascii=False)}\n\n"
        yield f"event: retrieval_provenance\ndata: {json.dumps(prov, ensure_ascii=False)}\n\n"
        yield (
            "event: answer_delta\n"
            f"data: {json.dumps({'content': result.feedback_markdown}, ensure_ascii=False)}\n\n"
        )
        audit_json = json.dumps(
            result.citation_audit.model_dump(mode="json"), ensure_ascii=False
        )
        yield f"event: citation_audit\ndata: {audit_json}\n\n"
        yield f"event: done\ndata: {json.dumps(done_payload, ensure_ascii=False)}\n\n"

    return StreamingResponse(
        _grade_sse(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )


@study_router.post(
    "/extract-document",
    response_model=DocumentExtractResponse,
    dependencies=[Depends(rate_limit_by_user("study_upload", lambda s: s.rate_limit_study_rpm))],
)
async def extract_document_endpoint(
    _: Annotated[User, Depends(get_current_user)],
    settings: Annotated[Settings, Depends(get_settings)],
    file: Annotated[UploadFile, File()],
) -> DocumentExtractResponse:
    return await extract_exam_document(
        upload=file,
        max_upload_megabytes=settings.max_upload_megabytes,
    )
