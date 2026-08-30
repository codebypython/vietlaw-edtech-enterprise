"""Tests for SSE event contract, <10ms hierarchical/temporal Guardrail, and MockLLM self-repair."""

from __future__ import annotations

import json
import os
from collections.abc import AsyncIterator
from typing import Any

import pytest
from httpx import AsyncClient

from app.modules.llm_gateway.schemas import ChatMessage, LLMCompletion, LLMStreamChunk, LLMUsage


class _MockFaultyLLMAdapter:
    """Deterministic test double emitting <think> split, CJK leak, and fake Clause 99."""

    @property
    def provider_name(self) -> str:
        return "mock_llm"

    @property
    def is_configured(self) -> bool:
        return True

    @property
    def endpoint_label(self) -> str | None:
        return "mock://local"

    async def check_ready(self) -> tuple[bool, str]:
        return True, "mock online"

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
        yield LLMStreamChunk(kind="think", text="Đang đối chiếu Khoản 2 Điều 12 BLHS.")
        yield LLMStreamChunk(
            kind="answer",
            text="Theo Khoản 99 Điều 12 Bộ luật Hình sự 2015 và 错误测试 thì M không chịu TNHS.",
        )
        yield LLMStreamChunk(kind="usage", usage=LLMUsage(prompt_tokens=20, completion_tokens=15))


def _parse_sse_stream(raw_text: str) -> list[tuple[str, dict[str, Any]]]:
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


@pytest.mark.asyncio
async def test_guardrail_clause_temporal_and_latency(client: AsyncClient) -> None:
    """Guardrail flags Clause 99, superseded ND 144/2021, bare Art. 15, and Art. 417 in <10ms."""
    assert (
        await client.post("/api/v1/verify/guardrail", json={"text": "Điều 12 BLHS 2015"})
    ).status_code == 401

    login = await client.post(
        "/api/v1/auth/login",
        json={
            "email": "student@vietlaw.edu.vn",
            "password": os.environ["SEED_DEFAULT_PASSWORD"],
        },
    )
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

    # Warm index once on first call, then assert steady-state <10ms
    await client.post(
        "/api/v1/verify/guardrail",
        headers=headers,
        json={"text": "Khoản 1 Điều 12 BLHS 2015"},
    )

    resp = await client.post(
        "/api/v1/verify/guardrail",
        headers=headers,
        json={
            "text": (
                "Căn cứ Điểm a Khoản 2 Điều 417 Bộ luật Tố tụng hình sự 2015; "
                "Khoản 99 Điều 12 Bộ luật Hình sự 2015; "
                "Khoản 1 Điều 7 Nghị định 144/2021/NĐ-CP; "
                "và Theo Điều 15 thì chủ thể phải bồi thường."
            )
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    guard = body["guardrail"]
    assert guard["latency_ms"] < 10.0

    by_status = {c["status"]: c for c in body["citations"]}
    assert "VERIFIED_ACTIVE" in by_status
    assert by_status["VERIFIED_ACTIVE"]["clause_path"] == "BLTTHS2015:D417:K2:Pa"
    assert "UNVERIFIED_CLAUSE" in by_status
    assert by_status["UNVERIFIED_CLAUSE"]["clause_number"] == 99
    assert "WARN_SUPERSEDED" in by_status
    assert by_status["WARN_SUPERSEDED"]["superseded_by_code"] == "ND2822025"
    assert "UNVERIFIED_ARTICLE" in by_status
    assert by_status["UNVERIFIED_ARTICLE"]["law_code"] is None


@pytest.mark.asyncio
async def test_sse_event_sequence_and_mock_self_repair(client: AsyncClient) -> None:
    """Verify strict SSE event order offline and answer_replace self-repair with MockLLMAdapter."""
    login = await client.post(
        "/api/v1/auth/login",
        json={
            "email": "student@vietlaw.edu.vn",
            "password": os.environ["SEED_DEFAULT_PASSWORD"],
        },
    )
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

    # 1. Offline deterministic SSE stream for Inheritance
    r_sse = await client.post(
        "/api/v1/study/chat",
        headers=headers,
        json={
            "query": (
                "Ông A có tài sản riêng 600 triệu đồng, chết không di chúc, "
                "để lại vợ B và 2 con C1, C2."
            ),
            "stream": True,
        },
    )
    assert r_sse.status_code == 200
    assert r_sse.headers["content-type"].startswith("text/event-stream")
    events = _parse_sse_stream(r_sse.text)
    names = [e[0] for e in events]
    assert names[0] == "session_meta"
    assert names[1] == "retrieval_provenance"
    assert names[2] == "symbolic_anchor"
    assert "think_delta" in names
    assert "answer_delta" in names
    assert "citation_audit" in names
    assert names[-1] == "done"

    done_payload = events[-1][1]
    assert done_payload["telemetry"]["raw_llm_used"] is False
    sess_id = done_payload["session_id"]
    await client.delete(f"/api/v1/sessions/{sess_id}", headers=headers)

    # 2. MockLLM streaming with CJK leak + Clause 99 -> triggers answer_replace repair
    transport_app = client._transport.app  # type: ignore[attr-defined]
    gateway = transport_app.state.llm_gateway
    prev_adapter = gateway._adapter
    gateway.set_adapter(_MockFaultyLLMAdapter())
    try:
        r_mock = await client.post(
            "/api/v1/study/chat",
            headers=headers,
            json={
                "query": (
                    "M (15 tuổi) cố ý giết người theo Khoản 1 Điều 123 BLHS 2015 "
                    "có chịu TNHS không?"
                ),
                "stream": True,
                "enable_self_repair": True,
            },
        )
        assert r_mock.status_code == 200
        m_events = _parse_sse_stream(r_mock.text)
        m_names = [e[0] for e in m_events]
        assert "answer_replace" in m_names
        replace_payload = next(p for n, p in m_events if n == "answer_replace")
        assert "错误测试" not in replace_payload["answer"]
        assert "Khoản 99" in replace_payload["answer"]
        m_done = m_events[-1][1]
        assert m_done["telemetry"]["raw_llm_used"] is True
        await client.delete(f"/api/v1/sessions/{m_done['session_id']}", headers=headers)
    finally:
        gateway.set_adapter(prev_adapter)
