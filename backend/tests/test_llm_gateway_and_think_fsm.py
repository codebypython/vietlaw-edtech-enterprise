"""Tests for Pluggable Multi-Provider LLM Gateway, Think FSM, RBAC status, and offline honesty."""

from __future__ import annotations

import json
import os
from typing import Any

import httpx
import pytest
from httpx import AsyncClient

from app.core.config import get_settings
from app.modules.llm_gateway.adapters import OpenAICompatibleAdapter
from app.modules.llm_gateway.schemas import ChatMessage
from app.modules.llm_gateway.think_fsm import ThinkStreamDemuxer


def test_think_stream_demuxer_bpe_splits_and_reasoning_content() -> None:
    """ThinkStreamDemuxer handles arbitrary BPE partial tag splits and reasoning_content."""
    demux = ThinkStreamDemuxer()

    chunks = [
        ("Suy luận trực tiếp. ", None),
        (None, "Bắt đầu <th"),
        (None, "ink>phân tích"),
        (None, " Điều 644</thi"),
        (None, "nk>Kết quả"),
        (None, " cuối cùng.</think>"),
    ]
    thinks: list[str] = []
    answers: list[str] = []
    for r_delta, c_delta in chunks:
        for ch, seg in demux.feed_delta(content=c_delta, reasoning_content=r_delta):
            if ch == "think":
                thinks.append(seg)
            else:
                answers.append(seg)
    for ch, seg in demux.flush():
        if ch == "think":
            thinks.append(seg)
        else:
            answers.append(seg)

    assert "".join(thinks) == "Suy luận trực tiếp. phân tích Điều 644"
    assert "".join(answers) == "Bắt đầu Kết quả cuối cùng."


@pytest.mark.asyncio
async def test_provider_payload_hygiene_and_keyless_self_hosted_retry() -> None:
    """Verify cloud payloads stay clean and keyless vLLM works."""
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        assert "authorization" not in {k.lower() for k in request.headers}
        body: dict[str, Any] = json.loads(request.content.decode("utf-8"))
        assert "repeat_penalty" not in body
        assert "cache_prompt" not in body
        assert "stream_options" not in body
        if calls == 1:
            return httpx.Response(503, json={"error": "temporary overload"})
        return httpx.Response(
            200,
            json={
                "model": "qwen-local",
                "choices": [
                    {
                        "message": {
                            "content": "<think>kiểm tra nội bộ</think>Trả lời chuẩn.",
                        }
                    }
                ],
                "usage": {"prompt_tokens": 12, "completion_tokens": 8},
            },
        )

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as mock_http:
        cloud_adapter = OpenAICompatibleAdapter(
            provider="gemini",
            base_url="",
            api_key="test-key",
            http_client=mock_http,
            timeout_seconds=5.0,
            max_retries=1,
            require_api_key=True,
        )
        assert (
            cloud_adapter.endpoint_label
            == "https://generativelanguage.googleapis.com/v1beta/openai"
        )
        cloud_payload = cloud_adapter.build_payload(
            messages=[ChatMessage(role="user", content="Xin chào")],
            model="gemini-2.5-flash",
            temperature=0.1,
            max_tokens=256,
            stream=True,
        )
        assert set(cloud_payload.keys()) == {
            "model",
            "messages",
            "temperature",
            "max_tokens",
            "stream",
        }

        vllm_adapter = OpenAICompatibleAdapter(
            provider="vllm",
            base_url="http://127.0.0.1:8080/v1",
            api_key="",
            http_client=mock_http,
            timeout_seconds=5.0,
            max_retries=2,
            require_api_key=False,
        )
        assert vllm_adapter.is_configured is True
        res = await vllm_adapter.complete(
            messages=[ChatMessage(role="user", content="Test")],
            model="qwen-local",
            temperature=0.05,
            max_tokens=128,
        )
        assert calls == 2
        assert res.raw_llm_used is True
        assert res.reasoning_content == "kiểm tra nội bộ"
        assert res.content == "Trả lời chuẩn."


@pytest.mark.asyncio
async def test_admin_llm_status_rbac_no_store_and_honest_offline(client: AsyncClient) -> None:
    """Admin LLM status enforces 401/403, no-store headers, and honest offline reporting."""
    assert (await client.get("/api/v1/admin/llm/status")).status_code == 401

    seed_pw = os.environ["SEED_DEFAULT_PASSWORD"]
    st_login = await client.post(
        "/api/v1/auth/login",
        json={"email": "student@vietlaw.edu.vn", "password": seed_pw},
    )
    st_headers = {"Authorization": f"Bearer {st_login.json()['access_token']}"}
    forbidden = await client.get("/api/v1/admin/llm/status", headers=st_headers)
    assert forbidden.status_code == 403
    assert forbidden.headers.get("cache-control") == "no-store"

    lec_login = await client.post(
        "/api/v1/auth/login",
        json={"email": "lecturer@vietlaw.edu.vn", "password": seed_pw},
    )
    lec_headers = {"Authorization": f"Bearer {lec_login.json()['access_token']}"}
    ok = await client.get("/api/v1/admin/llm/status", headers=lec_headers)
    assert ok.status_code == 200
    assert ok.headers.get("cache-control") == "no-store"
    data = ok.json()
    settings = get_settings()
    if not settings.llm_api_key and not settings.llm_base_url:
        assert data["configured"] is False
        assert data["raw_llm_available"] is False
        assert data["provider"] == "offline"
        assert data["fallback_mode"] == "deterministic_symbolic_rag"
