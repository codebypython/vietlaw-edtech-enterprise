"""Pedagogical prompt builders, offline grounded synthesizer, and fast self-repair."""

from __future__ import annotations

import json
import re
from typing import Any

from app.modules.corpus.schemas import CorpusSearchHit
from app.modules.corpus.text_normalizer import fold_vietnamese_accents
from app.modules.curriculum.schemas import CurriculumSearchHit
from app.modules.guardrail.schemas import GuardrailAuditResult
from app.modules.guardrail.service import sanitize_cjk_leaks
from app.modules.llm_gateway.schemas import ChatMessage
from app.modules.sessions.schemas import StudyMode
from app.modules.study.mode_router import ExamArchetype
from app.modules.symbolic.schemas import CriminalAgeResult, InheritanceSolverResult

_ARCHETYPE_RUBRICS: dict[ExamArchetype, str] = {
    ExamArchetype.CIVIL_INHERIT: (
        "CHẾ ĐỘ CIVIL_INHERIT (Barem 5 Bước BLDS 2015): "
        "1. Di sản ròng (Điều 612, 615, 658); "
        "2. Chia theo pháp luật giả định (Điều 651, thế vị Điều 652, loại trừ Điều 620/621); "
        "3. Phân chia theo di chúc (Điều 626, 643, 659); "
        "4. Chỉ áp dụng Điều 644 (2/3 suất) KHI có di chúc hợp pháp làm thiếu kỷ phần; "
        "5. Bảng tổng kết bảo toàn 100% di sản."
    ),
    ExamArchetype.CRIMINAL_AGE: (
        "CHẾ ĐỘ CRIMINAL_AGE (BLHS 2015 & BLTTHS 2015): "
        "1. Xác định tuổi tại thời điểm phạm tội (Điều 417 BLTTHS nếu thiếu ngày/tháng sinh); "
        "2. Phân loại tội phạm theo Điều 9 BLHS 2015; "
        "3. Đối chiếu Khoản 1 hoặc danh mục 28 tội danh Khoản 2 Điều 12 -> Kết luận dứt khoát."
    ),
    ExamArchetype.VPPL_ELEMENTS: (
        "CHẾ ĐỘ VPPL_ELEMENTS (Barem 3 Phần): "
        "Phần 1: Xác định VPPL (4 dấu hiệu: hành vi xác định & hành động/không hành động; "
        "trái pháp luật; lỗi; năng lực TNPL — kiểm tra loại trừ Điều 20, 21, 22, 23 BLHS). "
        "Phần 2: Cấu thành VPPL (Khách quan; Chủ quan tách riêng 'Về lý trí' và 'Về ý chí'; "
        "Chủ thể; Khách thể). Phần 3: Loại vi phạm pháp luật (hoặc không cấu thành VPPL)."
    ),
    ExamArchetype.QPPL_STRUCTURE: (
        "CHẾ ĐỘ QPPL_STRUCTURE: Trình bày 3 bộ phận: Giả định; Quy định "
        "(ghi Quy định ngầm định nếu quy phạm cấm đoán ngầm); Chế tài (hoặc nêu không có)."
    ),
    ExamArchetype.QHPL_STRUCTURE: (
        "CHẾ ĐỘ QHPL_STRUCTURE: Trình bày 3 yếu tố: Chủ thể (NLPL Điều 16 + NLHV Điều 20 / "
        "Pháp nhân Điều 74); Nội dung (Quyền và Nghĩa vụ); Khách thể."
    ),
    ExamArchetype.TRUE_FALSE: (
        "CHẾ ĐỘ TRUE_FALSE: Dòng 1 kết luận dứt khoát ĐÚNG. hoặc SAI. -> "
        "Căn cứ pháp lý -> Giải thích bản chất & Phản ví dụ."
    ),
    ExamArchetype.GENERAL_THEORY: (
        "CHẾ ĐỘ GENERAL_THEORY: Trình bày hệ thống, rõ ràng theo giáo trình "
        "Pháp luật Đại cương và pháp luật hiện hành 2025-2026."
    ),
    ExamArchetype.FREE_CHAT: (
        "CHẾ ĐỘ FLEXIBLE_LEGAL_QA: Trả lời súc tích, đúng trọng tâm câu hỏi "
        "dựa trên văn bản pháp luật hiện hành 2025-2026, không ép khuôn văn mẫu 3 phần."
    ),
}


