"""Vietnamese legal OCR 'đ' repair and domain abbreviation expansion."""

from __future__ import annotations

import re

from app.modules.corpus.text_normalizer import normalize_nfc

_OCR_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"Nhậnđ\s+ịnh", re.IGNORECASE), "Nhận định"),
    (re.compile(r"khôngđ\s+ược", re.IGNORECASE), "không được"),
    (re.compile(r"bảođ\s+ảm", re.IGNORECASE), "bảo đảm"),
    (re.compile(r"quyđ\s+ịnh", re.IGNORECASE), "quy định"),
    (re.compile(r"giađ\s+ình", re.IGNORECASE), "gia đình"),
    (re.compile(r"hợpđ\s+ồng", re.IGNORECASE), "hợp đồng"),
    (re.compile(r"côngđ\s+ồng", re.IGNORECASE), "công đồng"),
    (re.compile(r"\bđ\s+iều\s+(\d+)", re.IGNORECASE), r"Điều \1"),
    (re.compile(r"\bđ\s+ồng\b", re.IGNORECASE), "đồng"),
    (re.compile(r"([a-zà-ỹ]{2,})đ\s+([a-zà-ỹ]{2,})", re.IGNORECASE), r"\1 đ\2"),
)

_ABBREVIATIONS: tuple[tuple[str, str], ...] = (
    ("blds", "Bộ luật Dân sự"),
    ("blhs", "Bộ luật Hình sự"),
    ("bltths", "Bộ luật Tố tụng hình sự"),
    ("blld", "Bộ luật Lao động"),
    ("hngd", "Luật Hôn nhân và Gia đình"),
    ("ubnd", "Ủy ban nhân dân"),
    ("tand", "Tòa án nhân dân"),
    ("qhpl", "quan hệ pháp luật"),
    ("qppl", "quy phạm pháp luật"),
    ("vppl", "vi phạm pháp luật"),
    ("tnhs", "trách nhiệm hình sự"),
    ("tnpl", "trách nhiệm pháp lý"),
    ("nlhvds", "năng lực hành vi dân sự"),
)


def normalize_legal_ocr_and_abbreviations(raw: str) -> str:
    """Repair common Vietnamese PDF OCR split-'đ' artifacts and expand legal abbreviations."""
    text = normalize_nfc(raw)
    if not text:
        return ""
    for pat, repl in _OCR_PATTERNS:
        text = pat.sub(repl, text)
    for abbr, expansion in _ABBREVIATIONS:
        text = re.sub(
            rf"(?<![\wÀ-ỹ]){re.escape(abbr)}(?![\wÀ-ỹ])",
            expansion,
            text,
            flags=re.IGNORECASE,
        )
    lines = [re.sub(r"[^\S\n]+", " ", ln).strip() for ln in text.splitlines()]
    return "\n".join(lines).strip()
