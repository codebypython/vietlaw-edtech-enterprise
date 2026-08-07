"""Safe exam parser (.txt, .md, .docx, .pdf) with async offload, anti-zip-bomb, and splitter."""

from __future__ import annotations

import asyncio
import io
import re
import zipfile
import zlib
from pathlib import Path
from typing import Literal

from docx import Document as DocxDocument
from fastapi import HTTPException, UploadFile, status
from pypdf import PdfReader

from app.modules.study.mode_router import ExamArchetype, detect_exam_archetype
from app.modules.study.ocr_normalizer import normalize_legal_ocr_and_abbreviations
from app.modules.study.schemas import DocumentExtractResponse, ExtractedQuestionItem

_ALLOWED_EXTENSIONS = frozenset({"txt", "md", "docx", "pdf"})
_MAX_DOCX_UNCOMPRESSED_BYTES = 50 * 1024 * 1024
_MAX_DOCX_ENTRIES = 2000
_MAX_PDF_PAGES = 500

_SECTION_HEADING_RE = re.compile(
    r"^(?:PHẦN|Phần|PHAN|Phan|CHƯƠNG|Chương|CHUONG|Chuong|BÀI|Bài|BAI|Bai)\s+"
    r"(?:[IVXLCDM]+|\d+)[^\n]*$",
    flags=re.MULTILINE,
)
_QUESTION_START_RE = re.compile(
    r"(?:^|\n)\s*(?:Câu|Cau|Bài\s+tập|Bai\s+tap)\s+(\d{1,2})\s*[:.)\-]\s*",
    flags=re.IGNORECASE,
)


async def read_upload_bounded(upload: UploadFile, max_bytes: int) -> bytes:
    """Read uploaded file in chunks and reject payloads exceeding max_bytes with HTTP 413."""
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await upload.read(256 * 1024)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail={
                    "error_code": "FILE_TOO_LARGE",
                    "message": (
                        "Uploaded file exceeds maximum allowed size of "
                        f"{max_bytes // (1024 * 1024)} MB."
                    ),
                },
            )
        chunks.append(chunk)
    raw = b"".join(chunks)
    if not raw:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "error_code": "EMPTY_FILE",
                "message": "Uploaded file is empty.",
            },
        )
    return raw


def _extract_txt_bytes(raw: bytes) -> str:
    if b"\x00" in raw:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "error_code": "UNSUPPORTED_FILE_FORMAT",
                "message": "Binary content is not valid for .txt/.md files.",
            },
        )
    for encoding in ("utf-8-sig", "utf-8", "cp1258", "latin-1"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise HTTPException(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        detail={
            "error_code": "INVALID_TEXT_ENCODING",
            "message": "Unable to decode text file using UTF-8.",
        },
    )


def _extract_docx_bytes(raw: bytes) -> str:
    if not raw.startswith(b"PK\x03\x04"):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "error_code": "UNSUPPORTED_FILE_FORMAT",
                "message": "File does not match DOCX (ZIP) magic bytes.",
            },
        )
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as zf:
            infos = zf.infolist()
            if len(infos) > _MAX_DOCX_ENTRIES:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail={
                        "error_code": "DOCX_ENTRY_LIMIT",
                        "message": "DOCX archive contains too many entries.",
                    },
                )
            names = {info.filename for info in infos}
            if "word/document.xml" not in names:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail={
                        "error_code": "INVALID_DOCX_ARCHIVE",
                        "message": "ZIP archive is missing word/document.xml.",
                    },
                )
            total_uncompressed = sum(max(0, info.file_size) for info in infos)
            if total_uncompressed > _MAX_DOCX_UNCOMPRESSED_BYTES:
                raise HTTPException(
                    status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                    detail={
                        "error_code": "DOCX_DECOMPRESSED_LIMIT",
                        "message": "DOCX uncompressed XML size exceeds safe limit.",
                    },
                )
            # Verify actual decompressed stream bytes against forged ZIP headers (Zip-Bomb guard)
            actual_bytes = 0
            for info in infos:
                if info.is_dir():
                    continue
                with zf.open(info, "r") as entry_fp:
                    while True:
                        chunk = entry_fp.read(65536)
                        if not chunk:
                            break
                        actual_bytes += len(chunk)
                        if actual_bytes > _MAX_DOCX_UNCOMPRESSED_BYTES:
                            raise HTTPException(
                                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                                detail={
                                    "error_code": "DOCX_DECOMPRESSED_LIMIT",
                                    "message": "DOCX uncompressed payload exceeds safe limit.",
                                },
                            )
    except HTTPException:
        raise
    except (zipfile.BadZipFile, zlib.error, EOFError, OSError, RuntimeError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "error_code": "UNSUPPORTED_FILE_FORMAT",
                "message": "Corrupted or encrypted DOCX archive.",
            },
        ) from exc

    try:
        doc = DocxDocument(io.BytesIO(raw))
        blocks: list[str] = []
        for para in doc.paragraphs:
            txt = para.text.strip()
            if txt:
                blocks.append(txt)
        for table in doc.tables:
            for row in table.rows:
                cells = [cell.text.strip() for cell in row.cells if cell.text.strip()]
                if cells:
                    blocks.append(" | ".join(cells))
        return "\n".join(blocks)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "error_code": "INVALID_DOCX_ARCHIVE",
                "message": f"Cannot parse DOCX document: {type(exc).__name__}",
            },
        ) from exc


