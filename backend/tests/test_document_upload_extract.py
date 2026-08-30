"""Tests for exam document upload & extraction (.txt, .docx, .pdf, OCR repair, limits)."""

from __future__ import annotations

import io
import os

import pytest
from docx import Document as DocxDocument
from httpx import AsyncClient
from pypdf import PdfWriter


def _build_minimal_pdf_with_text(lines: list[str]) -> bytes:
    """Build a valid single-page PDF 1.4 containing real ASCII text operators (no images)."""
    text_cmds = ["BT", "/F1 12 Tf", "50 750 Td"]
    for idx, line in enumerate(lines):
        escaped = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        if idx == 0:
            text_cmds.append(f"({escaped}) Tj")
        else:
            text_cmds.append(f"0 -18 Td ({escaped}) Tj")
    text_cmds.append("ET")
    stream_bytes = "\n".join(text_cmds).encode("latin-1")

    objs: list[bytes] = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        (
            b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>\nendobj\n"
        ),
        b"4 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n",
        (
            f"5 0 obj\n<< /Length {len(stream_bytes)} >>\nstream\n".encode("ascii")
            + stream_bytes
            + b"\nendstream\nendobj\n"
        ),
    ]

    buf = io.BytesIO()
    buf.write(b"%PDF-1.4\n")
    offsets: list[int] = [0]
    for obj in objs:
        offsets.append(buf.tell())
        buf.write(obj)
    xref_pos = buf.tell()
    buf.write(f"xref\n0 {len(objs) + 1}\n".encode("ascii"))
    buf.write(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        buf.write(f"{off:010d} 00000 n \n".encode("ascii"))
    buf.write(
        f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode(
            "ascii"
        )
    )
    return buf.getvalue()


@pytest.mark.asyncio
async def test_document_upload_txt_docx_pdf_and_security_limits(client: AsyncClient) -> None:
    """Verify .txt/.docx/.pdf extraction, shared narrative retention, scanned PDF 422, and 413."""
    assert (
        await client.post(
            "/api/v1/study/extract-document",
            files={"file": ("exam.txt", b"Cau 1: Test", "text/plain")},
        )
    ).status_code == 401

    login = await client.post(
        "/api/v1/auth/login",
        json={
            "email": "student@vietlaw.edu.vn",
            "password": os.environ["SEED_DEFAULT_PASSWORD"],
        },
    )
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

    # 1. .txt with OCR glitch + shared case stem + 2 questions
    txt_body = (
        "Ông An và bà Bình có tài sản chung 2 tỷ đồng và có hai con thành niên là C1, C2.\n"
        "Phần I: Câu hỏi tự luận\n"
        "Câu 1: Nhậnđ ịnh sau đúng hay sai theo blds: Con dâu thuộc hàng thừa kế thứ nhất.\n"
        "Câu 2: Chia di sản của ông An theo đ iều 651 blds."
    ).encode()
    r_txt = await client.post(
        "/api/v1/study/extract-document",
        headers=headers,
        files={"file": ("de_thi.txt", txt_body, "text/plain")},
    )
    assert r_txt.status_code == 200
    d_txt = r_txt.json()
    assert d_txt["file_type"] == "txt"
    assert d_txt["questions_count"] == 2
    assert "Nhận định" in d_txt["normalized_text"]
    assert "Bộ luật Dân sự" in d_txt["normalized_text"]
    assert "Điều 651" in d_txt["normalized_text"]
    assert d_txt["shared_context"] is not None
    assert "Ông An và bà Bình" in d_txt["questions"][1]["full_prompt"]

    # 2. .docx generated in memory via python-docx
    docx_obj = DocxDocument()
    docx_obj.add_paragraph("Phần I: Bài tập tình huống")
    docx_obj.add_paragraph(
        "Câu 1: Phân tích cấu thành vi phạm pháp luật của hành vi trộm cắp tài sản."
    )
    docx_obj.add_paragraph("Câu 2: Nam 15 tuổi phạm tội giết người có phải chịu TNHS không?")
    docx_buf = io.BytesIO()
    docx_obj.save(docx_buf)

    r_docx = await client.post(
        "/api/v1/study/extract-document",
        headers=headers,
        files={
            "file": (
                "de_thi.docx",
                docx_buf.getvalue(),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
    )
    assert r_docx.status_code == 200
    d_docx = r_docx.json()
    assert d_docx["file_type"] == "docx"
    assert d_docx["questions_count"] == 2
    assert d_docx["questions"][0]["detected_archetype"] == "VPPL_ELEMENTS"
    assert d_docx["questions"][1]["detected_archetype"] == "CRIMINAL_AGE"

    # 3. .pdf with valid text stream
    pdf_bytes = _build_minimal_pdf_with_text(
        [
            "Ong A co tai san rieng 900 trieu dong va 2 con la C1, C2.",
            "Cau 1: Chia thua ke theo Dieu 651 BLDS 2015.",
            "Cau 2: M 15 tuoi pham toi giet nguoi Dieu 123 BLHS co chiu TNHS khong?",
        ]
    )
    r_pdf = await client.post(
        "/api/v1/study/extract-document",
        headers=headers,
        files={"file": ("de_thi.pdf", pdf_bytes, "application/pdf")},
    )
    assert r_pdf.status_code == 200
    d_pdf = r_pdf.json()
    assert d_pdf["file_type"] == "pdf"
    assert d_pdf["questions_count"] == 2
    assert "Ong A co tai san rieng" in d_pdf["questions"][0]["full_prompt"]

    # 4. Scanned / image-only blank PDF -> 422 SCANNED_IMAGE_PDF_UNSUPPORTED
    blank_writer = PdfWriter()
    blank_writer.add_blank_page(width=612, height=792)
    blank_buf = io.BytesIO()
    blank_writer.write(blank_buf)
    r_blank = await client.post(
        "/api/v1/study/extract-document",
        headers=headers,
        files={"file": ("scan.pdf", blank_buf.getvalue(), "application/pdf")},
    )
    assert r_blank.status_code == 422
    assert r_blank.json()["detail"]["error_code"] == "SCANNED_IMAGE_PDF_UNSUPPORTED"

    # 5. Unsupported extension & magic-byte spoof -> 422
    r_exe = await client.post(
        "/api/v1/study/extract-document",
        headers=headers,
        files={"file": ("malware.exe", b"MZ\x90\x00", "application/octet-stream")},
    )
    assert r_exe.status_code == 422

    r_spoof = await client.post(
        "/api/v1/study/extract-document",
        headers=headers,
        files={"file": ("fake.pdf", b"NOT_A_PDF_HEADER", "application/pdf")},
    )
    assert r_spoof.status_code == 422

    # 6. Oversized > 10 MB -> 413
    oversized = b"A" * (10 * 1024 * 1024 + 512)
    r_big = await client.post(
        "/api/v1/study/extract-document",
        headers=headers,
        files={"file": ("huge.txt", oversized, "text/plain")},
    )
    assert r_big.status_code == 413
    assert r_big.json()["detail"]["error_code"] == "FILE_TOO_LARGE"