def build_study_messages(
    *,
    query: str,
    study_mode: StudyMode,
    archetype: ExamArchetype,
    corpus_hits: list[CorpusSearchHit],
    curriculum_hits: list[CurriculumSearchHit],
    symbolic_anchor: dict[str, Any] | None,
    history: list[dict[str, str]],
) -> list[ChatMessage]:
    """Assemble ChatMessages injecting rubric, PostgreSQL RAG hits, and Symbolic Anchor."""
    rubric = (
        _ARCHETYPE_RUBRICS[ExamArchetype.FREE_CHAT]
        if study_mode == StudyMode.FLEXIBLE_LEGAL_QA
        else _ARCHETYPE_RUBRICS.get(archetype, _ARCHETYPE_RUBRICS[ExamArchetype.GENERAL_THEORY])
    )

    evidence_lines: list[str] = []
    for hit in corpus_hits[:6]:
        loc = hit.clause_path or hit.article_code
        warn_note = (
            f" [CẢNH BÁO HIỆU LỰC: {hit.temporal_warning.message}]" if hit.temporal_warning else ""
        )
        evidence_lines.append(f"- [{loc}] {hit.title}: {hit.snippet[:450]}{warn_note}")
    for unit in curriculum_hits[:3]:
        evidence_lines.append(
            f"- [Giáo trình {unit.unit_code}] {unit.section_title}: {unit.content[:350]}"
        )

    evidence_block = (
        "\n".join(evidence_lines) if evidence_lines else "(Không có trích đoạn bổ sung)"
    )

    anchor_block = ""
    if symbolic_anchor is not None:
        anchor_block = (
            "\n\n[SYMBOLIC_ANCHOR — TUÂN THỦ TUYỆT ĐỐI SỐ LIỆU VÀ KẾT LUẬN]\n"
            f"{json.dumps(symbolic_anchor, ensure_ascii=False, indent=2)}"
        )

    system_content = (
        "Bạn là trợ lý học tập VietLaw EdTech Enterprise chuẩn pháp luật Việt Nam 2025-2026.\n"
        "Chỉ viện dẫn các điều luật có trong căn cứ truy xuất hoặc dữ liệu tất định. "
        "Lưu ý Luật 86/2025/QH15 đã bãi bỏ tử hình với Điều 353 và Điều 354 BLHS; "
        "Nghị định 144/2021/NĐ-CP đã được thay thế bởi Nghị định 282/2025/NĐ-CP.\n"
        f"{rubric}\n\n[CĂN CỨ TRUY XUẤT]\n{evidence_block}{anchor_block}"
    )

    messages: list[ChatMessage] = [ChatMessage(role="system", content=system_content)]
    for turn in history:
        role = turn.get("role", "")
        content = turn.get("content", "")
        if role in ("user", "assistant") and content.strip():
            messages.append(ChatMessage(role=role, content=content))
    messages.append(ChatMessage(role="user", content=query))
    return messages


