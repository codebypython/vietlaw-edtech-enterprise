"""Two-mode Neuro-Symbolic slot extractor (LLM Structured JSON + Deterministic Fallback)."""

from __future__ import annotations

import json
import math
import re
from datetime import date
from typing import Any

from pydantic import ValidationError

from app.modules.corpus.text_normalizer import fold_vietnamese_accents, normalize_nfc
from app.modules.llm_gateway.gateway import LLMGateway
from app.modules.llm_gateway.schemas import ChatMessage
from app.modules.symbolic.criminal_age_solver import ART_12_CLAUSE_2_CATALOG
from app.modules.symbolic.schemas import (
    CrimeSeverity,
    CriminalAgeInput,
    ExtractionMethod,
    HeirNode,
    HeirRelation,
    HeirStatus,
    InheritanceCaseState,
    PatchOperation,
    PatchOpType,
)

_AMOUNT_UNIT_RE = re.compile(
    r"(\d+(?:[.,]\d+)*)\s*(tỷ|ty|triệu|trieu|nghìn|nghin|ngàn|ngan|đồng|dong|đ)?",
    flags=re.IGNORECASE,
)


def _to_vnd(num_raw: str, unit_raw: str | None) -> int:
    unit = (unit_raw or "").lower()
    if num_raw.count(".") >= 2 or re.fullmatch(r"\d{1,3}(?:,\d{3}){2,}", num_raw):
        val = float(num_raw.replace(".", "").replace(",", ""))
    elif re.fullmatch(r"\d{1,3}\.\d{3}", num_raw) and unit not in ("tỷ", "ty"):
        val = float(num_raw.replace(".", ""))
    else:
        val = float(num_raw.replace(",", "."))
    if unit in ("tỷ", "ty"):
        return int(round(val * 1_000_000_000))
    if unit in ("triệu", "trieu"):
        return int(round(val * 1_000_000))
    if unit in ("nghìn", "nghin", "ngàn", "ngan"):
        return int(round(val * 1_000))
    return int(round(val))


def _parse_labeled_vnd(text: str, label_pattern: str) -> int:
    pat = re.compile(
        rf"(?<!không\s)(?<!không\s\s)(?<!không có\s)"
        rf"(?:{label_pattern})[^\d\n,;.()]{{0,24}}(\d+(?:[.,]\d+)*)\s*"
        rf"(tỷ|ty|triệu|trieu|nghìn|nghin|ngàn|ngan|đồng|dong|đ)?",
        flags=re.IGNORECASE,
    )
    m = pat.search(text)
    if not m:
        return 0
    return _to_vnd(m.group(1), m.group(2))


def _parse_vn_date(raw: str) -> date | None:
    m = re.search(r"(\d{1,2})[/-](\d{1,2})[/-](\d{4})", raw)
    if not m:
        return None
    day, month, year = int(m.group(1)), int(m.group(2)), int(m.group(3))
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _extract_forward_clause(text: str, start_pos: int) -> str:
    """Slice the immediate local clause bound to a specific heir token."""
    raw_after = text[start_pos : start_pos + 110]
    cut_match = re.search(
        r"[.;\n)]|,\s*(?=(?:con|vợ|chồng|mẹ|bố|cha|ông|bà|anh|chị|em)\b)"
        r"|\bvà\s+(?:con|vợ|chồng|mẹ|bố|cha|ông|bà|anh|chị|em)\b",
        raw_after,
        flags=re.IGNORECASE,
    )
    if cut_match:
        raw_after = raw_after[: cut_match.start()]
    return raw_after.lower()


def _extract_backward_clause(text: str, end_pos: int) -> str:
    """Slice immediate preceding local clause bound to a specific heir token."""
    raw_before = text[max(0, end_pos - 55) : end_pos]
    parts = re.split(r"[.;\n,]|(?:\bvà\b)", raw_before, flags=re.IGNORECASE)
    return (parts[-1] if parts else raw_before).lower()


def _detect_status_near(
    text: str, token: str, default: HeirStatus = HeirStatus.ALIVE
) -> HeirStatus:
    """Detect heir eligibility status strictly from the local clause bound to `token`."""
    flags = 0 if token and token[0].isupper() else re.IGNORECASE
    for m in re.finditer(rf"(?<![\wÀ-ỹ]){re.escape(token)}(?![\wÀ-ỹ])", text, flags=flags):
        after = _extract_forward_clause(text, m.end())
        before = _extract_backward_clause(text, m.start())
        if "còn sống" in after[:25]:
            return HeirStatus.ALIVE
        if any(k in after for k in ("từ chối nhận di sản", "từ chối hưởng", "điều 620")):
            return HeirStatus.DISCLAIMED_620
        if any(
            k in after
            for k in (
                "bất xứng",
                "kết án",
                "xâm phạm tính mạng",
                "không được quyền hưởng",
                "điều 621",
            )
        ):
            return HeirStatus.UNWORTHY_621
        if any(k in after for k in ("truất quyền", "không cho hưởng")) or any(
            k in before for k in ("truất quyền", "không cho hưởng")
        ):
            return HeirStatus.DISINHERITED
        if any(k in after for k in ("chết trước", "đã chết", "đã mất", "qua đời")):
            return HeirStatus.PREDECEASED
    return default


_ALLOWED_SLOTS_OVERRIDE_KEYS = frozenset(
    {"tai_san_chung", "tai_san_rieng", "nghia_vu_tai_san", "co_vo_chong", "co_di_chuc"}
)


