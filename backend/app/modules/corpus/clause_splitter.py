"""Deterministic hierarchical splitter for statutory articles (Article -> Clause -> Point)."""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.modules.corpus.text_normalizer import normalize_nfc

_CLAUSE_LINE_RE = re.compile(r"(?:^|\n)\s*(\d{1,2})\.\s+")
_POINT_LINE_RE = re.compile(r"(?:^|\n)\s*([a-zđ])\)\s+", flags=re.IGNORECASE)


@dataclass(frozen=True)
class ParsedClause:
    """Structured statutory Clause (Khoan) or Point (Diem)."""

    clause_number: int | None
    point_letter: str | None
    clause_path: str
    content: str


def split_article_into_clauses(
    *,
    law_code: str,
    article_number: int,
    article_title: str,
    full_text: str,
) -> list[ParsedClause]:
    """Split an article's full_text into canonical hierarchical Clause/Point units."""
    clean_text = normalize_nfc(full_text)
    if not clean_text:
        return []

    clause_matches = list(_CLAUSE_LINE_RE.finditer(clean_text))
    if not clause_matches:
        return [
            ParsedClause(
                clause_number=None,
                point_letter=None,
                clause_path=f"{law_code}:D{article_number}:K0",
                content=f"[{law_code} - {article_title}] {clean_text}",
            )
        ]

    parsed: list[ParsedClause] = []
    seen_paths: set[str] = set()

    preamble = clean_text[: clause_matches[0].start()].strip()
    if preamble:
        p_path = f"{law_code}:D{article_number}:K0"
        seen_paths.add(p_path)
        parsed.append(
            ParsedClause(
                clause_number=None,
                point_letter=None,
                clause_path=p_path,
                content=f"[{law_code} - {article_title}] {preamble}",
            )
        )

    for idx, match in enumerate(clause_matches):
        clause_num = int(match.group(1))
        start = match.end()
        end = clause_matches[idx + 1].start() if idx + 1 < len(clause_matches) else len(clean_text)
        clause_body = clean_text[start:end].strip()
        if not clause_body:
            continue

        point_matches = list(_POINT_LINE_RE.finditer(clause_body))
        if not point_matches:
            c_path = f"{law_code}:D{article_number}:K{clause_num}"
            if c_path not in seen_paths:
                seen_paths.add(c_path)
                header = f"[{law_code} - Điều {article_number} - Khoản {clause_num}]"
                parsed.append(
                    ParsedClause(
                        clause_number=clause_num,
                        point_letter=None,
                        clause_path=c_path,
                        content=f"{header} {clause_body}",
                    )
                )
            continue

        clause_lead = clause_body[: point_matches[0].start()].strip()
        if clause_lead:
            c_path = f"{law_code}:D{article_number}:K{clause_num}"
            if c_path not in seen_paths:
                seen_paths.add(c_path)
                header = f"[{law_code} - Điều {article_number} - Khoản {clause_num}]"
                parsed.append(
                    ParsedClause(
                        clause_number=clause_num,
                        point_letter=None,
                        clause_path=c_path,
                        content=f"{header} {clause_lead}",
                    )
                )

        for p_idx, p_match in enumerate(point_matches):
            point_letter = p_match.group(1).lower()
            p_start = p_match.end()
            p_end = (
                point_matches[p_idx + 1].start()
                if p_idx + 1 < len(point_matches)
                else len(clause_body)
            )
            point_body = clause_body[p_start:p_end].strip()
            if not point_body:
                continue
            pt_path = f"{law_code}:D{article_number}:K{clause_num}:P{point_letter}"
            if pt_path not in seen_paths:
                seen_paths.add(pt_path)
                prefix = (
                    f"[{law_code} - Điều {article_number} - "
                    f"Khoản {clause_num} - Điểm {point_letter}]"
                )
                lead_ctx = f"{clause_lead} " if clause_lead else ""
                parsed.append(
                    ParsedClause(
                        clause_number=clause_num,
                        point_letter=point_letter,
                        clause_path=pt_path,
                        content=f"{prefix} {lead_ctx}{point_body}".strip(),
                    )
                )

    return parsed
