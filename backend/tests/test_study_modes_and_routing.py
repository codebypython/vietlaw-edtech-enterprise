"""Tests for NFC routing, 3 pedagogical modes, VPPL exclusions, and Draft Grader."""

from __future__ import annotations

from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.models.study_workspace import StudentSubmission
from app.modules.sessions.schemas import StudyMode
from app.modules.study.mode_router import ExamArchetype, detect_exam_archetype
from tests.conftest import unique_email


def test_accented_nfc_routing_prevents_qppl_collision() -> None:
    """'gia đình' and 'theo quy định của pháp luật' must NOT hijack into QPPL_STRUCTURE."""
    arch_family = detect_exam_archetype(
        "Quyền và nghĩa vụ tài sản giữa vợ và chồng theo Luật Hôn nhân và gia đình 2014 là gì?",
        study_mode=StudyMode.EXAM_BAREM_SOLVER,
    )
    assert arch_family != ExamArchetype.QPPL_STRUCTURE

    arch_labor = detect_exam_archetype(
        "Điều kiện đơn phương chấm dứt hợp đồng lao động theo quy định của pháp luật là gì?",
        study_mode=StudyMode.EXAM_BAREM_SOLVER,
    )
    assert arch_labor != ExamArchetype.QPPL_STRUCTURE

    arch_qppl = detect_exam_archetype(
        "Phân tích giả định, quy định và chế tài của Khoản 1 Điều 173 Bộ luật Hình sự 2015.",
        study_mode=StudyMode.EXAM_BAREM_SOLVER,
    )
    assert arch_qppl == ExamArchetype.QPPL_STRUCTURE


@pytest.mark.asyncio
async def test_three_pedagogical_modes_and_vppl_exclusions(
    client: AsyncClient,
    cleanup_registry: dict[str, list[str]],
) -> None:
    """Verify EXAM_BAREM_SOLVER, STUDENT_DRAFT_GRADER, and FLEXIBLE_LEGAL_QA end-to-end."""
    assert (
        await client.post(
            "/api/v1/study/chat",
            json={"query": "Thử nghiệm không JWT"},
        )
    ).status_code == 401
    assert (
        await client.post(
            "/api/v1/study/grade",
            json={"question": "Câu hỏi", "student_draft": "Bài làm nháp"},
        )
    ).status_code == 401

    email = unique_email("modes")
    cleanup_registry["emails"].append(email)
    reg = await client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "password": "StrongPassword123",
            "full_name": "Sinh viên Test Chế độ",
        },
    )
    assert reg.status_code == 201
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

    # 1. EXAM_BAREM_SOLVER — VPPL positive case (requires Lý trí + Ý chí)
    r_vppl = await client.post(
        "/api/v1/study/chat",
        headers=headers,
        json={
            "query": (
                "Phân tích cấu thành vi phạm pháp luật khi A cố ý trộm cắp xe máy "
                "trị giá 30 triệu đồng."
            ),
            "study_mode": "EXAM_BAREM_SOLVER",
        },
    )
    assert r_vppl.status_code == 200
    d_vppl = r_vppl.json()
    assert d_vppl["archetype_mode"] == "VPPL_ELEMENTS"
    assert d_vppl["telemetry"]["raw_llm_used"] is False
    assert "Về lý trí" in d_vppl["answer"]
    assert "Về ý chí" in d_vppl["answer"]

    # 2. EXAM_BAREM_SOLVER — VPPL non-violation exclusion case (Art. 21 mental disorder)
    r_excl = await client.post(
        "/api/v1/study/chat",
        headers=headers,
        json={
            "query": (
                "Phân tích cấu thành vi phạm pháp luật khi anh B mắc bệnh tâm thần "
                "(Điều 21 BLHS) đập phá tài sản."
            ),
            "study_mode": "EXAM_BAREM_SOLVER",
        },
    )
    assert r_excl.status_code == 200
    assert "KHÔNG cấu thành Vi phạm pháp luật" in r_excl.json()["answer"]

    # 3. STUDENT_DRAFT_GRADER — catches missing Ý chí, ND 144/2021, and Art. 353
    r_grade = await client.post(
        "/api/v1/study/grade",
        headers=headers,
        json={
            "question": (
                "Phân tích cấu thành vi phạm pháp luật và xử lý hành vi tham ô tài sản "
                "theo Điều 353 BLHS 2015."
            ),
            "archetype_mode": "VPPL_ELEMENTS",
            "student_draft": (
                "Phần 1: Hành vi là vi phạm pháp luật.\n"
                "Phần 2: Mặt khách quan có hành vi chiếm đoạt. "
                "Mặt chủ quan: Về lý trí chủ thể biết hành vi nguy hiểm. "
                "Phần 3: Vi phạm hành chính theo Nghị định 144/2021/NĐ-CP và có thể "
                "áp dụng hình phạt tử hình theo Điều 353 BLHS."
            ),
        },
    )
    assert r_grade.status_code == 200
    graded = r_grade.json()
    assert graded["total_score"] < 7.0
    assert any("Ý chí" in item for item in graded["missing_elements"])
    assert any(
        "ND2822025" in err or "144/2021" in err or "ND1442021" in err
        for err in graded["errors_detected"]
    )
    assert any("86/2025/QH15" in err for err in graded["errors_detected"])

    # Verify persisted StudentSubmission in PostgreSQL via app lifespan session_factory
    transport_app = client._transport.app  # type: ignore[attr-defined]
    async with transport_app.state.db_session_factory() as db_sess:
        sub = (
            await db_sess.execute(
                select(StudentSubmission).where(
                    StudentSubmission.id == UUID(graded["submission_id"])
                )
            )
        ).scalar_one_or_none()
        assert sub is not None

    # 4. FLEXIBLE_LEGAL_QA — concise statutory lookup without forcing 3-part academic headings
    r_qa = await client.post(
        "/api/v1/study/chat",
        headers=headers,
        json={
            "query": (
                "Thời hiệu khởi kiện thừa kế bất động sản theo Bộ luật Dân sự 2015 "
                "là bao lâu?"
            ),
            "study_mode": "FLEXIBLE_LEGAL_QA",
        },
    )
    assert r_qa.status_code == 200
    d_qa = r_qa.json()
    assert d_qa["study_mode"] == "FLEXIBLE_LEGAL_QA"
    assert "Phần 1:" not in d_qa["answer"]
    assert "623" in d_qa["answer"]
