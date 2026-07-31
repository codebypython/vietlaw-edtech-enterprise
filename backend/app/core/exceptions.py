"""Domain-level HTTP exception helpers."""

from __future__ import annotations

from fastapi import HTTPException, status


class AppError(HTTPException):
    """Structured API error with stable machine-readable code."""

    def __init__(
        self,
        *,
        status_code: int,
        error_code: str,
        detail: str,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(
            status_code=status_code,
            detail={"error_code": error_code, "message": detail},
            headers=headers,
        )


def unauthorized_error(detail: str = "Authentication required.") -> AppError:
    return AppError(
        status_code=status.HTTP_401_UNAUTHORIZED,
        error_code="UNAUTHORIZED",
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


def forbidden_error(detail: str = "Insufficient permissions for this resource.") -> AppError:
    return AppError(
        status_code=status.HTTP_403_FORBIDDEN,
        error_code="FORBIDDEN",
        detail=detail,
    )