def _parse_override_nonneg_int(raw: Any, field_name: str) -> int:
    if isinstance(raw, bool):
        raise ValueError(f"slots_override['{field_name}'] must be a finite non-negative number.")
    val = float(raw)
    if not math.isfinite(val) or val < 0:
        raise ValueError(f"slots_override['{field_name}'] must be a finite non-negative number.")
    return int(round(val))


def _parse_override_bool(raw: Any, field_name: str) -> bool:
    if not isinstance(raw, bool):
        raise ValueError(f"slots_override['{field_name}'] must be a boolean.")
    return raw


def deterministic_extract_inheritance_state(
    query: str,
    slots_override: dict[str, Any] | None = None,
) -> InheritanceCaseState:
    """Comprehensive deterministic parser for Vietnamese inheritance problems."""
    clean_q = normalize_nfc(query)
    low = clean_q.lower()

    ts_chung = _parse_labeled_vnd(clean_q, r"tài sản chung|ts chung")
    ts_rieng = _parse_labeled_vnd(clean_q, r"tài sản riêng|ts riêng")
    no_chung = _parse_labeled_vnd(clean_q, r"nợ chung(?:\s+vợ\s+chồng)?")
    no_rieng = _parse_labeled_vnd(clean_q, r"nợ riêng|nghĩa vụ nợ|nghĩa vụ tài sản|khoản nợ")
    mai_tang = _parse_labeled_vnd(clean_q, r"chi phí mai táng|mai táng|tang lễ")

    is_single_or_divorced = bool(re.search(r"\b(đã ly hôn|độc thân|chưa kết hôn)\b", low))
    has_spouse = (not is_single_or_divorced) and (
        bool(re.search(r"\b(vợ chồng|vợ là|chồng là|để lại vợ|gồm vợ|vợ [A-ZÀ-Ỹ])\b", clean_q))
        or bool(
            re.search(
                r"và\s+(?:bà|ông)\s+[A-ZÀ-Ỹ][a-zà-ỹA-ZÀ-Ỹ0-9]*\s+có\s+tài\s+sản\s+chung",
                clean_q,
                re.IGNORECASE,
            )
        )
    )
    if re.search(r"(?:vợ|chồng)\s+(?:đã\s+)?(?:chết|mất|qua\s+đời)\s+trước", low):
        has_spouse = False

    has_will = bool(re.search(r"\bdi\s+chúc\b", low)) and not bool(
        re.search(
            r"(?:không(?:\s+(?:để\s+lại|có|lập))?\s+di\s+chúc|"
            r"chưa\s+lập\s+di\s+chúc|di\s+chúc\s+(?:không\s+hợp\s+pháp|vô\s+hiệu))",
            low,
        )
    )

    if slots_override is not None:
        if not isinstance(slots_override, dict):
            raise ValueError("slots_override must be a JSON object.")
        unknown_keys = sorted(set(slots_override.keys()) - _ALLOWED_SLOTS_OVERRIDE_KEYS)
        if unknown_keys:
            raise ValueError(f"Unknown slots_override keys: {', '.join(unknown_keys)}")
        if slots_override.get("tai_san_chung") is not None:
            ts_chung = _parse_override_nonneg_int(slots_override["tai_san_chung"], "tai_san_chung")
        if slots_override.get("tai_san_rieng") is not None:
            ts_rieng = _parse_override_nonneg_int(slots_override["tai_san_rieng"], "tai_san_rieng")
        if slots_override.get("nghia_vu_tai_san") is not None:
            no_rieng = _parse_override_nonneg_int(
                slots_override["nghia_vu_tai_san"], "nghia_vu_tai_san"
            )
        if slots_override.get("co_vo_chong") is not None:
            has_spouse = _parse_override_bool(slots_override["co_vo_chong"], "co_vo_chong")
        if slots_override.get("co_di_chuc") is not None:
            has_will = _parse_override_bool(slots_override["co_di_chuc"], "co_di_chuc")

    heirs: list[HeirNode] = []
    used_tokens: set[str] = set()
    spouse_display: str | None = None

    # 1. Spouse
    if has_spouse:
        spouse_stop = {"vợ", "chồng", "là", "của", "và", "có", "còn", "đã", "nếu", "bà", "ông"}
        m_wife = re.search(r"\bvợ\s+(?:là\s+)?(?:bà\s+)?([A-ZÀ-Ỹ][a-zà-ỹA-ZÀ-Ỹ0-9]*)\b", clean_q)
        m_husb = re.search(
            r"\bchồng\s+(?:là\s+)?(?:ông\s+)?([A-ZÀ-Ỹ][a-zà-ỹA-ZÀ-Ỹ0-9]*)\b", clean_q
        )
        m_pair = re.search(
            r"và\s+(?:bà|ông)\s+([A-ZÀ-Ỹ][a-zà-ỹA-ZÀ-Ỹ0-9]*)\s+có\s+tài\s+sản\s+chung",
            clean_q,
        )
        token_sp = ""
        if m_wife and m_wife.group(1).lower() not in spouse_stop:
            token_sp = m_wife.group(1)
            spouse_display = f"Bà {token_sp} (Vợ)"
        elif m_husb and m_husb.group(1).lower() not in spouse_stop:
            token_sp = m_husb.group(1)
            spouse_display = f"Ông {token_sp} (Chồng)"
        elif m_pair:
            token_sp = m_pair.group(1)
            spouse_display = f"Bà {token_sp} (Vợ)"
        else:
            spouse_display = "Vợ/Chồng còn sống"
        if token_sp:
            used_tokens.add(token_sp)
        heirs.append(HeirNode(id="spouse", name=spouse_display, relation=HeirRelation.SPOUSE))

    # 2. Parents (Order 1)
    parents_dead = bool(
        re.search(
            r"(?:cha\s+mẹ|bố\s+mẹ)(?:\s+hai\s+bên)?\s+(?:đều\s+)?(?:đã\s+)?(?:mất|chết|qua\s+đời)",
            low,
        )
    )
    mother_dead = parents_dead or bool(
        re.search(r"mẹ(?:\s+(?:đẻ|ruột|nuôi))?\s+(?:đều\s+)?(?:đã\s+)?(?:mất|chết|qua\s+đời)", low)
    )
    father_dead = parents_dead or bool(
        re.search(
            r"(?:cha|bố)(?:\s+(?:đẻ|ruột|nuôi))?\s+(?:đều\s+)?(?:đã\s+)?(?:mất|chết|qua\s+đời)", low
        )
    )
    parent_stop = {"là", "của", "và", "còn", "đã", "nếu", "mất", "ông", "bà", "đẻ", "ruột", "nuôi"}

    if not mother_dead:
        m_mom = re.search(
            r"\bmẹ(?:\s+(?:đẻ|ruột|nuôi))?(?:\s+là)?(?:\s+bà)?\s+([A-ZÀ-Ỹ][a-zà-ỹA-ZÀ-Ỹ0-9]*)\b",
            clean_q,
            flags=re.IGNORECASE,
        )
        if (
            m_mom
            and m_mom.group(1).lower() not in parent_stop
            and m_mom.group(1) not in used_tokens
        ):
            tok = m_mom.group(1)
            used_tokens.add(tok)
            ctx = clean_q[max(0, m_mom.start() - 10) : m_mom.end() + 50].lower()
            heirs.append(
                HeirNode(
                    id="parent_mother",
                    name=f"Bà {tok} (Mẹ)",
                    relation=HeirRelation.MOTHER,
                    is_incapable_of_work=(
                        "mất khả năng lao động" in ctx or "không có khả năng lao động" in ctx
                    ),
                )
            )
        elif re.search(r"\bcòn\s+(?:cả\s+)?(?:cha\s+mẹ|bố\s+mẹ|mẹ\s+đẻ|mẹ)\b", low):
            heirs.append(HeirNode(id="parent_mother", name="Mẹ đẻ", relation=HeirRelation.MOTHER))

    if not father_dead:
        m_dad = re.search(
            r"\b(?:cha|bố)(?:\s+(?:đẻ|ruột|nuôi))?(?:\s+là)?(?:\s+ông)?\s+([A-ZÀ-Ỹ][a-zà-ỹA-ZÀ-Ỹ0-9]*)\b",
            clean_q,
            flags=re.IGNORECASE,
        )
        if (
            m_dad
            and m_dad.group(1).lower() not in parent_stop
            and m_dad.group(1) not in used_tokens
        ):
            tok = m_dad.group(1)
            used_tokens.add(tok)
            ctx = clean_q[max(0, m_dad.start() - 10) : m_dad.end() + 50].lower()
            heirs.append(
                HeirNode(
                    id="parent_father",
                    name=f"Ông {tok} (Cha)",
                    relation=HeirRelation.FATHER,
                    is_incapable_of_work=(
                        "mất khả năng lao động" in ctx or "không có khả năng lao động" in ctx
                    ),
                )
            )
        elif re.search(r"\bcòn\s+(?:cả\s+)?(?:cha\s+mẹ|bố\s+mẹ|cha\s+đẻ|bố\s+đẻ)\b", low):
            heirs.append(HeirNode(id="parent_father", name="Cha đẻ", relation=HeirRelation.FATHER))

    # 3. Children (including Art. 652 grandchildren, adopted Art. 653, disclaimed/unworthy)
    no_children = bool(re.search(r"không\s+có\s+con(?:\s+đẻ|\s+nuôi)?|chưa\s+có\s+con", low))
    child_candidates: list[tuple[str, str, int | None, bool, HeirStatus]] = []
    seen_child_toks: set[str] = set()
    child_stop = {
        "ông",
        "bà",
        "anh",
        "chị",
        "cháu",
        "đã",
        "còn",
        "không",
        "chết",
        "hợp",
        "đẻ",
        "nuôi",
        "ruột",
        "chung",
        "riêng",
        "trai",
        "gái",
        "thành",
        "niên",
        "chưa",
        "sống",
        "trước",
        "pháp",
    }
    clean_for_children = re.sub(r"\([^)]*để\s+lại[^)]*\)", "", clean_q, flags=re.IGNORECASE)
    clean_for_children = re.sub(
        r"[A-ZÀ-Ỹ][A-Za-zÀ-Ỹà-ỹ0-9]*\s+để\s+lại\s+(?:\d+\s+)?con(?:\s+đẻ)?\s+là[^.;\n]+",
        "",
        clean_for_children,
        flags=re.IGNORECASE,
    )

    if not no_children:
        # Pattern A: "cháu C (15 tuổi)" / "anh C (30 tuổi ... mất khả năng lao động)"
        for m in re.finditer(
            r"(?:con(?:\s+(?:trai|gái|trưởng|thứ|út|đẻ|nuôi))?\s+(?:là\s+)?)?"
            r"(?:anh|chị|cháu|bé)?\s*([A-ZÀ-Ỹ][a-zà-ỹA-ZÀ-Ỹ0-9]*)\s*\(([^)]{2,70})\)",
            clean_for_children,
        ):
            tok = m.group(1)
            inside = m.group(2).lower()
            if (
                tok in used_tokens
                or tok in seen_child_toks
                or tok.lower() in child_stop
                or tok.lower() == "điều"
            ):
                continue
            if "tuổi" in inside or "mất năng lực" in inside or "khả năng lao động" in inside:
                m_age = re.search(r"(\d{1,2})\s*tuổi", inside)
                age_val = int(m_age.group(1)) if m_age else None
                incap = ("mất khả năng lao động" in inside) or (
                    "không có khả năng lao động" in inside
                )
                status = _detect_status_near(clean_q, tok)
                seen_child_toks.add(tok)
                child_candidates.append((tok, f"Con {tok}", age_val, incap, status))

        # Pattern B: "2 con là C1, C2" / "2 con trưởng thành là Hưng, Nga"
        for m in re.finditer(
            r"(?:(?:\d+|hai|ba|bốn|một)\s+(?:người\s+)?con(?:\s+(?:chung|riêng|"
            r"trưởng\s+thành|thành\s+niên(?:\s+có\s+khả\s+năng\s+lao\s+động)?|"
            r"chưa\s+thành\s+niên|gái|trai|đẻ|nuôi))?(?:\s+là)?|con\s+(?:gái|trai|"
            r"nuôi|đẻ|trưởng|thứ|út|duy\s+nhất)(?:\s+hợp\s+pháp)?(?:\s+là)?)\s+"
            r"((?:(?:anh|chị|cháu|bé)\s+)?[A-ZÀ-Ỹ][A-Za-zÀ-Ỹà-ỹ0-9]*"
            r"(?:\s*(?:,|và)\s*(?:(?:anh|chị|cháu|bé)\s+)?[A-ZÀ-Ỹ][A-Za-zÀ-Ỹà-ỹ0-9]*)*)",
            clean_for_children,
        ):
            raw_list = m.group(1)
            for part in re.split(r",|\bvà\b", raw_list):
                tok = re.sub(r"^(?:anh|chị|cháu|bé)\s+", "", part.strip(), flags=re.IGNORECASE)
                if not tok or tok in used_tokens or tok in seen_child_toks:
                    continue
                if tok.lower() in child_stop:
                    continue
                seen_child_toks.add(tok)
                status = _detect_status_near(clean_q, tok)
                ctx_w = _extract_forward_clause(clean_for_children, m.start())
                incap = "mất khả năng lao động" in ctx_w or "không có khả năng lao động" in ctx_w
                minor = "chưa thành niên" in ctx_w
                child_candidates.append((tok, f"Con {tok}", (15 if minor else None), incap, status))

        # Pattern C: "con là anh C" / "con nuôi hợp pháp cháu N"
        for m in re.finditer(
            r"(?:con\s+là|con\s+trai|con\s+gái|con\s+nuôi(?:\s+hợp\s+pháp)?)\s+"
            r"(?:anh|chị|cháu)?\s*([A-ZÀ-Ỹ][A-Za-zÀ-Ỹà-ỹ0-9]*)",
            clean_for_children,
        ):
            tok = m.group(1)
            if tok in used_tokens or tok in seen_child_toks or tok.lower() in child_stop:
                continue
            seen_child_toks.add(tok)
            status = _detect_status_near(clean_q, tok)
            child_candidates.append((tok, f"Con {tok}", None, False, status))

    # Extract representation grandchildren for predeceased child ("C1 để lại 2 con đẻ là D1, D2")
    rep_grandchildren_by_parent: dict[str, list[HeirNode]] = {}
    for m_rep in re.finditer(
        r"([A-ZÀ-Ỹ][A-Za-zÀ-Ỹà-ỹ0-9]*)\s+"
        r"(?:để\s+lại|đã\s+chết\s+trước[^.;\n]{0,35}(?:để\s+lại|có))\s+"
        r"(?:\d+\s+)?con(?:\s+đẻ)?\s+là\s+"
        r"(?:cháu\s+)?([A-ZÀ-Ỹ][A-Za-zÀ-Ỹà-ỹ0-9]*"
        r"(?:\s*(?:,|và)\s*(?:cháu\s+)?[A-ZÀ-Ỹ][A-Za-zÀ-Ỹà-ỹ0-9]*)*)",
        clean_q,
    ):
        parent_tok = m_rep.group(1)
        gc_raw = re.sub(r"\bcháu\s+", "", m_rep.group(2), flags=re.IGNORECASE)
        gc_list: list[HeirNode] = []
        for idx_g, g_tok in enumerate(re.split(r",|\bvà\b", gc_raw), start=1):
            gt = g_tok.strip()
            if gt:
                used_tokens.add(gt)
                gc_list.append(
                    HeirNode(
                        id=f"rep_{parent_tok}_{idx_g}",
                        name=f"Cháu {gt} (Thế vị {parent_tok})",
                        relation=HeirRelation.GRANDCHILD_REPRESENTATION,
                    )
                )
        if gc_list:
            rep_grandchildren_by_parent[parent_tok] = gc_list

    for idx_c, (tok, disp, age_v, incap, st) in enumerate(child_candidates, start=1):
        used_tokens.add(tok)
        children_nodes = rep_grandchildren_by_parent.get(tok, [])
        if children_nodes and st == HeirStatus.ALIVE:
            st = HeirStatus.PREDECEASED
        heirs.append(
            HeirNode(
                id=f"child_{idx_c}_{tok.lower()}",
                name=disp,
                relation=HeirRelation.CHILD,
                age=age_v,
                is_minor=(age_v is not None and age_v < 18),
                is_incapable_of_work=incap,
                status=st,
                children=children_nodes,
            )
        )

    # 4. Order 2 & Order 3 relatives (siblings, grandparents, uncles/aunts)
    order2_patterns: list[tuple[str, HeirRelation, str]] = [
        (
            r"(?:anh|em)\s+trai(?:\s+ruột)?\s+([A-ZÀ-Ỹ][A-Za-zÀ-Ỹà-ỹ0-9]*)",
            HeirRelation.SIBLING,
            "Anh/Em trai",
        ),
        (
            r"(?:chị|em)\s+gái(?:\s+ruột)?\s+([A-ZÀ-Ỹ][A-Za-zÀ-Ỹà-ỹ0-9]*)",
            HeirRelation.SIBLING,
            "Chị/Em gái",
        ),
        (
            r"ông\s+nội(?:\s+là\s+ông)?\s+([A-ZÀ-Ỹ][A-Za-zÀ-Ỹà-ỹ0-9]*)",
            HeirRelation.PATERNAL_GRANDFATHER,
            "Ông nội",
        ),
        (
            r"bà\s+nội(?:\s+là\s+bà)?\s+([A-ZÀ-Ỹ][A-Za-zÀ-Ỹà-ỹ0-9]*)",
            HeirRelation.PATERNAL_GRANDMOTHER,
            "Bà nội",
        ),
        (
            r"ông\s+ngoại(?:\s+là\s+ông)?\s+([A-ZÀ-Ỹ][A-Za-zÀ-Ỹà-ỹ0-9]*)",
            HeirRelation.MATERNAL_GRANDFATHER,
            "Ông ngoại",
        ),
        (
            r"bà\s+ngoại(?:\s+là\s+bà)?\s+([A-ZÀ-Ỹ][A-Za-zÀ-Ỹà-ỹ0-9]*)",
            HeirRelation.MATERNAL_GRANDMOTHER,
            "Bà ngoại",
        ),
        (
            r"(?:cô|dì|chú|bác|cậu)\s+ruột(?:\s+là)?(?:\s+(?:ông|bà))?\s+([A-ZÀ-Ỹ][A-Za-zÀ-Ỹà-ỹ0-9]*)",
            HeirRelation.UNCLE_AUNT,
            "Cô/Dì/Chú/Bác/Cậu",
        ),
        (
            r"cụ\s+(?:nội|ngoại)(?:\s+là)?(?:\s+(?:ông|bà))?\s+([A-ZÀ-Ỹ][A-Za-zÀ-Ỹà-ỹ0-9]*)",
            HeirRelation.GREAT_GRANDPARENT,
            "Cụ",
        ),
    ]
    for pat, rel, label_prefix in order2_patterns:
        for m in re.finditer(pat, clean_q, flags=re.IGNORECASE):
            tok = m.group(1)
            if tok in used_tokens or tok.lower() in {"là", "của", "và", "đã", "ruột"}:
                continue
            used_tokens.add(tok)
            st = _detect_status_near(clean_q, tok)
            heirs.append(
                HeirNode(
                    id=f"rel_{rel.value.lower()}_{tok.lower()}",
                    name=f"{label_prefix} {tok}",
                    relation=rel,
                    status=st,
                )
            )

    # 5. External will beneficiaries & bequests (Art. 626, 646, 659)
    if has_will:
        # Charity / fund bequest: "tặng 600 triệu đồng cho Quỹ từ thiện F"
        m_charity = re.search(
            r"(?:tặng|cho|để\s+lại)\s+(\d+(?:[.,]\d+)*)\s*(tỷ|ty|triệu|trieu)\s*(?:đồng)?\s+"
            r"cho\s+(Quỹ[^.,;\n]+|Tổ chức[^.,;\n]+)",
            clean_q,
            flags=re.IGNORECASE,
        )
        if m_charity:
            amt = _to_vnd(m_charity.group(1), m_charity.group(2))
            org_name = m_charity.group(3).strip()
            heirs.append(
                HeirNode(
                    id="will_org_1",
                    name=org_name,
                    relation=HeirRelation.OTHER_WILL_BENEFICIARY,
                    will_amount_vnd=amt,
                    is_di_tang_646=True,
                )
            )

        # Friend/neighbor/external person: "cho người bạn là ông X" / "cho hàng xóm là bà Y"
        m_ext = re.search(
            r"(?i:(?:(?:người\s+)?bạn(?:\s+thân)?|hàng\s+xóm|người\s+ngoài|người\s+chăm\s+sóc)"
            r"(?:\s+là)?(?:\s+(?:ông|bà|anh|chị))?)\s+([A-ZÀ-Ỹ][A-Za-zÀ-Ỹà-ỹ0-9]*)",
            clean_q,
        )
        if m_ext and m_ext.group(1) not in used_tokens:
            ext_tok = m_ext.group(1)
            used_tokens.add(ext_tok)
            st_ext = _detect_status_near(clean_q, ext_tok)
            heirs.append(
                HeirNode(
                    id=f"will_ext_{ext_tok.lower()}",
                    name=f"Ông/Bà {ext_tok} (Người hưởng di chúc)",
                    relation=HeirRelation.OTHER_WILL_BENEFICIARY,
                    status=st_ext,
                    will_share_fraction=None,
                )
            )

        # Assign explicit cash, fraction, or whole-estate bequest to matched heir tokens
        for h in heirs:
            short_tok = h.name.split()[-1].strip("()")
            if "(" in h.name:
                m_tok = re.search(
                    r"\b([A-ZÀ-Ỹ][A-Za-zÀ-Ỹà-ỹ0-9]*)\b",
                    h.name.replace("Ông/Bà ", "")
                    .replace("Ông ", "")
                    .replace("Bà ", "")
                    .replace("Con ", "")
                    .replace("Cháu ", ""),
                )
                if m_tok:
                    short_tok = m_tok.group(1)
            if not short_tok:
                continue
            m_cash = re.search(
                rf"(?:cho|tặng|để\s+lại(?:\s+cho)?)\s+(?:con(?:\s+(?:trai|gái|trưởng|thứ|út|đẻ|nuôi))?|vợ|chồng|anh|chị|em|ông|bà|bạn|hàng\s+xóm)?\s*{re.escape(short_tok)}\s+(?:hưởng\s+)?(\d+(?:[.,]\d+)*)\s*(tỷ|ty|triệu|trieu)",
                clean_q,
                flags=re.IGNORECASE,
            )
            m_frac = re.search(
                rf"(?:cho|tặng|để\s+lại(?:\s+cho)?)\s+(?:[^.,;\n]{{0,24}}?){re.escape(short_tok)}(?:\s*\([^)]*\))?\s+(?:hưởng\s+)?(\d+/\d+)\s*(?:di\s+sản)?",
                clean_q,
                flags=re.IGNORECASE,
            )
            if m_cash and h.will_amount_vnd is None:
                h.will_amount_vnd = _to_vnd(m_cash.group(1), m_cash.group(2))
            elif m_frac and h.will_share_fraction is None:
                h.will_share_fraction = m_frac.group(1)
            elif re.search(
                rf"(?:cho|để\s+lại)\s+(?:con(?:\s+(?:trai|gái|trưởng|thứ|út|đẻ|nuôi))?\s+|em\s+trai\s+ruột\s+|ông\s+|bà\s+|bạn\s+|hàng\s+xóm\s+)?{re.escape(short_tok)}(?:\s*\([^)]*\))?\s+(?:hưởng\s+)?toàn\s+bộ",
                clean_q,
                flags=re.IGNORECASE,
            ):
                h.will_share_fraction = "1"

        has_explicit_bequest_signal = any(
            h.relation == HeirRelation.OTHER_WILL_BENEFICIARY for h in heirs
        ) or bool(
            re.search(
                r"\b(?:toàn\s+bộ|để\s+lại\s+cho|tặng\s+cho|cho\s+[^\n.,;]{1,30}\s+hưởng)\b",
                low,
            )
        )
        if (
            has_explicit_bequest_signal
            and not any(h.will_share_fraction or h.will_amount_vnd for h in heirs)
            and heirs
        ):
            target = next(
                (h for h in heirs if h.relation == HeirRelation.OTHER_WILL_BENEFICIARY),
                heirs[-1],
            )
            target.will_share_fraction = "1"

    return InheritanceCaseState(
        deceased_name="Người để lại di sản",
        spouse_name=spouse_display if has_spouse else None,
        tai_san_chung_vnd=ts_chung,
        tai_san_rieng_vnd=ts_rieng,
        no_chung_vo_chong_vnd=no_chung,
        no_rieng_vnd=no_rieng,
        chi_phi_mai_tang_vnd=mai_tang,
        has_valid_will=has_will,
        heirs=heirs,
    )


