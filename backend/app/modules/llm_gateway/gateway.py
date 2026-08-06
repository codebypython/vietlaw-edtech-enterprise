"""Pluggable LLMGateway orchestrator managing adapters and honest offline fallback."""

from __future__ import annotations

import json
import re
import time
from collections.abc import AsyncIterator
from typing import Any

import httpx

from app.core.config import Settings
from app.core.telemetry import start_span
from app.modules.llm_gateway.adapters import (
    LLMAdapter,
    LLMGatewayError,
    OpenAICompatibleAdapter,
)
from app.modules.llm_gateway.schemas import (
    ChatMessage,
    LLMCompletion,
    LLMStatusResponse,
    LLMStreamChunk,
)

_JSON_FENCE_RE = re.compile(r"```(?:json)?\s*(\{.*\})\s*```", flags=re.DOTALL)


def _resolve_effective_provider(settings: Settings) -> str:
    configured = settings.llm_provider.strip().lower()
    if configured == "offline":
        return "offline"
    if configured != "auto":
        return configured
    base = settings.llm_base_url.strip().lower()
    if "generativelanguage.googleapis.com" in base:
        return "gemini"
    if "openrouter.ai" in base:
        return "openrouter"
    if "api.openai.com" in base:
        return "openai"
    if base and not settings.llm_api_key.strip():
        return "vllm"
    if settings.llm_api_key.strip():
        return "openai_compatible"
    return "offline"


def _build_default_adapter(settings: Settings, http_client: httpx.AsyncClient) -> LLMAdapter | None:
    provider = _resolve_effective_provider(settings)
    if provider == "offline":
        return None
    require_key = provider not in {"vllm", "llamacpp"}
    adapter = OpenAICompatibleAdapter(
        provider=provider,
        base_url=settings.llm_base_url,
        api_key=settings.llm_api_key,
        http_client=http_client,
        timeout_seconds=settings.llm_timeout_seconds,
        max_retries=settings.llm_max_retries,
        require_api_key=require_key,
    )
    if not adapter.is_configured:
        return None
    return adapter


