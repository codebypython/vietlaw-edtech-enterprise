"""Authenticated Curriculum router."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.rate_limit import rate_limit_by_user
from app.db.session import get_db_session
from app.models.user import User
from app.modules.auth.dependencies import get_current_user
from app.modules.curriculum.repository import CurriculumRepository
from app.modules.curriculum.schemas import (
    CurriculumChaptersResponse,
    CurriculumSearchRequest,
    CurriculumSearchResponse,
)
from app.modules.curriculum.service import CurriculumService

curriculum_router = APIRouter(prefix="/api/v1/curriculum", tags=["Curriculum"])


def _build_curriculum_service(
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> CurriculumService:
    return CurriculumService(CurriculumRepository(db))


@curriculum_router.get("/chapters", response_model=CurriculumChaptersResponse)
async def list_chapters(
    _: Annotated[User, Depends(get_current_user)],
    service: Annotated[CurriculumService, Depends(_build_curriculum_service)],
) -> CurriculumChaptersResponse:
    return await service.list_chapters()


@curriculum_router.post(
    "/search",
    response_model=CurriculumSearchResponse,
    dependencies=[
        Depends(rate_limit_by_user("curriculum_search", lambda s: s.rate_limit_search_rpm))
    ],
)
async def search_curriculum(
    payload: CurriculumSearchRequest,
    _: Annotated[User, Depends(get_current_user)],
    service: Annotated[CurriculumService, Depends(_build_curriculum_service)],
) -> CurriculumSearchResponse:
    return await service.search(payload)