def deterministic_extract_criminal_age(query: str) -> CriminalAgeInput:
    """Deterministic fallback parser for CriminalAgeInput."""
    clean_q = normalize_nfc(query)
    low = clean_q.lower()

    # Subject name
    m_subj = re.match(
        r"^\s*(?:Bị\s+can\s+|Cháu\s+)?([A-ZÀ-Ỹ][a-zà-ỹA-ZÀ-Ỹ0-9]*)\s*(?:\(|sinh|\d)", clean_q
    )
    subj = m_subj.group(1) if m_subj else "Chủ thể"
    if subj.lower() in {"một", "người", "nam", "nữ", "học"}:
        subj = "Chủ thể"

    # Dates & Art. 417 BLTTHS components
    birth_year: int | None = None
    birth_month: int | None = None
    birth_day: int | None = None
    birth_quarter: int | None = None
    birth_half: int | None = None
    forensic_age_min: int | None = None
    forensic_age_max: int | None = None
    offense_date: date | None = None

    m_dob_full = re.search(r"sinh\s+(?:ngày\s+)?(\d{1,2})[/-](\d{1,2})[/-](\d{4})", low)
    m_dob_full_words = re.search(
        r"sinh\s+ngày\s+(\d{1,2})\s+tháng\s+(\d{1,2})\s+năm\s+(\d{4})", low
    )
    m_dob_month = re.search(r"sinh\s+tháng\s+(\d{1,2})\s*(?:[/-]|năm\s*)(\d{4})", low)
    m_dob_quarter = re.search(
        r"sinh\s+quý\s+(1|2|3|4|I|II|III|IV)\s*(?:năm|/)?\s*(\d{4})", low, re.IGNORECASE
    )
    m_dob_half = re.search(r"nửa\s+(đầu|cuối)\s+năm\s+(\d{4})", low)
    m_dob_year = re.search(r"sinh\s+năm\s+(\d{4})", low)
    m_forensic = re.search(
        r"giám\s+định[^.\n]{0,30}?(?:từ\s+)?(\d{1,2})\s*(?:đến|-)\s*(\d{1,2})\s*tuổi", low
    )

    if m_dob_full:
        birth_day, birth_month, birth_year = (
            int(m_dob_full.group(1)),
            int(m_dob_full.group(2)),
            int(m_dob_full.group(3)),
        )
    elif m_dob_full_words:
        birth_day, birth_month, birth_year = (
            int(m_dob_full_words.group(1)),
            int(m_dob_full_words.group(2)),
            int(m_dob_full_words.group(3)),
        )
    elif m_dob_month:
        birth_month, birth_year = int(m_dob_month.group(1)), int(m_dob_month.group(2))
    elif m_dob_quarter:
        q_raw = m_dob_quarter.group(1).upper()
        q_map = {"1": 1, "I": 1, "2": 2, "II": 2, "3": 3, "III": 3, "4": 4, "IV": 4}
        birth_quarter = q_map[q_raw]
        birth_year = int(m_dob_quarter.group(2))
    elif m_dob_half:
        birth_half = 1 if m_dob_half.group(1) == "đầu" else 2
        birth_year = int(m_dob_half.group(2))
    elif m_dob_year:
        birth_year = int(m_dob_year.group(1))
    elif m_forensic:
        forensic_age_min = int(m_forensic.group(1))
        forensic_age_max = int(m_forensic.group(2))

    for ds in re.findall(r"\d{1,2}[/-]\d{1,2}[/-]\d{4}", clean_q):
        parsed = _parse_vn_date(ds)
        if parsed is None:
            continue
        if (
            birth_year
            and birth_month
            and birth_day
            and parsed == date(birth_year, birth_month, birth_day)
        ):
            continue
        offense_date = parsed
        break
    if offense_date is None:
        for m_d in re.finditer(r"ngày\s+(\d{1,2})\s+tháng\s+(\d{1,2})\s+năm\s+(\d{4})", low):
            try:
                parsed = date(int(m_d.group(3)), int(m_d.group(2)), int(m_d.group(1)))
            except ValueError:
                continue
            if (
                birth_year
                and birth_month
                and birth_day
                and parsed == date(birth_year, birth_month, birth_day)
            ):
                continue
            offense_date = parsed
            break

    age_years: float | None = None
    if birth_year is None and forensic_age_min is None:
        m_ym = re.search(r"(\d{1,2})\s*tuổi\s*(\d{1,2})\s*tháng", low)
        if m_ym:
            age_years = round(int(m_ym.group(1)) + int(m_ym.group(2)) / 12.0, 4)
        else:
            m_age = re.search(r"(\d{1,2}(?:[.,]\d+)?)\s*tuổi", low)
            age_years = float(m_age.group(1).replace(",", ".")) if m_age else 15.0

    # Article & Clause
    m_clause_art = re.search(
        r"khoản\s+(\d{1,2})\s+điều\s+(\d{1,3})\s*(?:bộ\s+luật\s+hình\s+sự|blhs)?",
        low,
    )
    m_art_clause = re.search(
        r"điều\s+(\d{1,3})\s+khoản\s+(\d{1,2})\s*(?:bộ\s+luật\s+hình\s+sự|blhs)?",
        low,
    )
    m_art_only = re.search(r"điều\s+(\d{1,3})\s*(?:bộ\s+luật\s+hình\s+sự|blhs)?", low)

    offense_article: int | None = None
    offense_clause: int | None = None
    if m_clause_art:
        offense_clause = int(m_clause_art.group(1))
        offense_article = int(m_clause_art.group(2))
    elif m_art_clause:
        offense_article = int(m_art_clause.group(1))
        offense_clause = int(m_art_clause.group(2))
    elif m_art_only:
        candidate_art = int(m_art_only.group(1))
        if candidate_art not in (9, 12, 417):
            offense_article = candidate_art

    # Asset / damage VND value if stated
    asset_vnd: int | None = None
    m_val = re.search(
        r"(?:trị\s+giá|chiếm\s+đoạt|thiệt\s+hại)[^\d\n]{0,20}(\d+(?:[.,]\d+)?)\s*(tỷ|ty|triệu|trieu)",
        low,
    )
    if m_val:
        asset_vnd = _to_vnd(m_val.group(1), m_val.group(2))

    # Explicit severity ONLY if stated (never default to SERIOUS; leave None for DB resolution!)
    severity: CrimeSeverity | None = None
    if "đặc biệt nghiêm trọng" in low:
        severity = CrimeSeverity.EXTREMELY_SERIOUS
    elif "rất nghiêm trọng" in low:
        severity = CrimeSeverity.VERY_SERIOUS
    elif "ít nghiêm trọng" in low:
        severity = CrimeSeverity.LESS_SERIOUS
    elif "nghiêm trọng" in low:
        severity = CrimeSeverity.SERIOUS

    m_pen = re.search(r"(?:đến|tối\s+đa)\s+(\d{1,2})\s*năm\s*tù", low)
    max_penalty = int(m_pen.group(1)) if m_pen else None
    is_intentional = "vô ý" not in low

    offense_name = "Hành vi phạm tội"
    if offense_article and offense_article in ART_12_CLAUSE_2_CATALOG:
        offense_name = ART_12_CLAUSE_2_CATALOG[offense_article].official_name
    else:
        folded = fold_vietnamese_accents(clean_q)
        for art_num, entry in ART_12_CLAUSE_2_CATALOG.items():
            if any(alias in folded for alias in entry.aliases):
                offense_name = entry.official_name
                if offense_article is None:
                    offense_article = art_num
                break
        if offense_name == "Hành vi phạm tội":
            m_off = re.search(
                r"(?:hành\s+vi|tội)\s+([^.,;(\n]{4,80})",
                clean_q,
                flags=re.IGNORECASE,
            )
            if m_off:
                offense_name = m_off.group(1).strip()

    return CriminalAgeInput(
        subject_name=subj,
        age_years=age_years,
        offense_date=offense_date,
        birth_year=birth_year,
        birth_month=birth_month,
        birth_day=birth_day,
        birth_quarter=birth_quarter,
        birth_half=birth_half,
        forensic_age_min=forensic_age_min,
        forensic_age_max=forensic_age_max,
        offense_name=offense_name,
        offense_article_blhs=offense_article,
        offense_clause_blhs=offense_clause,
        asset_or_damage_vnd=asset_vnd,
        max_penalty_years=max_penalty,
        severity=severity,
        is_intentional=is_intentional,
    )


