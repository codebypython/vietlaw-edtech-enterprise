"""Shared Pydantic field validators preventing PostgreSQL UTF-8 NUL-byte persistence faults."""

from __future__ import annotations

from pydantic import AfterValidator


def _no_null_bytes(value: str | None) -> str | None:
    if value is not None and "\x00" in value:
        raise ValueError("NUL bytes (0x00) are not permitted in text fields.")
    return value


NoNullByte = AfterValidator(_no_null_bytes)
