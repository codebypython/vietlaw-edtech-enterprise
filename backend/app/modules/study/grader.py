"""STUDENT_DRAFT_GRADER: Evaluates drafts vs DUT Barem, Symbolic solvers, and 2025-2026 laws."""

from __future__ import annotations

import re
from typing import Any, Literal
from uuid import UUID

from app.modules.corpus.text_normalizer import fold_vietnamese_accents
from app.modules.guardrail.schemas import CitationVerificationStatus, GuardrailAuditResult
from app.modules.guardrail.service import GuardrailService
from app.modules.study.mode_router import ExamArchetype
from app.modules.study.schemas import RubricCriterionScore, StudyGradeResponse
from app.modules.symbolic.schemas import CriminalAgeResult, InheritanceSolverResult


def grade_student_draft_deterministic(
    *,
    submission_id: UUID,
    question: str,
    student_draft: str,
    rubric_hint: str | None,
    archetype: ExamArchetype,
    guardrail_service: GuardrailService,
    inheritance_result: InheritanceSolverResult | None = None,
    criminal_age_result: CriminalAgeResult | None = None,
    symbolic_anchor: dict[str, Any] | None = None,
    telemetry: dict[str, Any] | None = None,
) -> StudyGradeResponse:
    """Score a student draft on a 10-point Barem scale and detect legal/rubric defects."""
    audit: GuardrailAuditResult = guardrail_service.audit_text(
        text=student_draft,
        symbolic_anchor=symbolic_anchor,
    )
    folded_draft = fold_vietnamese_accents(student_draft)
    draft_low = student_draft.lower()

    errors_detected: list[str] = []
    missing_elements: list[str] = []
    suggestions: list[str] = []

    # Criterion 1: Structure & Barem completeness (2.5 pts)
    c1_score = 2.5
    c1_status: Literal["PASS", "PARTIAL", "MISSING", "ERROR"] = "PASS"
    c1_comment = "Bố cục bài làm rõ ràng."

    if archetype == ExamArchetype.VPPL_ELEMENTS:
        has_p1 = any(
            k in folded_draft for k in ("phan 1", "xac dinh vppl", "vi pham phap luat", "hanh vi")
        )
        has_p2 = any(k in folded_draft for k in ("phan 2", "cau thanh", "khach quan", "chu quan"))
        has_p3 = any(
            k in folded_draft for k in ("phan 3", "loai vi pham", "hinh su", "hanh chinh", "dan su")
        )
        missing_parts = sum(1 for flag in (has_p1, has_p2, has_p3) if not flag)
        if missing_parts > 0:
            c1_score = max(0.5, 2.5 - 0.8 * missing_parts)
            c1_status = "PARTIAL"
            c1_comment = (
                "Bài làm chưa chia đủ 3 phần chuẩn Barem VPPL "
                "(Xác định VPPL -> Cấu thành 4 mặt -> Loại vi phạm)."
            )
            missing_elements.append("Thiếu cấu trúc đầy đủ 3 phần của bài tập VPPL.")
    elif archetype == ExamArchetype.CIVIL_INHERIT:
        has_net = any(k in folded_draft for k in ("di san rong", "di san"))
        has_table = any(k in folded_draft for k in ("tong ket", "moi nguoi", "nhan duoc"))
        if not (has_net and has_table):
            c1_score = 1.5
            c1_status = "PARTIAL"
            c1_comment = (
                "Cần trình bày đủ lộ trình xác định di sản ròng và bảng tổng kết từng người hưởng."
            )
            missing_elements.append("Thiếu bước tính di sản ròng hoặc bảng tổng kết chia di sản.")
    elif archetype == ExamArchetype.TRUE_FALSE:
        first_line = folded_draft.splitlines()[0] if folded_draft.splitlines() else ""
        if not re.search(r"\b(dung|sai)\b", first_line):
            c1_score = 1.2
            c1_status = "PARTIAL"
            c1_comment = "Bài nhận định Đúng/Sai phải khẳng định ĐÚNG hoặc SAI ngay dòng đầu tiên."
            missing_elements.append("Thiếu kết luận ĐÚNG/SAI dứt khoát ở dòng đầu tiên.")

    # Criterion 2: Core substantive legal elements (3.0 pts)
    c2_score = 3.0
    c2_status: Literal["PASS", "PARTIAL", "MISSING", "ERROR"] = "PASS"
    c2_comment = "Đã phân tích đúng trọng tâm lý luận và dữ kiện."

    if archetype == ExamArchetype.VPPL_ELEMENTS:
        has_ly_tri = "ly tri" in folded_draft
        has_y_chi = "y chi" in folded_draft
        if not has_ly_tri or not has_y_chi:
            deduct = (1.0 if not has_ly_tri else 0.0) + (1.0 if not has_y_chi else 0.0)
            c2_score = max(0.5, 3.0 - deduct)
            c2_status = "PARTIAL"
            missing_items: list[str] = []
            if not has_ly_tri:
                missing_items.append("Lý trí")
                missing_elements.append("Thiếu phân tích yếu tố Lý trí trong Mặt chủ quan (lỗi).")
            if not has_y_chi:
                missing_items.append("Ý chí")
                missing_elements.append("Thiếu phân tích yếu tố Ý chí trong Mặt chủ quan (lỗi).")
            c2_comment = f"Mặt chủ quan chưa tách bạch và phân tích rõ: {', '.join(missing_items)}."
            suggestions.append(
                "Trong Mặt chủ quan, cần tách thành 2 ý độc lập: 'Về lý trí' "
                "(nhận thức tính chất hành vi/hậu quả) và 'Về ý chí' "
                "(mong muốn hay bỏ mặc hậu quả)."
            )
    elif archetype == ExamArchetype.CIVIL_INHERIT and inheritance_result is not None:
        if inheritance_result.art_644_applied and "644" not in folded_draft:
            c2_score = 1.5
            c2_status = "PARTIAL"
            c2_comment = "Bỏ sót việc kiểm tra kỷ phần bắt buộc 2/3 theo Điều 644 BLDS 2015."
            missing_elements.append(
                "Thiếu bước kiểm tra người thừa kế không phụ thuộc nội dung di chúc (Điều 644)."
            )
        elif not inheritance_result.art_644_applied and re.search(r"\bdieu\s+644\b", folded_draft):
            c2_score = 1.5
            c2_status = "ERROR"
            c2_comment = (
                "Chia thuần theo pháp luật không phát sinh trích kỷ phần bắt buộc Điều 644."
            )
            errors_detected.append(
                "Viện dẫn nhầm Điều 644 BLDS 2015 trong trường hợp chia thừa kế theo pháp luật."
            )
    elif archetype == ExamArchetype.CRIMINAL_AGE and criminal_age_result is not None:
        if "dieu 9" not in folded_draft or "dieu 12" not in folded_draft:
            c2_score = 1.5
            c2_status = "PARTIAL"
            c2_comment = (
                "Thiếu đối chiếu đầy đủ giữa Điều 9 (phân loại tội phạm) và Điều 12 BLHS 2015."
            )
            missing_elements.append(
                "Thiếu phân loại tội phạm theo Điều 9 hoặc viện dẫn Điều 12 BLHS 2015."
            )
        if criminal_age_result.art_417_applied and "417" not in folded_draft:
            c2_score = max(1.0, c2_score - 0.8)
            c2_status = "PARTIAL"
            missing_elements.append(
                "Thiếu áp dụng nguyên tắc có lợi theo Điều 417 BLTTHS 2015 "
                "khi thiếu ngày/tháng sinh."
            )

    # Criterion 3: Statutory citation & 2025-2026 temporal validity (2.5 pts)
    c3_score = 2.5
    c3_status: Literal["PASS", "PARTIAL", "MISSING", "ERROR"] = "PASS"
    c3_comment = "Trích dẫn pháp luật chính xác và còn hiệu lực."

    superseded_cits = [
        c for c in audit.citations if c.status == CitationVerificationStatus.WARN_SUPERSEDED
    ]
    unverified_cits = [
        c
        for c in audit.citations
        if c.status
        in (
            CitationVerificationStatus.UNVERIFIED_CLAUSE,
            CitationVerificationStatus.UNVERIFIED_ARTICLE,
        )
    ]

    if superseded_cits:
        c3_score = max(0.5, c3_score - 1.2 * len(superseded_cits))
        c3_status = "ERROR"
        for c in superseded_cits:
            msg = (
                c.temporal_warning.message
                if c.temporal_warning
                else f"Văn bản {c.law_code} đã hết hiệu lực."
            )
            errors_detected.append(msg)
            if c.superseded_by_code:
                suggestions.append(
                    f"Thay thế trích dẫn {c.law_code} bằng văn bản "
                    f"đang có hiệu lực {c.superseded_by_code}."
                )

    if unverified_cits:
        c3_score = max(0.0, c3_score - 0.8 * len(unverified_cits))
        c3_status = "ERROR"
        for c in unverified_cits:
            errors_detected.append(c.detail)

    for disc in audit.anchor_discrepancies:
        if "86/2025/QH15" in disc:
            c3_score = max(0.0, c3_score - 1.5)
            c3_status = "ERROR"
            errors_detected.append(disc)
            suggestions.append(
                "Cập nhật theo Luật số 86/2025/QH15 (hiệu lực 01/07/2025): đã bãi bỏ "
                "hình phạt tử hình tại Điều 353 và Điều 354 BLHS, mức cao nhất là tù chung thân."
            )

    if c3_status == "ERROR":
        c3_comment = (
            "Phát hiện lỗi trích dẫn văn bản hết hiệu lực, quy định đã sửa đổi "
            "2025-2026 hoặc sai Khoản/Điều."
        )

    # Criterion 4: Final verdict / numeric accuracy (2.0 pts)
    c4_score = 2.0
    c4_status: Literal["PASS", "PARTIAL", "MISSING", "ERROR"] = "PASS"
    c4_comment = "Kết luận khớp với đáp án pháp lý chuẩn."

    if not audit.anchor_consistent and audit.anchor_discrepancies:
        c4_score = 0.0
        c4_status = "ERROR"
        for disc in audit.anchor_discrepancies:
            if disc not in errors_detected:
                errors_detected.append(disc)
        c4_comment = (
            "Kết luận trong bài làm trái ngược với kết luận tất định của quy phạm pháp luật."
        )

    if (
        archetype == ExamArchetype.CIVIL_INHERIT
        and inheritance_result is not None
        and inheritance_result.net_estate_vnd > 0
    ):
        # Check whether net estate appears in draft when numeric output is expected
        net_million = inheritance_result.net_estate_vnd // 1_000_000
        if net_million > 0 and str(net_million) not in re.sub(r"[.,\s]", "", draft_low):
            net_bil = inheritance_result.net_estate_vnd / 1_000_000_000
            bil_str = f"{net_bil:g}".replace(".", ",")
            if bil_str not in draft_low and f"{net_bil:g}" not in draft_low:
                c4_score = min(c4_score, 1.0)
                if c4_status == "PASS":
                    c4_status = "PARTIAL"
                net_fmt = f"{inheritance_result.net_estate_vnd:,}"
                c4_comment = f"Kiểm tra lại giá trị di sản ròng (đáp án chuẩn: {net_fmt} đ)."
                suggestions.append(
                    f"Tính lại bước xác định di sản ròng: giá trị đúng là {net_fmt} đồng."
                )

    if rubric_hint and rubric_hint.strip():
        suggestions.append(f"Đối chiếu thêm tiêu chí giảng viên gợi ý: {rubric_hint.strip()}")

    criteria = [
        RubricCriterionScore(
            criterion="Cấu trúc & phương pháp trình bày",
            max_points=2.5,
            awarded_points=round(c1_score, 2),
            status=c1_status,
            comment=c1_comment,
        ),
        RubricCriterionScore(
            criterion="Phân tích yếu tố cấu thành & căn cứ nội dung",
            max_points=3.0,
            awarded_points=round(c2_score, 2),
            status=c2_status,
            comment=c2_comment,
        ),
        RubricCriterionScore(
            criterion="Độ chính xác trích dẫn & Hiệu lực pháp luật 2025-2026",
            max_points=2.5,
            awarded_points=round(c3_score, 2),
            status=c3_status,
            comment=c3_comment,
        ),
        RubricCriterionScore(
            criterion="Kết luận pháp lý & số liệu tất định",
            max_points=2.0,
            awarded_points=round(c4_score, 2),
            status=c4_status,
            comment=c4_comment,
        ),
    ]
    total_score = round(sum(c.awarded_points for c in criteria), 2)

    fb_lines = [
        f"### Kết quả Chấm & Chữa Bài Nháp ({archetype.value}): **{total_score:.2f} / 10.00 điểm**",
        "",
        "| Tiêu chí Barem | Điểm đạt | Tối đa | Trạng thái | Nhận xét |",
        "| :--- | :---: | :---: | :---: | :--- |",
    ]
    for crit in criteria:
        fb_lines.append(
            f"| {crit.criterion} | {crit.awarded_points:.2f} | {crit.max_points:.2f} "
            f"| {crit.status} | {crit.comment} |"
        )
    if errors_detected:
        fb_lines.append("\n**Lỗi sai nghiêm trọng cần khắc phục:**")
        fb_lines.extend(f"- {e}" for e in errors_detected)
    if missing_elements:
        fb_lines.append("\n**Ý còn thiếu theo Barem:**")
        fb_lines.extend(f"- {m}" for m in missing_elements)
    if suggestions:
        fb_lines.append("\n**Gợi ý sửa bài:**")
        fb_lines.extend(f"- {s}" for s in suggestions)

    return StudyGradeResponse(
        submission_id=submission_id,
        archetype_mode=archetype,
        total_score=total_score,
        max_score=10.0,
        criteria=criteria,
        errors_detected=errors_detected,
        missing_elements=missing_elements,
        suggestions=suggestions,
        citation_audit=audit,
        feedback_markdown="\n".join(fb_lines),
        telemetry=telemetry or {},
    )