async def extract_inheritance_state(
    *,
    query: str,
    gateway: LLMGateway | None,
    slots_override: dict[str, Any] | None = None,
) -> tuple[InheritanceCaseState, ExtractionMethod]:
    """Extract InheritanceCaseState via LLM JSON when configured, else deterministic fallback."""
    if gateway is not None and gateway.is_configured and not slots_override:
        schema_hint = json.dumps(InheritanceCaseState.model_json_schema(), ensure_ascii=False)
        messages = [
            ChatMessage(
                role="system",
                content=(
                    "Bạn là bộ trích xuất dữ kiện thừa kế BLDS 2015. Chỉ trả về JSON hợp lệ "
                    "khớp chính xác schema Pydantic sau (extra='forbid', không giải thích thêm):\n"
                    f"{schema_hint}"
                ),
            ),
            ChatMessage(role="user", content=normalize_nfc(query)),
        ]
        raw_json = await gateway.complete_json(messages=messages, temperature=0.0, max_tokens=1400)
        if raw_json is not None:
            try:
                parsed = InheritanceCaseState.model_validate(raw_json)
                return parsed, "llm_structured"
            except ValidationError:
                pass
    return deterministic_extract_inheritance_state(query, slots_override), "deterministic_fallback"


async def extract_criminal_age_input(
    *,
    query: str,
    gateway: LLMGateway | None,
) -> tuple[CriminalAgeInput, ExtractionMethod]:
    """Extract CriminalAgeInput via LLM JSON when configured, else deterministic fallback."""
    if gateway is not None and gateway.is_configured:
        schema_hint = json.dumps(CriminalAgeInput.model_json_schema(), ensure_ascii=False)
        messages = [
            ChatMessage(
                role="system",
                content=(
                    "Bạn là bộ trích xuất dữ kiện tuổi chịu TNHS (BLHS 2015 & Điều 417 BLTTHS). "
                    "Chỉ trả về JSON hợp lệ khớp chính xác schema sau (extra='forbid'):\n"
                    f"{schema_hint}"
                ),
            ),
            ChatMessage(role="user", content=normalize_nfc(query)),
        ]
        raw_json = await gateway.complete_json(messages=messages, temperature=0.0, max_tokens=900)
        if raw_json is not None:
            try:
                parsed = CriminalAgeInput.model_validate(raw_json)
                return parsed, "llm_structured"
            except ValidationError:
                pass
    return deterministic_extract_criminal_age(query), "deterministic_fallback"


