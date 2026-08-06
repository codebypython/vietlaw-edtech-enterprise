"""Sub-10ms hierarchical citation, temporal validity, CJK leak, and anchor consistency guardrail."""

from __future__ import annotations

import re
import time
from typing import Any

from app.core.telemetry import record_guardrail_audit, start_span
from app.models.legal_corpus import DocumentStatus
from app.modules.corpus.service import build_temporal_warning
from app.modules.corpus.text_normalizer import fold_vietnamese_accents
from app.modules.guardrail.corpus_index import CorpusCitationIndex
from app.modules.guardrail.schemas import (
    AuditedCitation,
    CitationVerificationStatus,
    GuardrailAuditResult,
)

_CJK_RE = re.compile(r"[\u4e00-\u9fff\u3400-\u4dbf\uf900-\ufaff]+")

# Ordered longest/most specific first to avoid partial alias collisions.
_CORPUS_LAW_ALIASES: tuple[tuple[str, str], ...] = (
    ("bo luat to tung hinh su", "BLTTHS2015"),
    ("bltths", "BLTTHS2015"),
    ("bo luat dan su", "BLDS2015"),
    ("blds2015", "BLDS2015"),
    ("blds", "BLDS2015"),
    ("bo luat hinh su", "BLHS2015"),
    ("blhs2015", "BLHS2015"),
    ("blhs", "BLHS2015"),
    ("bo luat lao dong", "BLLD2019"),
    ("blld2019", "BLLD2019"),
    ("blld", "BLLD2019"),
    ("luat hon nhan va gia dinh", "HNGD2014"),
    ("hon nhan va gia dinh", "HNGD2014"),
    ("hngd2014", "HNGD2014"),
    ("hngd", "HNGD2014"),
    ("hien phap", "HP2013"),
    ("hp2013", "HP2013"),
    ("xu ly vi pham hanh chinh", "XLVPHC2012"),
    ("xlvphc", "XLVPHC2012"),
    ("phong chong tham nhung", "PCTN2018"),
    ("pctn", "PCTN2018"),
    ("ban hanh van ban quy pham phap luat nam 2025", "VBQPPL2025"),
    ("ban hanh van ban quy pham phap luat 2025", "VBQPPL2025"),
    ("ban hanh vbqppl nam 2025", "VBQPPL2025"),
    ("ban hanh vbqppl 2025", "VBQPPL2025"),
    ("64/2025/qh15", "VBQPPL2025"),
    ("vbqppl 2025", "VBQPPL2025"),
    ("vbqppl2025", "VBQPPL2025"),
    ("ban hanh van ban quy pham phap luat nam 2015", "VBQPPL2015"),
    ("ban hanh van ban quy pham phap luat 2015", "VBQPPL2015"),
    ("ban hanh vbqppl nam 2015", "VBQPPL2015"),
    ("ban hanh vbqppl 2015", "VBQPPL2015"),
    ("80/2015/qh13", "VBQPPL2015"),
    ("vbqppl 2015", "VBQPPL2015"),
    ("vbqppl2015", "VBQPPL2015"),
    ("nghi dinh 282/2025", "ND2822025"),
    ("nd 282/2025", "ND2822025"),
    ("282/2025/nd-cp", "ND2822025"),
    ("282/2025", "ND2822025"),
    ("nd2822025", "ND2822025"),
    ("nghi dinh 144/2021", "ND1442021"),
    ("nd 144/2021", "ND1442021"),
    ("144/2021/nd-cp", "ND1442021"),
    ("144/2021", "ND1442021"),
    ("nd1442021", "ND1442021"),
    ("nghi dinh 168/2024", "ND1682024"),
    ("nd 168/2024", "ND1682024"),
    ("168/2024/nd-cp", "ND1682024"),
    ("168/2024", "ND1682024"),
    ("nd1682024", "ND1682024"),
    ("trat tu, an toan giao thong duong bo", "TTATGTDB2024"),
    ("trat tu an toan giao thong", "TTATGTDB2024"),
    ("36/2024/qh15", "TTATGTDB2024"),
    ("ttatgtdb2024", "TTATGTDB2024"),
    ("to chuc toa an nhan dan", "TCTAND2024"),
    ("34/2024/qh15", "TCTAND2024"),
    ("81/2025/qh15", "TCTAND2024"),
    ("tctand2024", "TCTAND2024"),
    ("luat dat dai nam 2024", "LDD2024"),
    ("luat dat dai 2024", "LDD2024"),
    ("dat dai nam 2024", "LDD2024"),
    ("dat dai 2024", "LDD2024"),
    ("31/2024/qh15", "LDD2024"),
    ("ldd2024", "LDD2024"),
    ("luat dat dai nam 2013", "LDD2013"),
    ("luat dat dai 2013", "LDD2013"),
    ("dat dai nam 2013", "LDD2013"),
    ("dat dai 2013", "LDD2013"),
    ("45/2013/qh13", "LDD2013"),
    ("ldd2013", "LDD2013"),
    ("86/2025/qh15", "BLHS2015"),
)

