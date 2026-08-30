"""Gate G5 Integration Tests: 33-case Independent Holdout & Adversarial Anti-Hallucination."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from benchmarks.run_gate_g5_eval import run_gate_g5_evaluation

_HOLDOUT_PATH = (
    Path(__file__).resolve().parents[1] / "benchmarks" / "holdout_wave4_independent.json"
)
_EMOJI_RX = re.compile(r"[\U0001F300-\U0001F9FF\U0001FA00-\U0001FAFF\u2600-\u26FF\u2700-\u27BF]")


def test_holdout_wave4_dataset_independence_and_hygiene() -> None:
    """Verify >= 30 cases across A..D, zero #idx salts, zero emojis, and zero verbatim copies."""
    data = json.loads(_HOLDOUT_PATH.read_text(encoding="utf-8"))
    cases = data["cases"]
    assert len(cases) >= 30

    groups: dict[str, int] = {}
    for c in cases:
        g = c["group"]
        groups[g] = groups.get(g, 0) + 1
        blob = json.dumps(c, ensure_ascii=False)
        assert "#idx" not in blob
        assert "[DPO]" not in blob
        assert not _EMOJI_RX.search(blob)

    assert groups.get("A_INHERITANCE", 0) >= 10
    assert groups.get("B_CRIMINAL_AGE", 0) >= 8
    assert groups.get("C_THEORY_AND_TEMPORAL", 0) >= 7
    assert groups.get("D_ADVERSARIAL", 0) >= 5

    # Ensure zero verbatim duplication with Wave 2 symbolic test strings
    tests_dir = Path(__file__).resolve().parent
    old_test_blob = (
        (tests_dir / "test_symbolic_inheritance_v3.py").read_text(encoding="utf-8")
        + "\n"
        + (tests_dir / "test_symbolic_criminal_age_v3.py").read_text(encoding="utf-8")
    )
    for c in cases:
        q = c.get("query") or c.get("text") or ""
        if len(q) >= 30:
            assert q not in old_test_blob, f"Case {c['id']} overlaps verbatim with old tests"


@pytest.mark.asyncio
async def test_gate_g5_holdout_33_cases_100_percent_pass() -> None:
    """Execute all 33 Holdout Wave 4 cases against real PostgreSQL 18 + Redis."""
    summary = await run_gate_g5_evaluation()
    assert summary["total_cases"] >= 30
    assert summary["failures"] == [], f"Gate G5 failures: {summary['failures']}"
    assert summary["pass_rate"] == 1.0
