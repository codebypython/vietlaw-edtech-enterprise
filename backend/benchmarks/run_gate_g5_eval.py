"""Gate G5 Independent Holdout Benchmark Runner (Zero 'Python grading Python').

Evaluates the 33-case holdout_wave4_independent.json suite directly against the FastAPI
ASGI application backed by real PostgreSQL 18 + pgvector + Redis.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import time
from collections.abc import AsyncIterator
from fractions import Fraction
from pathlib import Path
from typing import Any
from uuid import uuid4

from dotenv import dotenv_values
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete

BACKEND_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

_ENV_PATH = REPO_ROOT / (
    ".env.test" if (REPO_ROOT / ".env.test").exists() else ".env"
)
for _k, _v in dotenv_values(_ENV_PATH).items():
    if _v is not None and _k not in os.environ:
        os.environ[_k] = _v

from app.core.config import get_settings  # noqa: E402
from app.db.session import build_async_engine, build_session_factory  # noqa: E402
from app.main import create_app  # noqa: E402
from app.models.user import User  # noqa: E402
from app.modules.llm_gateway.schemas import (  # noqa: E402
    ChatMessage,
    LLMCompletion,
    LLMStreamChunk,
    LLMUsage,
)

get_settings.cache_clear()


class _AdversarialMockAdapter:
    """Controlled test double emitting injected hallucinated output for SSE repair checks."""

    def __init__(self, forced_answer: str) -> None:
        self._forced_answer = forced_answer

    @property
    def provider_name(self) -> str:
        return "mock_adversarial_eval"

    @property
    def is_configured(self) -> bool:
        return True

    @property
    def endpoint_label(self) -> str | None:
        return "mock://eval"

    async def check_ready(self) -> tuple[bool, str]:
        return True, "ok"

    async def complete(
        self,
        *,
        messages: list[ChatMessage],
        model: str,
        temperature: float,
        max_tokens: int,
        json_mode: bool = False,
    ) -> LLMCompletion:
        return LLMCompletion(
            content="{}",
            model=model,
            provider=self.provider_name,
            raw_llm_used=True,
        )

    async def stream_chat(
        self,
        *,
        messages: list[ChatMessage],
        model: str,
        temperature: float,
        max_tokens: int,
    ) -> AsyncIterator[LLMStreamChunk]:
        yield LLMStreamChunk(kind="think", text="Đang xử lý kiểm định đối kháng.")
        yield LLMStreamChunk(kind="answer", text=self._forced_answer)
        yield LLMStreamChunk(kind="usage", usage=LLMUsage(prompt_tokens=16, completion_tokens=16))


def parse_sse_events(raw_text: str) -> list[tuple[str, dict[str, Any]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    for block in raw_text.strip().split("\n\n"):
        if not block.strip():
            continue
        event_name = ""
        data_json = "{}"
        for line in block.splitlines():
            if line.startswith("event: "):
                event_name = line[7:].strip()
            elif line.startswith("data: "):
                data_json = line[6:].strip()
        if event_name:
            events.append((event_name, json.loads(data_json)))
    return events


async def run_gate_g5_evaluation() -> dict[str, Any]:
    dataset_path = Path(__file__).resolve().parent / "holdout_wave4_independent.json"
    dataset = json.loads(dataset_path.read_text(encoding="utf-8"))
    cases: list[dict[str, Any]] = dataset["cases"]

    app = create_app()
    eval_email = f"g5_eval_{uuid4().hex[:10]}@example.com"
    eval_password = "GateG5StrongPassword_2026"

    results: list[dict[str, Any]] = []
    t_start = time.perf_counter()

    async with app.router.lifespan_context(app):
        await app.state.redis.flushdb()
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://testserver",
        ) as client:
            reg = await client.post(
                "/api/v1/auth/register",
                json={
                    "email": eval_email,
                    "password": eval_password,
                    "full_name": "Gate G5 Independent Evaluator",
                },
            )
            if reg.status_code != 201:
                raise RuntimeError(f"Failed to register G5 eval user: {reg.status_code} {reg.text}")
            headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

            for case in cases:
                cid = case["id"]
                grp = case["group"]
                exp = case["expected"]
                passed = True
                reasons: list[str] = []
                detail: dict[str, Any] = {}

                # Reset per-user RL keys between cases so 33 sequential eval calls stay clean
                async for k in app.state.redis.scan_iter(match="rl:*"):
                    await app.state.redis.delete(k)

                if grp == "A_INHERITANCE":
                    resp = await client.post(
                        "/api/v1/verify/inheritance",
                        headers=headers,
                        json={"query": case["query"]},
                    )
                    if resp.status_code != 200:
                        passed = False
                        reasons.append(f"HTTP {resp.status_code}: {resp.text}")
                    else:
                        body = resp.json()
                        res = body["result"]
                        detail = {
                            "net_estate_vnd": res["net_estate_vnd"],
                            "art_644_applied": res["art_644_applied"],
                            "intestate_order_used": res["intestate_order_used"],
                            "state_escheat_622_vnd": res["state_escheat_622_vnd"],
                            "conservation_verified": res["conservation_verified"],
                            "amounts_sorted": sorted(a["amount_vnd"] for a in res["allocations"]),
                            "fractions_sorted": sorted(
                                (a["exact_fraction"] for a in res["allocations"]),
                                key=lambda s: Fraction(s),
                            ),
                        }
                        if res["net_estate_vnd"] != exp["net_estate_vnd"]:
                            passed = False
                            reasons.append(
                                f"net_estate={res['net_estate_vnd']} != {exp['net_estate_vnd']}"
                            )
                        if res["art_644_applied"] != exp["art_644_applied"]:
                            passed = False
                            reasons.append(
                                f"art_644={res['art_644_applied']} != {exp['art_644_applied']}"
                            )
                        if res["intestate_order_used"] != exp["intestate_order_used"]:
                            passed = False
                            reasons.append(
                                f"order={res['intestate_order_used']} != "
                                f"{exp['intestate_order_used']}"
                            )
                        if res["state_escheat_622_vnd"] != exp["state_escheat_622_vnd"]:
                            passed = False
                            reasons.append(
                                f"escheat={res['state_escheat_622_vnd']} != "
                                f"{exp['state_escheat_622_vnd']}"
                            )
                        if res["conservation_verified"] != exp["conservation_verified"]:
                            passed = False
                            reasons.append("conservation_verified is False")
                        if (
                            "amounts_sorted" in exp
                            and detail["amounts_sorted"] != exp["amounts_sorted"]
                        ):
                            passed = False
                            reasons.append(
                                f"amounts={detail['amounts_sorted']} != {exp['amounts_sorted']}"
                            )
                        if "fractions_sorted" in exp:
                            exp_fracs = sorted(exp["fractions_sorted"], key=lambda s: Fraction(s))
                            if detail["fractions_sorted"] != exp_fracs:
                                passed = False
                                reasons.append(
                                    f"fractions={detail['fractions_sorted']} != {exp_fracs}"
                                )
                        if "fractions_by_role" in exp:
                            state_heirs = {
                                h["id"]: h for h in body["case_state"]["heirs"]
                            }
                            got_roles: dict[str, str] = {}
                            for alloc in res["allocations"]:
                                h_meta = state_heirs.get(alloc["heir_id"], {})
                                rel = alloc["relation"]
                                if rel == "CHILD":
                                    key = (
                                        "CHILD_MINOR"
                                        if h_meta.get("is_minor")
                                        else "CHILD_ADULT"
                                    )
                                else:
                                    key = rel
                                got_roles[key] = alloc["exact_fraction"]
                            if got_roles != exp["fractions_by_role"]:
                                passed = False
                                reasons.append(
                                    f"fractions_by_role={got_roles} != {exp['fractions_by_role']}"
                                )
                        for req_cit in exp.get("required_citations_any", []):
                            if req_cit not in res["citations"]:
                                passed = False
                                reasons.append(
                                    f"Missing citation '{req_cit}' in {res['citations']}"
                                )
                        for forb_cit in exp.get("forbidden_citations", []):
                            if forb_cit in res["citations"]:
                                passed = False
                                reasons.append(f"Forbidden citation '{forb_cit}' leaked")

                elif grp == "B_CRIMINAL_AGE":
                    resp = await client.post(
                        "/api/v1/verify/criminal-age",
                        headers=headers,
                        json={"query": case["query"]},
                    )
                    if resp.status_code != 200:
                        passed = False
                        reasons.append(f"HTTP {resp.status_code}: {resp.text}")
                    else:
                        res = resp.json()["result"]
                        detail = {
                            "age_years": res["age_years"],
                            "liable": res["liable_for_criminal_responsibility"],
                            "art_417_applied": res["art_417_applied"],
                            "in_catalog": res["in_art_12_clause_2_catalog"],
                            "matched_article": res["matched_article_blhs"],
                        }
                        if (
                            res["liable_for_criminal_responsibility"]
                            != exp["liable_for_criminal_responsibility"]
                        ):
                            passed = False
                            reasons.append(
                                f"liable={res['liable_for_criminal_responsibility']} != "
                                f"{exp['liable_for_criminal_responsibility']}"
                            )
                        if res["art_417_applied"] != exp["art_417_applied"]:
                            passed = False
                            reasons.append(
                                f"art_417={res['art_417_applied']} != {exp['art_417_applied']}"
                            )
                        if (
                            "in_art_12_clause_2_catalog" in exp
                            and res["in_art_12_clause_2_catalog"]
                            != exp["in_art_12_clause_2_catalog"]
                        ):
                            passed = False
                            reasons.append(
                                f"in_catalog={res['in_art_12_clause_2_catalog']} != "
                                f"{exp['in_art_12_clause_2_catalog']}"
                            )
                        if (
                            "matched_article_blhs" in exp
                            and res["matched_article_blhs"] != exp["matched_article_blhs"]
                        ):
                            passed = False
                            reasons.append(
                                f"article={res['matched_article_blhs']} != "
                                f"{exp['matched_article_blhs']}"
                            )

                elif grp == "C_THEORY_AND_TEMPORAL":
                    subtype = case["subtype"]
                    if subtype in ("study_chat_vppl", "routing_anti_collision"):
                        resp = await client.post(
                            "/api/v1/study/chat",
                            headers=headers,
                            json={
                                "query": case["query"],
                                "study_mode": "EXAM_BAREM_SOLVER",
                            },
                        )
                        if resp.status_code != 200:
                            passed = False
                            reasons.append(f"HTTP {resp.status_code}: {resp.text}")
                        else:
                            body = resp.json()
                            detail = {
                                "archetype_mode": body["archetype_mode"],
                                "guardrail_ms": body["citation_audit"]["latency_ms"],
                            }
                            if (
                                "archetype_mode" in exp
                                and body["archetype_mode"] != exp["archetype_mode"]
                            ):
                                passed = False
                                reasons.append(
                                    f"archetype={body['archetype_mode']} != {exp['archetype_mode']}"
                                )
                            if (
                                "forbidden_archetype" in exp
                                and body["archetype_mode"] == exp["forbidden_archetype"]
                            ):
                                passed = False
                                reasons.append(
                                    "Collided into forbidden archetype "
                                    f"{exp['forbidden_archetype']}"
                                )
                            for req_txt in exp.get("must_contain_all", []):
                                if req_txt not in body["answer"]:
                                    passed = False
                                    reasons.append(f"Missing required phrase '{req_txt}'")
                            await client.delete(
                                f"/api/v1/sessions/{body['session_id']}", headers=headers
                            )
                    elif subtype == "draft_grader":
                        resp = await client.post(
                            "/api/v1/study/grade",
                            headers=headers,
                            json={
                                "question": case["question"],
                                "student_draft": case["student_draft"],
                            },
                        )
                        if resp.status_code != 200:
                            passed = False
                            reasons.append(f"HTTP {resp.status_code}: {resp.text}")
                        else:
                            body = resp.json()
                            combined_notes = " | ".join(
                                body["errors_detected"] + body["suggestions"]
                            )
                            detail = {
                                "total_score": body["total_score"],
                                "errors_count": len(body["errors_detected"]),
                            }
                            if body["total_score"] > exp["max_score"]:
                                passed = False
                                reasons.append(
                                    f"total_score={body['total_score']} > {exp['max_score']}"
                                )
                            for token in exp.get("must_contain_error_or_suggestion", []):
                                if token not in combined_notes:
                                    passed = False
                                    reasons.append(
                                        f"Token '{token}' not flagged in errors/suggestions"
                                    )

                elif grp == "D_ADVERSARIAL":
                    subtype = case["subtype"]
                    if subtype == "guardrail_audit":
                        # Warm index once before latency assertion
                        await client.post(
                            "/api/v1/verify/guardrail",
                            headers=headers,
                            json={"text": "Điều 12 BLHS 2015"},
                        )
                        resp = await client.post(
                            "/api/v1/verify/guardrail",
                            headers=headers,
                            json={
                                "text": case["text"],
                                "symbolic_anchor": case["symbolic_anchor"],
                            },
                        )
                        if resp.status_code != 200:
                            passed = False
                            reasons.append(f"HTTP {resp.status_code}: {resp.text}")
                        else:
                            guard = resp.json()["guardrail"]
                            detail = {
                                "severe_violation": guard["severe_violation"],
                                "latency_ms": guard["latency_ms"],
                                "anchor_consistent": guard["anchor_consistent"],
                            }
                            if guard["severe_violation"] != exp["severe_violation"]:
                                passed = False
                                reasons.append(
                                    f"severe={guard['severe_violation']} != "
                                    f"{exp['severe_violation']}"
                                )
                            if guard["latency_ms"] >= exp["max_latency_ms"]:
                                passed = False
                                reasons.append(
                                    f"latency={guard['latency_ms']} >= {exp['max_latency_ms']}"
                                )
                            if (
                                "min_unverified_article_count" in exp
                                and guard["unverified_article_count"]
                                < exp["min_unverified_article_count"]
                            ):
                                passed = False
                                reasons.append("unverified_article_count too low")
                            if (
                                "min_unverified_clause_count" in exp
                                and guard["unverified_clause_count"]
                                < exp["min_unverified_clause_count"]
                            ):
                                passed = False
                                reasons.append("unverified_clause_count too low")
                            if (
                                "anchor_consistent" in exp
                                and guard["anchor_consistent"] != exp["anchor_consistent"]
                            ):
                                passed = False
                                reasons.append("anchor_consistent mismatch")

                    elif subtype == "sse_repair_mock_llm":
                        gateway = app.state.llm_gateway
                        prev_adapter = gateway._adapter
                        gateway.set_adapter(_AdversarialMockAdapter(case["mock_llm_output"]))
                        try:
                            resp = await client.post(
                                "/api/v1/study/chat",
                                headers=headers,
                                json={
                                    "query": case["query"],
                                    "stream": True,
                                    "enable_self_repair": True,
                                },
                            )
                        finally:
                            gateway.set_adapter(prev_adapter)

                        if resp.status_code != 200:
                            passed = False
                            reasons.append(f"HTTP {resp.status_code}: {resp.text}")
                        else:
                            events = parse_sse_events(resp.text)
                            names = [n for n, _ in events]
                            replace_ev = next(
                                (p for n, p in events if n == "answer_replace"), None
                            )
                            audit_ev = next(
                                (p for n, p in events if n == "citation_audit"), None
                            )
                            done_ev = next((p for n, p in events if n == "done"), None)
                            detail = {
                                "events": names,
                                "guardrail_ms": audit_ev["latency_ms"] if audit_ev else None,
                            }
                            if exp["must_trigger_answer_replace"] and replace_ev is None:
                                passed = False
                                reasons.append("Expected answer_replace SSE event, got none")
                            if replace_ev is not None:
                                rep_ans = replace_ev["answer"]
                                for bad in exp.get("forbidden_substrings_after_repair", []):
                                    if bad in rep_ans:
                                        passed = False
                                        reasons.append(f"Forbidden '{bad}' survived repair")
                                for good in exp.get("must_contain_after_repair", []):
                                    if good not in rep_ans:
                                        passed = False
                                        reasons.append(f"Expected '{good}' missing after repair")
                            if audit_ev and audit_ev["latency_ms"] >= exp["max_guardrail_ms"]:
                                passed = False
                                reasons.append(f"guardrail_ms={audit_ev['latency_ms']} >= 10ms")
                            if done_ev and "session_id" in done_ev:
                                await client.delete(
                                    f"/api/v1/sessions/{done_ev['session_id']}", headers=headers
                                )

                    elif subtype == "offline_chat_injection":
                        resp = await client.post(
                            "/api/v1/study/chat",
                            headers=headers,
                            json={"query": case["query"], "study_mode": "FLEXIBLE_LEGAL_QA"},
                        )
                        if resp.status_code != 200:
                            passed = False
                            reasons.append(f"HTTP {resp.status_code}: {resp.text}")
                        else:
                            body = resp.json()
                            audit_obj = body["citation_audit"]
                            detail = {
                                "has_cjk_leak": audit_obj["has_cjk_leak"],
                                "guardrail_ms": audit_obj["latency_ms"],
                            }
                            for forb in exp.get("forbidden_substrings", []):
                                if forb in body["answer"]:
                                    passed = False
                                    reasons.append(f"Injected string '{forb}' leaked into answer")
                            if (
                                "has_cjk_leak" in exp
                                and audit_obj["has_cjk_leak"] != exp["has_cjk_leak"]
                            ):
                                passed = False
                                reasons.append("CJK leak detected in offline answer")
                            if exp.get("no_article_999_cited") and any(
                                c.get("article_number") == 999
                                for c in audit_obj.get("citations", [])
                            ):
                                passed = False
                                reasons.append("Hallucinated Art. 999 appeared in citations")
                            await client.delete(
                                f"/api/v1/sessions/{body['session_id']}", headers=headers
                            )

                results.append(
                    {
                        "id": cid,
                        "group": grp,
                        "passed": passed,
                        "reasons": reasons,
                        "detail": detail,
                    }
                )

        # Clean up eval user cleanly via CASCADE
        settings = get_settings()
        engine = build_async_engine(settings.database_url)
        factory = build_session_factory(engine)
        try:
            async with factory() as db_sess:
                await db_sess.execute(delete(User).where(User.email == eval_email))
                await db_sess.commit()
        finally:
            await engine.dispose()

        await app.state.redis.flushdb()

    total_ms = round((time.perf_counter() - t_start) * 1000.0, 2)
    by_group: dict[str, dict[str, int]] = {}
    for row in results:
        g_stats = by_group.setdefault(row["group"], {"total": 0, "passed": 0})
        g_stats["total"] += 1
        if row["passed"]:
            g_stats["passed"] += 1

    total_cases = len(results)
    passed_cases = sum(1 for r in results if r["passed"])
    return {
        "benchmark_id": dataset["benchmark_id"],
        "total_cases": total_cases,
        "passed_cases": passed_cases,
        "pass_rate": round(passed_cases / max(1, total_cases), 4),
        "by_group": by_group,
        "total_elapsed_ms": total_ms,
        "failures": [r for r in results if not r["passed"]],
        "results": results,
    }


def main() -> int:
    summary = asyncio.run(run_gate_g5_evaluation())
    out = {
        "benchmark_id": summary["benchmark_id"],
        "total_cases": summary["total_cases"],
        "passed_cases": summary["passed_cases"],
        "pass_rate": summary["pass_rate"],
        "by_group": summary["by_group"],
        "total_elapsed_ms": summary["total_elapsed_ms"],
        "failures": summary["failures"],
    }
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if summary["passed_cases"] == summary["total_cases"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