def _synthesize_vppl_elements(query: str) -> str:
    folded = fold_vietnamese_accents(query)

    # Check non-VPPL exclusion grounds (Art. 20, 21, 22, 23 BLHS 2015)
    is_mental_disorder = any(
        k in folded
        for k in ("tam than", "mat kha nang nhan thuc", "dieu 21", "khong co nang luc tnhs")
    )
    is_self_defense = any(
        k in folded
        for k in ("phong ve chinh dang", "tu ve chinh dang", "dieu 22", "chong tra can thiet")
    )
    is_necessity = any(k in folded for k in ("tinh the cap thiet", "dieu 23"))
    is_unexpected_event = any(k in folded for k in ("su kien bat ngo", "dieu 20"))
    excluded = is_mental_disorder or is_self_defense or is_necessity or is_unexpected_event

    omission = any(
        k in folded for k in ("khong cuu giup", "bo mac", "khong khai bao", "khong dong")
    )
    action_form = "không hành động" if omission else "hành động"

    if is_mental_disorder:
        excl_reason = (
            "Chủ thể mắc bệnh tâm thần hoặc bệnh khác làm mất khả năng nhận thức "
            "hoặc điều khiển hành vi (Điều 21 BLHS 2015) nên KHÔNG có năng lực "
            "trách nhiệm pháp lý và KHÔNG có lỗi."
        )
        stat_basis = "Điều 21 Bộ luật Hình sự 2015"
    elif is_self_defense:
        excl_reason = (
            "Hành vi thuộc phòng vệ chính đáng nhằm chống trả lại một cách cần thiết "
            "người đang xâm phạm lợi ích hợp pháp (Điều 22 BLHS 2015) nên KHÔNG trái pháp luật."
        )
        stat_basis = "Điều 22 Bộ luật Hình sự 2015"
    elif is_necessity:
        excl_reason = (
            "Hành vi thực hiện trong tình thế cấp thiết (Điều 23 BLHS 2015), "
            "gây thiệt hại nhỏ hơn thiệt hại cần ngăn ngừa nên được loại trừ TNPL."
        )
        stat_basis = "Điều 23 Bộ luật Hình sự 2015"
    elif is_unexpected_event:
        excl_reason = (
            "Hậu quả xảy ra thuộc sự kiện bất ngờ (Điều 20 BLHS 2015), "
            "chủ thể không thể thấy trước hoặc không buộc phải thấy trước."
        )
        stat_basis = "Điều 20 Bộ luật Hình sự 2015"
    else:
        excl_reason = ""
        stat_basis = ""

    if excluded:
        lawfulness_note = (
            f"Không trái pháp luật hình sự do được loại trừ theo {stat_basis}"
            if (is_self_defense or is_necessity)
            else "Có hành vi gây thiệt hại thực tế nhưng thiếu dấu hiệu cấu thành VPPL"
        )
        return (
            "### Phần 1: Xác định hành vi có phải Vi phạm pháp luật (VPPL) không\n"
            f"- **Hành vi xác định & dạng thức:** Chủ thể thực hiện hành vi dưới dạng thức "
            f"**{action_form}**.\n"
            f"- **Tính trái pháp luật:** {lawfulness_note}.\n"
            "- **Yếu tố lỗi:** Không thỏa mãn yếu tố lỗi cấu thành VPPL.\n"
            f"- **Năng lực trách nhiệm pháp lý:** {excl_reason}\n"
            "=> **Kết luận Phần 1:** Hành vi trên **KHÔNG cấu thành Vi phạm pháp luật**.\n\n"
            "### Phần 2: Phân tích Cấu thành (4 mặt)\n"
            "1. **Mặt khách quan:** Có biểu hiện hành vi và thiệt hại thực tế nêu trong "
            "tình huống, tuy nhiên thiếu tính trái pháp luật hoặc thiếu điều kiện truy cứu.\n"
            "2. **Mặt chủ quan:**\n"
            "   - **Về lý trí:** Không nhận thức được tính chất nguy hiểm cho xã hội của "
            "hành vi (hoặc nhận thức nhằm bảo vệ lợi ích hợp pháp trong tình huống loại trừ).\n"
            "   - **Về ý chí:** Không có sự lựa chọn xử sự trái pháp luật với thái độ cố ý/vô ý.\n"
            "3. **Chủ thể:** Không thỏa mãn điều kiện chủ thể hoặc thuộc trường hợp loại trừ.\n"
            "4. **Khách thể:** Quan hệ xã hội được pháp luật bảo vệ "
            "(tính mạng, sức khỏe, tài sản).\n\n"
            "### Phần 3: Xác định Loại vi phạm pháp luật\n"
            f"- **Kết luận:** **Không cấu thành vi phạm pháp luật** ({stat_basis}); "
            "không phát sinh trách nhiệm hình sự đối với chủ thể."
        )

    is_unintentional = "vo y" in folded
    if is_unintentional:
        ly_tri = (
            "Chủ thể không thấy trước hậu quả nguy hiểm cho xã hội mà hành vi có thể "
            "gây ra (hoặc thấy trước nhưng tin rằng hậu quả đó sẽ không xảy ra)."
        )
        y_chi = (
            "Chủ thể không mong muốn, cũng không bỏ mặc cho hậu quả thiệt hại xảy ra (lỗi vô ý)."
        )
    else:
        ly_tri = (
            "Chủ thể nhận thức rõ tính chất nguy hiểm cho xã hội của hành vi và "
            "thấy trước hậu quả thiệt hại tất yếu hoặc có thể xảy ra."
        )
        y_chi = (
            "Chủ thể mong muốn hậu quả xảy ra hoặc có ý thức bỏ mặc cho hậu quả xảy ra (lỗi cố ý)."
        )

    if any(
        k in folded
        for k in ("giet nguoi", "cuop", "trom", "thuong tich", "hinh su", "dieu 123", "dieu 173")
    ):
        v_type = "Vi phạm pháp luật Hình sự (tội phạm)."
    elif any(k in folded for k in ("hop dong", "boi thuong", "dan su", "vay")):
        v_type = "Vi phạm pháp luật Dân sự."
    else:
        v_type = "Vi phạm pháp luật Hành chính hoặc Hình sự tùy theo tính chất, mức độ hậu quả."

    return (
        "### Phần 1: Xác định hành vi có phải Vi phạm pháp luật (VPPL) không\n"
        f"- **Hành vi xác định & dạng thức:** Chủ thể có hành vi xác định biểu hiện "
        f"ra bên ngoài dưới dạng thức **{action_form}**.\n"
        "- **Tính trái pháp luật:** Hành vi xâm phạm trực tiếp quy tắc xử sự bắt buộc.\n"
        "- **Lỗi:** Chủ thể có thái độ tâm lý có lỗi tại thời điểm thực hiện hành vi.\n"
        "- **Năng lực trách nhiệm pháp lý:** Chủ thể đạt độ tuổi luật định và có khả năng "
        "nhận thức, điều khiển hành vi.\n"
        "=> **Kết luận Phần 1:** Hành vi trên **LÀ Vi phạm pháp luật**.\n\n"
        "### Phần 2: Phân tích Cấu thành Vi phạm pháp luật (4 mặt)\n"
        "1. **Mặt khách quan:** Bao gồm hành vi trái pháp luật, hậu quả thiệt hại cho xã hội, "
        "mối quan hệ nhân quả giữa hành vi và hậu quả.\n"
        "2. **Mặt chủ quan:**\n"
        f"   - **Về lý trí:** {ly_tri}\n"
        f"   - **Về ý chí:** {y_chi}\n"
        "3. **Chủ thể:** Cá nhân/tổ chức có năng lực trách nhiệm pháp lý tương ứng.\n"
        "4. **Khách thể:** Quyền và lợi ích hợp pháp cụ thể được pháp luật bảo vệ "
        "(tính mạng, sức khỏe, tài sản hoặc trật tự quản lý nhà nước).\n\n"
        "### Phần 3: Xác định Loại vi phạm pháp luật\n"
        f"- **Loại vi phạm:** {v_type}"
    )