_EXTERNAL_STATUTE_KEYWORDS: tuple[str, ...] = (
    "bo luat to tung dan su",
    "blttds",
    "luat thuong mai",
    "luat doanh nghiep",
    "luat bao hiem xa hoi",
    "luat dau tu",
    "luat nha o",
    "luat can bo, cong chuc",
    "luat vien chuc",
    "luat giao thong duong bo 2008",
    "nghi dinh 100/2019",
    "100/2019/nd-cp",
)

# Capture structured statutory references in Vietnamese legal prose.
_ARTICLE_CIT_RE = re.compile(
    r"(?:điểm\s+([a-zđ])\s+)?(?:khoản\s+(\d{1,2})\s+)?điều\s+(\d{1,4})"
    r"(?:\s*\((\d{1,2})\)(?:\s*\(([a-zđ])\))?)?"
    r"(?:\s+khoản\s+(\d{1,2}))?"
    r"(?:\s+điểm\s+([a-zđ]))?",
    flags=re.IGNORECASE,
)

_STANDALONE_STATUTE_RE = re.compile(
    r"(?:"
    r"(?:nghị\s+định|nđ)\s+(?:số\s+)?(?:144/2021(?:/nđ-cp)?|282/2025(?:/nđ-cp)?|168/2024(?:/nđ-cp)?|100/2019(?:/nđ-cp)?)"
    r"|luật\s+đất\s+đai(?:\s+(?:năm\s+)?(?:2013|2024))?"
    r"|luật\s+ban\s+hành\s+(?:văn\s+bản\s+quy\s+phạm\s+pháp\s+luật|vbqppl)(?:\s+(?:năm\s+)?(?:2015|2025))?"
    r"|luật\s+(?:số\s+)?(?:86/2025/qh15|64/2025/qh15|80/2015/qh13|31/2024/qh15|45/2013/qh13|36/2024/qh15)"
    r")",
    flags=re.IGNORECASE,
)


def _match_alias_in_text(folded_text: str) -> tuple[str | None, str | None]:
    """Return (corpus_law_code, external_statute_label) if clearly named in folded_text."""
    for alias, code in _CORPUS_LAW_ALIASES:
        if re.search(rf"(?<![a-z0-9]){re.escape(alias)}(?![a-z0-9])", folded_text):
            return code, None
    for ext in _EXTERNAL_STATUTE_KEYWORDS:
        if re.search(rf"(?<![a-z0-9]){re.escape(ext)}(?![a-z0-9])", folded_text):
            return None, ext
    return None, None


def _resolve_local_law_context(
    text: str, match_end: int, match_start: int
) -> tuple[str | None, str | None]:
    """Resolve law identity strictly within the immediate clause/sentence window."""
    # 1. Forward window up to sentence/clause delimiter (85 chars max)
    forward_slice = text[match_end : match_end + 85]
    cut_match = re.search(r"[.;\n!?]", forward_slice)
    if cut_match:
        forward_slice = forward_slice[: cut_match.start()]
    code, ext = _match_alias_in_text(fold_vietnamese_accents(forward_slice))
    if code or ext:
        return code, ext

    # 2. Backward window inside the same sentence only (e.g. "Theo BLHS 2015, Khoản 2 Điều 12")
    sentence_start = max(
        text.rfind(".", 0, match_start),
        text.rfind("\n", 0, match_start),
        text.rfind(";", 0, match_start),
        0,
    )
    backward_slice = text[sentence_start:match_start]
    if len(backward_slice) <= 120:
        code, ext = _match_alias_in_text(fold_vietnamese_accents(backward_slice))
        if code or ext:
            return code, ext

    return None, None


def sanitize_cjk_leaks(text: str) -> str:
    """Remove stray CJK characters from generated output without altering formatting."""
    cleaned = _CJK_RE.sub("", text)
    return re.sub(r" {2,}", " ", cleaned)