class LLMGateway:
    """Shared async gateway injected into FastAPI app.state during lifespan."""

    def __init__(self, *, settings: Settings, http_client: httpx.AsyncClient) -> None:
        self._settings = settings
        self._http_client = http_client
        self._adapter: LLMAdapter | None = _build_default_adapter(settings, http_client)

    @property
    def is_configured(self) -> bool:
        return self._adapter is not None and self._adapter.is_configured

    @property
    def provider_name(self) -> str:
        if self._adapter is not None and self._adapter.is_configured:
            return self._adapter.provider_name
        return "offline"

    @property
    def primary_model(self) -> str:
        if self._settings.llm_model_name.strip():
            return self._settings.llm_model_name.strip()
        provider = self.provider_name
        if provider == "gemini":
            return "gemini-2.5-flash"
        if provider == "openai":
            return "gpt-4o-mini"
        return "vietlaw-default"

    @property
    def fast_model(self) -> str:
        if self._settings.llm_fast_model_name.strip():
            return self._settings.llm_fast_model_name.strip()
        return self.primary_model

    def set_adapter(self, adapter: LLMAdapter | None) -> None:
        """Replace active adapter cleanly (used in tests or runtime reconfiguration)."""
        self._adapter = adapter

    async def check_status(self) -> LLMStatusResponse:
        if self._adapter is None or not self._adapter.is_configured:
            return LLMStatusResponse(
                provider="offline",
                configured=False,
                reachable=False,
                raw_llm_available=False,
                model_name=self._settings.llm_model_name.strip() or None,
                fast_model_name=self._settings.llm_fast_model_name.strip() or None,
                endpoint=self._settings.llm_base_url.strip() or None,
                fallback_mode="deterministic_symbolic_rag",
                detail=(
                    "No external LLM API key or local inference endpoint configured; "
                    "running in honest deterministic mode (raw_llm_used=false)."
                ),
            )
        reachable, detail = await self._adapter.check_ready()
        return LLMStatusResponse(
            provider=self._adapter.provider_name,
            configured=True,
            reachable=reachable,
            raw_llm_available=reachable,
            model_name=self.primary_model,
            fast_model_name=self.fast_model,
            endpoint=self._adapter.endpoint_label,
            fallback_mode="deterministic_symbolic_rag",
            detail=detail,
        )

    async def complete_json(
        self,
        *,
        messages: list[ChatMessage],
        temperature: float = 0.0,
        max_tokens: int = 1024,
        use_fast_model: bool = True,
    ) -> dict[str, Any] | None:
        """Request structured JSON output; returns None when offline or parsing fails."""
        t0 = time.perf_counter()
        model = self.fast_model if use_fast_model else self.primary_model
        with start_span(
            "llm.generate",
            {
                "llm.provider": self.provider_name,
                "llm.model": model,
                "llm.json_mode": True,
                "llm.fallback_offline": self._adapter is None or not self._adapter.is_configured,
            },
        ) as span:
            if self._adapter is None or not self._adapter.is_configured:
                span.set_attribute("llm.duration_ms", round((time.perf_counter() - t0) * 1000.0, 3))
                return None
            try:
                completion = await self._adapter.complete(
                    messages=messages,
                    model=model,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    json_mode=True,
                )
            except LLMGatewayError:
                span.set_attribute("llm.duration_ms", round((time.perf_counter() - t0) * 1000.0, 3))
                return None

            span.set_attribute("llm.duration_ms", round((time.perf_counter() - t0) * 1000.0, 3))
            raw = completion.content.strip()
            if not raw:
                return None
            fenced = _JSON_FENCE_RE.search(raw)
            candidate = fenced.group(1) if fenced else raw
            try:
                parsed = json.loads(candidate)
                return parsed if isinstance(parsed, dict) else None
            except json.JSONDecodeError:
                return None

    async def complete_text(
        self,
        *,
        messages: list[ChatMessage],
        temperature: float = 0.1,
        max_tokens: int = 2048,
        use_fast_model: bool = False,
    ) -> LLMCompletion | None:
        """Complete non-streaming chat turn, returning None if offline."""
        t0 = time.perf_counter()
        model = self.fast_model if use_fast_model else self.primary_model
        with start_span(
            "llm.generate",
            {
                "llm.provider": self.provider_name,
                "llm.model": model,
                "llm.json_mode": False,
                "llm.fallback_offline": self._adapter is None or not self._adapter.is_configured,
            },
        ) as span:
            if self._adapter is None or not self._adapter.is_configured:
                span.set_attribute("llm.duration_ms", round((time.perf_counter() - t0) * 1000.0, 3))
                return None
            try:
                return await self._adapter.complete(
                    messages=messages,
                    model=model,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    json_mode=False,
                )
            finally:
                span.set_attribute("llm.duration_ms", round((time.perf_counter() - t0) * 1000.0, 3))

    async def stream_chat(
        self,
        *,
        messages: list[ChatMessage],
        temperature: float = 0.1,
        max_tokens: int = 2048,
        use_fast_model: bool = False,
    ) -> AsyncIterator[LLMStreamChunk]:
        """Stream normalized think/answer/usage chunks from active adapter."""
        t0 = time.perf_counter()
        model = self.fast_model if use_fast_model else self.primary_model
        with start_span(
            "llm.stream",
            {
                "llm.provider": self.provider_name,
                "llm.model": model,
                "llm.fallback_offline": self._adapter is None or not self._adapter.is_configured,
            },
        ) as span:
            if self._adapter is None or not self._adapter.is_configured:
                span.set_attribute("llm.duration_ms", round((time.perf_counter() - t0) * 1000.0, 3))
                raise LLMGatewayError("LLM_NOT_CONFIGURED", "LLM endpoint is not configured.")
            try:
                async for chunk in self._adapter.stream_chat(
                    messages=messages,
                    model=model,
                    temperature=temperature,
                    max_tokens=max_tokens,
                ):
                    yield chunk
            finally:
                span.set_attribute("llm.duration_ms", round((time.perf_counter() - t0) * 1000.0, 3))