def synthesize_deterministic_answer(
    *,
    query: str,
    study_mode: StudyMode,
    archetype: ExamArchetype,
    corpus_hits: list[CorpusSearchHit],
    curriculum_hits: list[CurriculumSearchHit],
    inheritance_result: InheritanceSolverResult | None = None,
    criminal_age_result: CriminalAgeResult | None = None,
) -> tuple[str, str]:
    """Generate transparent deterministic grounded answer and trace (raw_llm_used=false)."""
    reasoning = (
        f"[Chế độ: {study_mode.value} | Dạng bài: {archetype.value}] "
        "Tổng hợp từ bộ giải tất định và dữ liệu luật 2025-2026 trên PostgreSQL."
    )

    if (
        study_mode == StudyMode.FLEXIBLE_LEGAL_QA
        and inheritance_result is None
        and criminal_age_result is None
    ):
        if not corpus_hits and not curriculum_hits:
            return (
                "Hiện chưa tìm thấy quy phạm trực tiếp phù hợp trong kho văn bản "
                "pháp luật 2025-2026 cho câu hỏi này. "
                "Vui lòng nêu rõ tên văn bản hoặc số Điều/Khoản cần tra cứu.",
                reasoning,
            )
        lines: list[str] = []
        for hit in corpus_hits[:4]:
            loc = hit.clause_path or hit.article_code
            lines.append(f"- **{hit.law_code} — Điều {hit.article_number} ({loc}):** {hit.snippet}")
            if hit.temporal_warning:
                lines.append(f"  - *Lưu ý hiệu lực:* {hit.temporal_warning.message}")
        for unit in curriculum_hits[:2]:
            lines.append(f"- **Giáo trình ({unit.section_title}):** {unit.content}")
        return "\n".join(lines), reasoning

    if archetype == ExamArchetype.CIVIL_INHERIT and inheritance_result is not None:
        lines = [
            "### Bài giải chia thừa kế theo 5 bước (BLDS 2015)",
            *inheritance_result.steps,
            "",
            "### Bảng tổng kết phân bổ di sản",
            "| Người hưởng | Quan hệ | Tỷ lệ | Số tiền (VNĐ) | Căn cứ pháp lý |",
            "| :--- | :--- | :---: | :---: | :--- |",
        ]
        for alloc in inheritance_result.allocations:
            basis = "; ".join(alloc.legal_basis)
            lines.append(
                f"| {alloc.heir_name} | {alloc.relation.value} | {alloc.exact_fraction} "
                f"| {alloc.amount_vnd:,} đ | {basis} |"
            )
        if inheritance_result.state_escheat_622_vnd > 0:
            escheat_vnd = inheritance_result.state_escheat_622_vnd
            lines.append(
                f"| Nhà nước (Điều 622 BLDS 2015) | Di sản không người thừa kế | 1 "
                f"| {escheat_vnd:,} đ | Điều 622 BLDS 2015 |"
            )
        lines.append("")
        lines.append(f"**Căn cứ áp dụng:** {', '.join(inheritance_result.citations)}.")
        return "\n".join(lines), reasoning

    if archetype == ExamArchetype.CRIMINAL_AGE and criminal_age_result is not None:
        if criminal_age_result.art_417_applied and criminal_age_result.art_417_rule:
            art417_line = (
                "1. **Bước 1 (Xác định tuổi theo Điều 417 BLTTHS 2015):** "
                f"{criminal_age_result.art_417_rule} -> "
                f"Tuổi tính được: {criminal_age_result.age_years} tuổi."
            )
        else:
            art417_line = (
                f"1. **Bước 1 (Xác định tuổi):** Chủ thể {criminal_age_result.subject_name} "
                f"có độ tuổi là {criminal_age_result.age_years} tuổi khi thực hiện hành vi."
            )
        verdict = (
            "**PHẢI chịu trách nhiệm hình sự**"
            if criminal_age_result.liable_for_criminal_responsibility
            else "**KHÔNG phải chịu trách nhiệm hình sự**"
        )
        clause_note = (
            f" (tra cứu từ {criminal_age_result.source_clause_path})"
            if criminal_age_result.source_clause_path
            else ""
        )
        sev_val = criminal_age_result.severity_resolved.value
        answer = (
            "### Bài giải xác định tuổi chịu Trách nhiệm hình sự\n"
            f"{art417_line}\n"
            f"2. **Bước 2 (Phân loại tội phạm theo Điều 9 BLHS 2015):** "
            f"Mức độ tội phạm là `{sev_val}`{clause_note}.\n"
            f"3. **Bước 3 (Đối chiếu Điều 12 BLHS 2015):** "
            f"{criminal_age_result.reasoning_summary}\n\n"
            f"**Kết luận:** {verdict}.\n"
            f"**Căn cứ pháp lý:** {', '.join(criminal_age_result.applicable_articles)}."
        )
        return answer, reasoning

    if archetype == ExamArchetype.VPPL_ELEMENTS:
        return _synthesize_vppl_elements(query), reasoning

    # Grounded summary for TRUE_FALSE, QPPL_STRUCTURE, QHPL_STRUCTURE, GENERAL_THEORY
    parts: list[str] = []
    if archetype == ExamArchetype.TRUE_FALSE:
        folded = fold_vietnamese_accents(query)
        is_universal_trap = bool(re.search(r"\b(moi|tat ca|luon luon|duy nhat)\b", folded))
        verdict_line = (
            "**SAI.**" if is_universal_trap else "**CẦN ĐỐI CHIẾU CỤ THỂ THEO QUY ĐỊNH HIỆN HÀNH.**"
        )
        parts.append(verdict_line)

    if corpus_hits:
        parts.append("**Căn cứ pháp luật truy xuất (2025-2026):**")
        for hit in corpus_hits[:4]:
            warn = f" (Lưu ý: {hit.temporal_warning.message})" if hit.temporal_warning else ""
            parts.append(f"- {hit.law_code} Điều {hit.article_number}: {hit.snippet}{warn}")
    if curriculum_hits:
        parts.append("\n**Tài liệu giáo trình liên quan:**")
        for unit in curriculum_hits[:2]:
            parts.append(f"- {unit.section_title}: {unit.content}")

    if not parts:
        parts.append(
            "Chưa cấu hình khóa API LLM ngoài và chưa tìm thấy "
            "đoạn trích khớp trực tiếp trong kho dữ liệu."
        )
    return "\n".join(parts), reasoning


