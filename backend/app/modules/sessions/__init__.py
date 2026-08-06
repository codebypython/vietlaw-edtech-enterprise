"""Server-side study session persistence, anti-IDOR guards, and topic-shift gate."""

from app.modules.sessions.repository import SessionRepository
from app.modules.sessions.schemas import (
    RegenerateRequest,
    SessionCreateRequest,
    SessionDetailResponse,
    SessionListResponse,
    SessionSummary,
    SessionUpdateRequest,
    StudyMessageItem,
    StudyMode,
)
from app.modules.sessions.topic_shift_gate import (
    evaluate_topic_continuity,
    trim_conversation_history,
)

__all__ = [
    "RegenerateRequest",
    "SessionCreateRequest",
    "SessionDetailResponse",
    "SessionListResponse",
    "SessionRepository",
    "SessionSummary",
    "SessionUpdateRequest",
    "StudyMessageItem",
    "StudyMode",
    "evaluate_topic_continuity",
    "trim_conversation_history",
]
