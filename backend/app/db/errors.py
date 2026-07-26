"""Shared PostgreSQL persistence error mapping (index-only 422 vs structured 500)."""

from __future__ import annotations

import logging
from typing import Any, NoReturn

from fastapi import HTTPException, status
from sqlalchemy.exc import IntegrityError

logger = logging.getLogger("vietlaw.persistence")

# Strict constraint-name mapping: only known unique constraint violations map to HTTP 422.
_UNIQUE_CONSTRAINT_MESSAGES: dict[str, tuple[str, str]] = {
    "uq_users_email": ("email", "An account with this email already exists."),
    "uq_legal_documents_code": ("code", "A legal document with this code already exists."),
    "uq_legal_articles_doc_num": (
        "article_number",
        "An article with this number already exists in the document.",
    ),
    "uq_legal_clauses_path": (
        "clause_path",
        "A clause with this hierarchical path already exists.",
    ),
    "uq_curriculum_units_code": ("unit_code", "A curriculum unit with this code already exists."),
    "uq_study_messages_session_turn": (
        "turn_index",
        "A message with this turn index already exists in the session.",
    ),
}


def _extract_pg_constraint_and_sqlstate(exc: BaseException) -> tuple[str | None, str | None]:
    orig = getattr(exc, "orig", exc)
    sqlstate = getattr(orig, "sqlstate", None) or getattr(orig, "pgcode", None)
    constraint_name = getattr(orig, "constraint_name", None)
    if constraint_name is None and hasattr(orig, "__cause__") and orig.__cause__ is not None:
        cause = orig.__cause__
        sqlstate = sqlstate or getattr(cause, "sqlstate", None)
        constraint_name = getattr(cause, "constraint_name", None)
    return (
        str(sqlstate) if sqlstate else None,
        str(constraint_name) if constraint_name else None,
    )


def rethrow_as_persistence_error(
    exc: BaseException,
    operation: str,
    context: dict[str, Any] | None = None,
) -> NoReturn:
    """Map known unique constraint collisions to 422 and rethrow everything else as 500."""
    if isinstance(exc, HTTPException):
        raise exc

    if isinstance(exc, IntegrityError):
        sqlstate, constraint_name = _extract_pg_constraint_and_sqlstate(exc)
        if sqlstate == "23505" and constraint_name in _UNIQUE_CONSTRAINT_MESSAGES:
            field, message = _UNIQUE_CONSTRAINT_MESSAGES[constraint_name]
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail={
                    "error_code": "DUPLICATE_RESOURCE",
                    "constraint": constraint_name,
                    "field": field,
                    "message": message,
                },
            ) from exc

    logger.error(
        "Database persistence error during %s",
        operation,
        extra={"operation": operation, "context": context or {}, "raw_error": repr(exc)},
        exc_info=exc,
    )
    raise HTTPException(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        detail={
            "error_code": "PERSISTENCE_ERROR",
            "message": f"Internal persistence failure during {operation}.",
        },
    ) from exc