def deterministic_extract_what_if_patches(
    query: str,
    current_state: InheritanceCaseState,
) -> list[PatchOperation]:
    """Extract deterministic What-If PatchOperation[] for multi-turn inheritance follow-ups."""
    clean_q = normalize_nfc(query)
    low = clean_q.lower()
    patches: list[PatchOperation] = []

    # Financial field updates
    new_ts_rieng = _parse_labeled_vnd(clean_q, r"tài sản riêng|ts riêng")
    if new_ts_rieng > 0:
        patches.append(
            PatchOperation(op=PatchOpType.SET_FIELD, field="tai_san_rieng_vnd", value=new_ts_rieng)
        )
    new_mai_tang = _parse_labeled_vnd(clean_q, r"chi phí mai táng|mai táng")
    if new_mai_tang > 0:
        patches.append(
            PatchOperation(
                op=PatchOpType.SET_FIELD, field="chi_phi_mai_tang_vnd", value=new_mai_tang
            )
        )
    new_no_rieng = _parse_labeled_vnd(clean_q, r"nợ riêng|khoản nợ")
    if new_no_rieng > 0:
        patches.append(
            PatchOperation(op=PatchOpType.SET_FIELD, field="no_rieng_vnd", value=new_no_rieng)
        )

    # Heir status mutations
    new_status: HeirStatus | None = None
    if any(k in low for k in ("từ chối nhận di sản", "từ chối hưởng", "điều 620")):
        new_status = HeirStatus.DISCLAIMED_620
    elif any(k in low for k in ("không được quyền hưởng", "bất xứng", "điều 621", "kết án")):
        new_status = HeirStatus.UNWORTHY_621
    elif any(k in low for k in ("truất quyền", "không cho hưởng")):
        new_status = HeirStatus.DISINHERITED
    elif any(k in low for k in ("chết trước", "đã mất", "qua đời")):
        new_status = HeirStatus.PREDECEASED

    if new_status is not None:
        for heir in current_state.heirs:
            # Match by explicit token (e.g. C1, B, M) or relation keyword
            tokens = [t.strip("()") for t in heir.name.split() if len(t.strip("()")) <= 6]
            matched = any(
                re.search(rf"\b{re.escape(tok)}\b", clean_q, flags=re.IGNORECASE)
                for tok in tokens
                if tok.lower() not in {"con", "ông", "bà", "vợ", "chồng", "mẹ", "cha"}
            )
            if matched:
                patches.append(
                    PatchOperation(
                        op=PatchOpType.UPDATE_HEIR_STATUS,
                        target_id=heir.id,
                        value=new_status.value,
                    )
                )

    return patches
