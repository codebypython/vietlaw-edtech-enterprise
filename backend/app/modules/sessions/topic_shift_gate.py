"""Token-budget history trimming and Topic-Shift Gate preventing cross-topic state leakage."""

from __future__ import annotations

import re
from typing import Any

from app.modules.corpus.text_normalizer import fold_vietnamese_accents

_WHAT_IF_SIGNALS: tuple[str, ...] = (
    "gia su",
    "neu ",
    "con neu",
    "chia lai",
    "thay doi",
    "bo sung",
    "tu choi nhan di san",
    "tu choi huong",
    "khong duoc quyen huong",
    "bat xung",
    "truat quyen",
    "dieu 620",
    "dieu 621",
    "them chi phi",
    "tai san rieng la",
    "no rieng la",
    "what if",
)

_OFF_TOPIC_DOMAIN_SIGNALS: tuple[str, ...] = (
    "tuoi chiu trach nhiem hinh su",
    "chiu trach nhiem hinh su",
    "chiu tnhs",
    "dieu 12",
    "blhs",
    "bo luat hinh su",
    "dieu 417",
    "sinh nam",
    "quy pham phap luat",
    "qppl",
    "quan he phap luat",
    "qhpl",
    "vi pham phap luat",
    "vppl",
    "nghi dinh 168",
    "nghi dinh 282",
    "hop dong lao dong",
    "ket hon",
    "nhan dinh sau dung hay sai",
)


def trim_conversation_history(
    messages: list[dict[str, str]],
    *,
    max_chars: int = 6000,
    max_turns: int = 8,
) -> list[dict[str, str]]:
    """Trim conversation history from newest to oldest within a strict character/turn budget."""
    if not messages:
        return []
    kept: list[dict[str, str]] = []
    total_chars = 0
    for msg in reversed(messages):
        content = (msg.get("content") or "").strip()
        role = msg.get("role", "")
        if role not in ("user", "assistant") or not content:
            continue
        if len(kept) >= max_turns:
            break
        if total_chars + len(content) > max_chars and kept:
            break
        kept.append({"role": role, "content": content})
        total_chars += len(content)
    kept.reverse()
    return kept


def evaluate_topic_continuity(
    query: str,
    structured_state: dict[str, Any] | None,
) -> tuple[bool, str]:
    """Decide whether prior session structured_state applies to the current turn."""
    if not structured_state or not structured_state.get("inheritance_state"):
        return False, "no_prior_state"

    folded = fold_vietnamese_accents(query)

    # Reject carryover if query clearly jumps to another legal domain
    if any(sig in folded for sig in _OFF_TOPIC_DOMAIN_SIGNALS):
        return False, "topic_shifted_domain_switch"

    # Explicit What-If phrasing continues current state
    if any(sig in folded for sig in _WHAT_IF_SIGNALS):
        return True, "what_if_continuation"

    # Reference to an existing heir token inside a short follow-up
    heir_tokens: list[str] = []
    for heir in structured_state["inheritance_state"].get("heirs", []):
        name = str(heir.get("name") or "")
        for tok in name.split():
            cleaned = tok.strip("()")
            if len(cleaned) in (1, 2, 3) and cleaned.isalnum():
                heir_tokens.append(cleaned.lower())

    is_short_followup = len(folded) <= 180
    if is_short_followup and any(
        re.search(rf"\b{re.escape(tok)}\b", folded) for tok in heir_tokens
    ):
        return True, "heir_reference_followup"

    # A brand new long inheritance problem statement should reset instead of merging old heirs
    if re.search(r"\b(?:ong|ba)\s+[a-z0-9]+\s+(?:co\s+tai\s+san|chet)\b", folded):
        return False, "new_standalone_inheritance_case"

    return False, "topic_shifted_default_reset"