class GuardrailService:
    """Fast (<10ms) statutory verifier using CorpusCitationIndex."""

    def __init__(self, index: CorpusCitationIndex) -> None:
        self._index = index

    def audit_text(
        self,
        *,
        text: str,
        symbolic_anchor: dict[str, Any] | None = None,
    ) -> GuardrailAuditResult:
        """Audit all statutory citations, temporal validity, CJK leaks, and anchor parity."""
        with start_span(
            "guardrail.audit",
            {"guardrail.has_symbolic_anchor": symbolic_anchor is not None},
        ) as span:
            res = self._audit_text_impl(text=text, symbolic_anchor=symbolic_anchor)
            span.set_attribute("guardrail.total_citations", res.total_citations)
            span.set_attribute("guardrail.severe_violation", res.severe_violation)
            span.set_attribute("guardrail.has_cjk_leak", res.has_cjk_leak)
            span.set_attribute("guardrail.anchor_consistent", res.anchor_consistent)
            span.set_attribute("guardrail.latency_ms", res.latency_ms)
            record_guardrail_audit(res.latency_ms)
            return res

    def _audit_text_impl(
        self,
        *,
        text: str,
        symbolic_anchor: dict[str, Any] | None = None,
    ) -> GuardrailAuditResult:
        t0 = time.perf_counter()
        raw = text or ""

        audited: list[AuditedCitation] = []
        seen_keys: set[tuple[str | None, int | None, int | None, str | None]] = set()

        for match in _ARTICLE_CIT_RE.finditer(raw):
            point_letter = (
                match.group(1) or match.group(5) or match.group(7) or ""
            ).lower() or None
            clause_raw = match.group(2) or match.group(4) or match.group(6)
            clause_num = int(clause_raw) if clause_raw else None
            art_num = int(match.group(3))

            law_code, external_label = _resolve_local_law_context(raw, match.end(), match.start())
            raw_mention = (
                raw[match.start() : min(len(raw), match.end() + 42)].split("\n")[0].strip()
            )
            raw_mention = re.split(r"[.;!?]", raw_mention)[0].strip()

            dedup_key = (law_code or external_label, art_num, clause_num, point_letter)
            if dedup_key in seen_keys:
                continue
            seen_keys.add(dedup_key)

            audited.append(
                self._classify_article_citation(
                    raw_mention=raw_mention,
                    law_code=law_code,
                    external_label=external_label,
                    article_number=art_num,
                    clause_number=clause_num,
                    point_letter=point_letter,
                )
            )

        # Also catch standalone superseded/active statute citations without explicit "Điều X"
        covered_docs = {c.law_code for c in audited if c.law_code}
        for st_match in _STANDALONE_STATUTE_RE.finditer(raw):
            mention = st_match.group(0).strip()
            law_code, ext_label = _match_alias_in_text(fold_vietnamese_accents(mention))
            if law_code and law_code in covered_docs:
                continue
            st_dedup_key: tuple[str | None, int | None, int | None, str | None] = (
                law_code or ext_label or mention,
                None,
                None,
                None,
            )
            if st_dedup_key in seen_keys:
                continue
            seen_keys.add(st_dedup_key)

            if law_code:
                doc = self._index.get_document(law_code)
                if doc is not None:
                    warn = build_temporal_warning(
                        law_code=doc.code,
                        status_val=doc.status,
                        effective_from=doc.effective_from,
                        effective_to=doc.effective_to,
                        superseded_by_code=doc.superseded_by_code,
                    )
                    status_val = (
                        CitationVerificationStatus.WARN_SUPERSEDED
                        if doc.status != DocumentStatus.ACTIVE
                        else CitationVerificationStatus.VERIFIED_ACTIVE
                    )
                    audited.append(
                        AuditedCitation(
                            raw_mention=mention,
                            law_code=doc.code,
                            status=status_val,
                            superseded_by_code=doc.superseded_by_code,
                            temporal_warning=warn,
                            detail=(
                                warn.message
                                if warn is not None
                                else f"Văn bản {doc.code} đang có hiệu lực."
                            ),
                        )
                    )
                    continue
            if ext_label:
                audited.append(
                    AuditedCitation(
                        raw_mention=mention,
                        status=CitationVerificationStatus.EXTERNAL_STATUTE,
                        detail=f"Văn bản ngoài phạm vi kho luật lõi ({ext_label}).",
                    )
                )

        cjk_snippets = _CJK_RE.findall(raw)[:5]
        has_cjk_leak = bool(cjk_snippets)

        anchor_ok, anchor_discrepancies = self._check_symbolic_and_law_consistency(
            raw=raw,
            symbolic_anchor=symbolic_anchor,
        )

        active_cnt = sum(
            1 for c in audited if c.status == CitationVerificationStatus.VERIFIED_ACTIVE
        )
        sup_cnt = sum(1 for c in audited if c.status == CitationVerificationStatus.WARN_SUPERSEDED)
        unv_clause_cnt = sum(
            1 for c in audited if c.status == CitationVerificationStatus.UNVERIFIED_CLAUSE
        )
        unv_art_cnt = sum(
            1 for c in audited if c.status == CitationVerificationStatus.UNVERIFIED_ARTICLE
        )
        ext_cnt = sum(1 for c in audited if c.status == CitationVerificationStatus.EXTERNAL_STATUTE)

        checkable = active_cnt + sup_cnt + unv_clause_cnt + unv_art_cnt
        precision = ((active_cnt + sup_cnt) / checkable) if checkable > 0 else 1.0

        verified_labels = [
            self._format_label(c)
            for c in audited
            if c.status
            in (
                CitationVerificationStatus.VERIFIED_ACTIVE,
                CitationVerificationStatus.WARN_SUPERSEDED,
            )
        ]
        unverified_labels = [
            self._format_label(c)
            for c in audited
            if c.status
            in (
                CitationVerificationStatus.UNVERIFIED_CLAUSE,
                CitationVerificationStatus.UNVERIFIED_ARTICLE,
            )
        ]
        superseded_warnings = [
            c.temporal_warning.message
            for c in audited
            if c.status == CitationVerificationStatus.WARN_SUPERSEDED and c.temporal_warning
        ]

        severe = has_cjk_leak or not anchor_ok or unv_clause_cnt > 0 or unv_art_cnt > 0

        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 3)
        return GuardrailAuditResult(
            total_citations=len(audited),
            verified_active_count=active_cnt,
            warn_superseded_count=sup_cnt,
            unverified_clause_count=unv_clause_cnt,
            unverified_article_count=unv_art_cnt,
            external_statute_count=ext_cnt,
            precision=round(precision, 4),
            has_cjk_leak=has_cjk_leak,
            cjk_snippets=cjk_snippets,
            anchor_consistent=anchor_ok,
            anchor_discrepancies=anchor_discrepancies,
            severe_violation=severe,
            latency_ms=elapsed_ms,
            citations=audited,
            verified_citations=verified_labels,
            unverified_citations=unverified_labels,
            superseded_warnings=superseded_warnings,
        )

    def _classify_article_citation(
        self,
        *,
        raw_mention: str,
        law_code: str | None,
        external_label: str | None,
        article_number: int,
        clause_number: int | None,
        point_letter: str | None,
    ) -> AuditedCitation:
        if external_label is not None and law_code is None:
            return AuditedCitation(
                raw_mention=raw_mention,
                article_number=article_number,
                clause_number=clause_number,
                point_letter=point_letter,
                status=CitationVerificationStatus.EXTERNAL_STATUTE,
                detail=f"Điều {article_number} thuộc văn bản ngoài CSDL lõi ({external_label}).",
            )

        if law_code is None:
            return AuditedCitation(
                raw_mention=raw_mention,
                article_number=article_number,
                clause_number=clause_number,
                point_letter=point_letter,
                status=CitationVerificationStatus.UNVERIFIED_ARTICLE,
                detail=(
                    f"Trích dẫn Điều {article_number} không kèm tên văn bản "
                    "pháp luật xác định trong ngữ cảnh."
                ),
            )

        doc = self._index.get_document(law_code)
        art = self._index.get_article(law_code, article_number)
        if doc is None or art is None:
            return AuditedCitation(
                raw_mention=raw_mention,
                law_code=law_code,
                article_number=article_number,
                clause_number=clause_number,
                point_letter=point_letter,
                status=CitationVerificationStatus.UNVERIFIED_ARTICLE,
                detail=f"Không tìm thấy Điều {article_number} trong văn bản {law_code}.",
            )

        clause_path: str | None = f"{doc.code}:D{article_number}"
        if clause_number is not None:
            clause_path = f"{doc.code}:D{article_number}:K{clause_number}"
            if clause_number not in art.clause_numbers:
                return AuditedCitation(
                    raw_mention=raw_mention,
                    law_code=doc.code,
                    article_number=article_number,
                    clause_number=clause_number,
                    point_letter=point_letter,
                    clause_path=clause_path,
                    status=CitationVerificationStatus.UNVERIFIED_CLAUSE,
                    detail=(
                        f"Điều {article_number} {doc.code} tồn tại nhưng "
                        f"không có Khoản {clause_number}."
                    ),
                )
            if point_letter is not None:
                clause_path = f"{clause_path}:P{point_letter}"
                if (clause_number, point_letter) not in art.point_paths:
                    return AuditedCitation(
                        raw_mention=raw_mention,
                        law_code=doc.code,
                        article_number=article_number,
                        clause_number=clause_number,
                        point_letter=point_letter,
                        clause_path=clause_path,
                        status=CitationVerificationStatus.UNVERIFIED_CLAUSE,
                        detail=(
                            f"Khoản {clause_number} Điều {article_number} {doc.code} "
                            f"không có Điểm {point_letter}."
                        ),
                    )

        warning = build_temporal_warning(
            law_code=doc.code,
            status_val=doc.status,
            effective_from=doc.effective_from,
            effective_to=doc.effective_to,
            superseded_by_code=doc.superseded_by_code,
        )
        if doc.status != DocumentStatus.ACTIVE:
            return AuditedCitation(
                raw_mention=raw_mention,
                law_code=doc.code,
                article_number=article_number,
                clause_number=clause_number,
                point_letter=point_letter,
                clause_path=clause_path,
                status=CitationVerificationStatus.WARN_SUPERSEDED,
                superseded_by_code=doc.superseded_by_code,
                temporal_warning=warning,
                detail=warning.message if warning else f"Văn bản {doc.code} đã hết hiệu lực.",
            )

        return AuditedCitation(
            raw_mention=raw_mention,
            law_code=doc.code,
            article_number=article_number,
            clause_number=clause_number,
            point_letter=point_letter,
            clause_path=clause_path,
            status=CitationVerificationStatus.VERIFIED_ACTIVE,
            detail=f"Đã đối chiếu chính xác {clause_path} ({art.title}).",
        )

    @staticmethod
    def _format_label(cit: AuditedCitation) -> str:
        parts: list[str] = []
        if cit.point_letter:
            parts.append(f"Điểm {cit.point_letter}")
        if cit.clause_number is not None:
            parts.append(f"Khoản {cit.clause_number}")
        if cit.article_number is not None:
            parts.append(f"Điều {cit.article_number}")
        if cit.law_code:
            parts.append(cit.law_code)
        return " ".join(parts) if parts else cit.raw_mention

    @staticmethod
    def _check_symbolic_and_law_consistency(
        *,
        raw: str,
        symbolic_anchor: dict[str, Any] | None,
    ) -> tuple[bool, list[str]]:
        discrepancies: list[str] = []
        low = fold_vietnamese_accents(raw)

        # Law 86/2025/QH15 abolished death penalty for Arts. 353 and 354 BLHS
        if (
            ("dieu 353" in low or "dieu 354" in low or "tham o" in low or "nhan hoi lo" in low)
            and "tu hinh" in low
            and not any(
                k in low
                for k in (
                    "bai bo",
                    "bo hinh phat tu hinh",
                    "khong con",
                    "86/2025",
                    "khong ap dung tu hinh",
                )
            )
        ):
            discrepancies.append(
                "Vi phạm Luật số 86/2025/QH15: đã bãi bỏ hình phạt tử hình "
                "đối với Tội tham ô (Điều 353) và Tội nhận hối lộ (Điều 354)."
            )

        if symbolic_anchor:
            mode = str(symbolic_anchor.get("mode") or "")
            if mode == "CRIMINAL_AGE":
                table = symbolic_anchor.get("structured_table")
                first_row = (
                    table[0]
                    if isinstance(table, list) and table and isinstance(table[0], dict)
                    else None
                )
                liable = (
                    bool(first_row.get("liable"))
                    if first_row is not None and "liable" in first_row
                    else None
                )
                if liable is True and "khong phai chiu trach nhiem hinh su" in low:
                    discrepancies.append(
                        "Mâu thuẫn Symbolic Anchor: kết luận đúng là PHẢI chịu TNHS "
                        "nhưng văn bản ghi KHÔNG phải chịu TNHS."
                    )
                if (
                    liable is False
                    and "phai chiu trach nhiem hinh su" in low
                    and "khong phai chiu trach nhiem hinh su" not in low
                ):
                    discrepancies.append(
                        "Mâu thuẫn Symbolic Anchor: kết luận đúng là KHÔNG phải chịu TNHS "
                        "nhưng văn bản khẳng định PHẢI chịu TNHS."
                    )
            elif mode == "CIVIL_INHERIT":
                raw_cits = symbolic_anchor.get("citations")
                cits_iter = raw_cits if isinstance(raw_cits, list) else []
                anchor_citations = " ".join(str(c) for c in cits_iter)
                if "644" not in anchor_citations and re.search(r"\bdieu\s+644\b", low):
                    discrepancies.append(
                        "Mâu thuẫn Symbolic Anchor: chia thuần theo pháp luật/không phát sinh "
                        "kỷ phần bắt buộc nhưng văn bản tự ý viện dẫn Điều 644."
                    )

        return len(discrepancies) == 0, discrepancies
