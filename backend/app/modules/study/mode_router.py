"""Accented Unicode NFC + word-boundary pedagogical mode and exam archetype router."""

from __future__ import annotations

import re
from enum import Enum

from app.modules.corpus.text_normalizer import normalize_nfc
from app.modules.sessions.schemas import StudyMode


class ExamArchetype(str, Enum):
    """Legal problem archetypes supported by Neuro-Symbolic and DUT Barem solvers."""

    AUTO = "AUTO"
    CIVIL_INHERIT = "CIVIL_INHERIT"
    CRIMINAL_AGE = "CRIMINAL_AGE"
    VPPL_ELEMENTS = "VPPL_ELEMENTS"
    QPPL_STRUCTURE = "QPPL_STRUCTURE"
    QHPL_STRUCTURE = "QHPL_STRUCTURE"
    TRUE_FALSE = "TRUE_FALSE"
    GENERAL_THEORY = "GENERAL_THEORY"
    FREE_CHAT = "FREE_CHAT"


_ARCHETYPE_ALIASES: dict[str, ExamArchetype] = {
    "AUTO": ExamArchetype.AUTO,
    "CIVIL_INHERIT": ExamArchetype.CIVIL_INHERIT,
    "INHERIT_MATH": ExamArchetype.CIVIL_INHERIT,
    "CRIMINAL_AGE": ExamArchetype.CRIMINAL_AGE,
    "VPPL_ELEMENTS": ExamArchetype.VPPL_ELEMENTS,
    "SITUATION_VPPL": ExamArchetype.VPPL_ELEMENTS,
    "QPPL_STRUCTURE": ExamArchetype.QPPL_STRUCTURE,
    "THEORY_STRUCTURE": ExamArchetype.QPPL_STRUCTURE,
    "QHPL_STRUCTURE": ExamArchetype.QHPL_STRUCTURE,
    "TRUE_FALSE": ExamArchetype.TRUE_FALSE,
    "GENERAL_THEORY": ExamArchetype.GENERAL_THEORY,
    "THEORY_GENERAL": ExamArchetype.GENERAL_THEORY,
    "FREE_CHAT": ExamArchetype.FREE_CHAT,
}


def resolve_study_mode(raw_mode: str | StudyMode | None) -> StudyMode:
    if isinstance(raw_mode, StudyMode):
        return raw_mode
    key = (raw_mode or "EXAM_BAREM_SOLVER").strip().upper()
    return StudyMode(key)


def detect_exam_archetype(
    query: str,
    *,
    requested_archetype: str | None = "AUTO",
    study_mode: StudyMode = StudyMode.EXAM_BAREM_SOLVER,
) -> ExamArchetype:
    """Classify query strictly on accented Unicode NFC text to prevent unaccented collisions.

    Specifically guarantees that 'gia đình' and 'quy định của pháp luật' never collide with
    QPPL_STRUCTURE ('giả định', 'quy định', 'chế tài').
    """
    req_key = (requested_archetype or "AUTO").strip().upper()
    if req_key in _ARCHETYPE_ALIASES and req_key != "AUTO":
        return _ARCHETYPE_ALIASES[req_key]

    if study_mode == StudyMode.FLEXIBLE_LEGAL_QA:
        return ExamArchetype.FREE_CHAT

    nfc_low = normalize_nfc(query).lower()

    # 1. Civil Inheritance (BLDS 2015) — avoid hijacking conceptual 'thời hiệu thừa kế' Q&A
    is_inherit_calc = bool(
        re.search(
            r"\b(chia di sản|chia thừa kế|di sản|di chúc|kỷ phần|thế vị|"
            r"tài sản chung|tài sản riêng)\b",
            nfc_low,
        )
    ) or bool(re.search(r"\bđiều\s+(?:644|651|652|620|621)\b", nfc_low))
    if is_inherit_calc:
        return ExamArchetype.CIVIL_INHERIT

    # 2. Criminal Age (Art. 12 BLHS 2015 & Art. 417 BLTTHS 2015)
    has_age_phrase = bool(
        re.search(
            r"\b(tuổi chịu trách nhiệm hình sự|chịu tnhs|đủ 14 tuổi|"
            r"đủ 16 tuổi|dưới 16 tuổi|dưới 14 tuổi)\b",
            nfc_low,
        )
    ) or bool(re.search(r"\bđiều\s+(?:12|417)\b", nfc_low))
    has_minor_crime = bool(
        re.search(r"\b\d{1,2}\s*tuổi\b", nfc_low)
        and re.search(
            r"\b(phạm tội|trách nhiệm hình sự|tội|giết người|cướp|trộm|"
            r"lừa đảo|hiếp dâm|mạng máy tính|mã độc|đua xe|điều\s+\d+)\b",
            nfc_low,
        )
    )
    has_partial_dob_crime = bool(
        re.search(r"\bsinh\s+(?:năm|tháng|quý|ngày)\b", nfc_low)
        and re.search(r"\b(hành vi|phạm tội|trách nhiệm hình sự|blhs)\b", nfc_low)
    )
    if has_age_phrase or has_minor_crime or has_partial_dob_crime:
        return ExamArchetype.CRIMINAL_AGE

    # 3. True/False Statement
    if re.search(
        r"\b(nhận định|đúng hay sai|đúng/sai|đúng sai|khẳng định sau)\b",
        nfc_low,
    ):
        return ExamArchetype.TRUE_FALSE

    # 4. QPPL Structure — accented NFC guards prevent 'gia đình' / 'theo quy định' collisions!
    has_explicit_qppl = bool(
        re.search(
            r"\b(quy phạm pháp luật|qppl|cơ cấu quy phạm|cấu trúc quy phạm|"
            r"bộ phận của quy phạm|cấu thành quy phạm)\b",
            nfc_low,
        )
    )
    has_accented_triad = bool(re.search(r"\bgiả định\b", nfc_low)) and bool(
        re.search(r"\b(?:quy định|chế tài)\b", nfc_low)
    )
    if has_explicit_qppl or has_accented_triad:
        return ExamArchetype.QPPL_STRUCTURE

    # 5. VPPL Elements
    if re.search(
        r"\b(cấu thành vi phạm|vi phạm pháp luật|vppl|mặt khách quan|"
        r"mặt chủ quan|lý trí|ý chí|loại vi phạm)\b",
        nfc_low,
    ):
        return ExamArchetype.VPPL_ELEMENTS

    # 6. QHPL Structure
    if re.search(
        r"\b(quan hệ pháp luật|qhpl|năng lực chủ thể|năng lực pháp luật|năng lực hành vi)\b",
        nfc_low,
    ):
        return ExamArchetype.QHPL_STRUCTURE

    # 7. General Legal Theory vs Student Draft Fallback
    if re.search(
        r"\b(so sánh|phân biệt|khái niệm|đặc điểm|nguyên tắc|bản chất|vai trò)\b",
        nfc_low,
    ):
        return ExamArchetype.GENERAL_THEORY

    return (
        ExamArchetype.GENERAL_THEORY
        if study_mode == StudyMode.EXAM_BAREM_SOLVER
        else ExamArchetype.FREE_CHAT
    )
