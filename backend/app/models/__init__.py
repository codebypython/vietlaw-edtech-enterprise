"""ORM model exports for Alembic metadata discovery."""

from app.models.legal_corpus import (
    CurriculumUnit,
    DocumentStatus,
    LegalArticle,
    LegalClause,
    LegalDocument,
)
from app.models.study_workspace import StudentSubmission, StudyMessage, StudySession
from app.models.user import User, UserRole

__all__ = [
    "CurriculumUnit",
    "DocumentStatus",
    "LegalArticle",
    "LegalClause",
    "LegalDocument",
    "StudentSubmission",
    "StudyMessage",
    "StudySession",
    "User",
    "UserRole",
]