def build_self_repair_answer(
    *,
    original_answer: str,
    audit: GuardrailAuditResult,
    symbolic_anchor: dict[str, Any] | None,
) -> str:
    """Fast (<2ms) deterministic repair removing CJK leaks and enforcing anchor/citation safety."""
    repaired = sanitize_cjk_leaks(original_answer)

    notes: list[str] = []
    if audit.has_cjk_leak:
        notes.append("Đã loại bỏ ký tự ngôn ngữ lạ khỏi câu trả lời.")
    if audit.unverified_citations:
        notes.append(
            "Lưu ý kiểm chứng: Các trích dẫn sau chưa được xác thực trong CSDL: "
            + ", ".join(audit.unverified_citations)
            + "."
        )
    if audit.superseded_warnings:
        notes.extend(audit.superseded_warnings)
    if not audit.anchor_consistent and audit.anchor_discrepancies:
        notes.extend(audit.anchor_discrepancies)
        if symbolic_anchor and symbolic_anchor.get("verdict"):
            notes.append(f"Kết luận chuẩn xác từ bộ giải tất định: {symbolic_anchor['verdict']}")

    if notes:
        repaired = (
            repaired.rstrip()
            + "\n\n---\n**Hiệu chỉnh tự động từ Guardrail:**\n"
            + "\n".join(f"- {n}" for n in notes)
        )
    return repaired
