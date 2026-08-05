"""Vietnamese NFC, accent-folding, and SQL LIKE escaping utilities."""

from __future__ import annotations

import re
import unicodedata

_COMBINING_MARKS_RE = re.compile(r"[\u0300-\u036f]")
_MULTI_WS_RE = re.compile(r"\s+")


def normalize_nfc(text: str) -> str:
    """Normalize text to Unicode NFC and collapse surrounding whitespace."""
    return unicodedata.normalize("NFC", text or "").strip()


def fold_vietnamese_accents(text: str) -> str:
    """Convert Vietnamese text to lowercase ASCII-folded form for diacritic-tolerant search."""
    nfc = normalize_nfc(text).lower()
    nfc = nfc.replace("đ", "d")
    nfd = unicodedata.normalize("NFD", nfc)
    folded = _COMBINING_MARKS_RE.sub("", nfd)
    return _MULTI_WS_RE.sub(" ", folded).strip()


def build_dual_search_text(text: str) -> str:
    """Combine accented NFC and ASCII-folded tokens for PostgreSQL tsvector indexing."""
    nfc = _MULTI_WS_RE.sub(" ", normalize_nfc(text).lower()).strip()
    folded = fold_vietnamese_accents(nfc)
    if folded and folded != nfc:
        return f"{nfc} {folded}"
    return nfc


def escape_sql_like(raw_query: str) -> str:
    """Escape SQL LIKE/ILIKE wildcard metacharacters using backslash."""
    return raw_query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