def _extract_pdf_bytes(raw: bytes) -> str:
    if not raw.startswith(b"%PDF-"):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "error_code": "UNSUPPORTED_FILE_FORMAT",
                "message": "File does not match PDF (%PDF-) magic bytes.",
            },
        )
    try:
        reader = PdfReader(io.BytesIO(raw))
        if reader.is_encrypted:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail={
                    "error_code": "ENCRYPTED_PDF_UNSUPPORTED",
                    "message": "Password-protected or encrypted PDF documents are not supported.",
                },
            )
        if len(reader.pages) > _MAX_PDF_PAGES:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail={
                    "error_code": "PDF_PAGE_LIMIT_EXCEEDED",
                    "message": f"PDF exceeds maximum supported page count ({_MAX_PDF_PAGES}).",
                },
            )
        pages_text = [(page.extract_text() or "").strip() for page in reader.pages]
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "error_code": "INVALID_PDF_FILE",
                "message": f"Cannot parse PDF document: {type(exc).__name__}",
            },
        ) from exc

    combined = "\n".join(p for p in pages_text if p).strip()
    if not combined:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "error_code": "SCANNED_IMAGE_PDF_UNSUPPORTED",
                "message": (
                    "PDF không có lớp văn bản có thể trích xuất (có thể là file PDF quét ảnh). "
                    "Vui lòng tải lên file PDF có lớp chữ hoặc định dạng .docx/.txt."
                ),
            },
        )
    return combined


def split_exam_questions(normalized_text: str) -> tuple[str | None, list[ExtractedQuestionItem]]:
    """Split multi-part exams into questions while preserving shared scenario preamble."""
    matches = list(_QUESTION_START_RE.finditer(normalized_text))
    if not matches:
        archetype = detect_exam_archetype(normalized_text)
        return None, [
            ExtractedQuestionItem(
                index=1,
                section_title=None,
                question_text=normalized_text,
                full_prompt=normalized_text,
                detected_archetype=archetype,
            )
        ]

    preamble_raw = normalized_text[: matches[0].start()].strip()
    # Strip trailing standalone section header from shared scenario if it's purely a title
    shared_context: str | None = None
    if preamble_raw:
        non_header_lines = [
            ln
            for ln in preamble_raw.splitlines()
            if ln.strip() and not _SECTION_HEADING_RE.match(ln.strip())
        ]
        if non_header_lines and sum(len(ln) for ln in non_header_lines) >= 25:
            shared_context = "\n".join(non_header_lines).strip()

    items: list[ExtractedQuestionItem] = []
    for idx, match in enumerate(matches):
        q_start = match.start()
        q_end = matches[idx + 1].start() if idx + 1 < len(matches) else len(normalized_text)
        block = normalized_text[q_start:q_end].strip()

        # Detect any section heading immediately preceding this question
        preceding = normalized_text[:q_start]
        headings = list(_SECTION_HEADING_RE.finditer(preceding))
        section_title = headings[-1].group(0).strip() if headings else None

        # Strip section heading if it leaked inside the end of previous block
        clean_lines = [ln for ln in block.splitlines() if not _SECTION_HEADING_RE.match(ln.strip())]
        q_text = "\n".join(clean_lines).strip()
        if not q_text:
            continue

        full_prompt = (
            f"{shared_context}\n\n{q_text}"
            if shared_context and shared_context not in q_text
            else q_text
        )
        q_archetype: ExamArchetype = detect_exam_archetype(full_prompt)
        items.append(
            ExtractedQuestionItem(
                index=len(items) + 1,
                section_title=section_title,
                question_text=q_text,
                full_prompt=full_prompt,
                detected_archetype=q_archetype,
            )
        )

    if not items:
        return None, [
            ExtractedQuestionItem(
                index=1,
                section_title=None,
                question_text=normalized_text,
                full_prompt=normalized_text,
                detected_archetype=detect_exam_archetype(normalized_text),
            )
        ]
    return shared_context, items


def _parse_and_split_document_sync(
    *,
    filename: str,
    ext: str,
    raw: bytes,
) -> DocumentExtractResponse:
    """CPU/IO-heavy parsing and OCR normalization executed off the asyncio event loop."""
    file_type: Literal["txt", "md", "docx", "pdf"]
    if ext == "txt":
        extracted_raw = _extract_txt_bytes(raw)
        file_type = "txt"
    elif ext == "md":
        extracted_raw = _extract_txt_bytes(raw)
        file_type = "md"
    elif ext == "docx":
        extracted_raw = _extract_docx_bytes(raw)
        file_type = "docx"
    else:
        extracted_raw = _extract_pdf_bytes(raw)
        file_type = "pdf"

    normalized_text = normalize_legal_ocr_and_abbreviations(extracted_raw)
    if not normalized_text:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "error_code": "EMPTY_EXTRACTED_TEXT",
                "message": "No readable text could be extracted from the uploaded file.",
            },
        )

    shared_context, questions = split_exam_questions(normalized_text)
    return DocumentExtractResponse(
        filename=filename,
        file_type=file_type,
        byte_size=len(raw),
        total_characters=len(normalized_text),
        normalized_text=normalized_text,
        shared_context=shared_context,
        questions_count=len(questions),
        questions=questions,
    )


async def extract_exam_document(
    *,
    upload: UploadFile,
    max_upload_megabytes: int,
) -> DocumentExtractResponse:
    """Validate, parse off-loop, normalize OCR, and split an uploaded exam document."""
    filename = Path(upload.filename or "document.txt").name
    ext = Path(filename).suffix.lower().lstrip(".")
    if ext not in _ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "error_code": "UNSUPPORTED_FILE_FORMAT",
                "message": f"Unsupported file extension '.{ext}'. Allowed: .txt, .md, .docx, .pdf.",
            },
        )

    max_bytes = max_upload_megabytes * 1024 * 1024
    raw = await read_upload_bounded(upload, max_bytes)
    return await asyncio.to_thread(
        _parse_and_split_document_sync,
        filename=filename,
        ext=ext,
        raw=raw,
    )
