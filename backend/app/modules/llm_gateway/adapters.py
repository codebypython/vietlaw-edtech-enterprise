"""Provider adapters using a shared httpx.AsyncClient connection pool."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Any, Protocol

import httpx

from app.modules.llm_gateway.schemas import ChatMessage, LLMCompletion, LLMStreamChunk, LLMUsage
from app.modules.llm_gateway.think_fsm import ThinkStreamDemuxer

_RETRYABLE_STATUS_CODES = frozenset({429, 502, 503, 504})


def _safe_nonneg_int(val: Any) -> int:
    if isinstance(val, bool) or val is None:
        return 0
    try:
        parsed = int(val)
        return parsed if parsed >= 0 else 0
    except (TypeError, ValueError):
        return 0


class LLMGatewayError(RuntimeError):
    """Structured error raised on upstream LLM provider failures."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        status_code: int | None = None,
        retryable: bool = False,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.retryable = retryable


class LLMAdapter(Protocol):
    """Unified async interface implemented by all cloud and self-hosted LLM adapters."""

    @property
    def provider_name(self) -> str: ...

    @property
    def is_configured(self) -> bool: ...

    @property
    def endpoint_label(self) -> str | None: ...

    async def check_ready(self) -> tuple[bool, str]: ...

    async def complete(
        self,
        *,
        messages: list[ChatMessage],
        model: str,
        temperature: float,
        max_tokens: int,
        json_mode: bool = False,
    ) -> LLMCompletion: ...

    def stream_chat(
        self,
        *,
        messages: list[ChatMessage],
        model: str,
        temperature: float,
        max_tokens: int,
    ) -> AsyncIterator[LLMStreamChunk]: ...


def _normalize_openai_base_url(base_url: str, provider: str) -> str:
    cleaned = base_url.strip().rstrip("/")
    if not cleaned:
        if provider == "gemini":
            return "https://generativelanguage.googleapis.com/v1beta/openai"
        if provider == "openai":
            return "https://api.openai.com/v1"
        if provider == "openrouter":
            return "https://openrouter.ai/api/v1"
        return ""
    if cleaned.endswith("/chat/completions"):
        cleaned = cleaned[: -len("/chat/completions")].rstrip("/")
    return cleaned


class OpenAICompatibleAdapter:
    """Adapter for Cloud OpenAI-compatible (OpenAI, Gemini, OpenRouter) and vLLM/llama.cpp."""

    def __init__(
        self,
        *,
        provider: str,
        base_url: str,
        api_key: str,
        http_client: httpx.AsyncClient,
        timeout_seconds: float,
        max_retries: int,
        require_api_key: bool,
    ) -> None:
        self._provider = provider
        self._base_url = _normalize_openai_base_url(base_url, provider)
        self._api_key = api_key.strip()
        self._client = http_client
        self._timeout = timeout_seconds
        self._max_retries = max_retries
        self._require_api_key = require_api_key

    @property
    def provider_name(self) -> str:
        return self._provider

    @property
    def is_configured(self) -> bool:
        if not self._base_url:
            return False
        if self._require_api_key and not self._api_key:
            return False
        return True

    @property
    def endpoint_label(self) -> str | None:
        return self._base_url or None

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        return headers

    def _sanitize_error_text(self, raw_text: str) -> str:
        if self._api_key and self._api_key in raw_text:
            return raw_text.replace(self._api_key, "[REDACTED]")
        return raw_text

    def build_payload(
        self,
        *,
        messages: list[ChatMessage],
        model: str,
        temperature: float,
        max_tokens: int,
        stream: bool,
        json_mode: bool = False,
    ) -> dict[str, Any]:
        """Build strictly compatible payload without provider-breaking custom parameters."""
        payload: dict[str, Any] = {
            "model": model,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": stream,
        }
        if json_mode and not stream:
            payload["response_format"] = {"type": "json_object"}
        return payload

    async def check_ready(self) -> tuple[bool, str]:
        if not self.is_configured:
            return False, "Provider credentials or endpoint URL not configured."
        url = f"{self._base_url}/models"
        try:
            resp = await self._client.get(
                url,
                headers=self._headers(),
                timeout=min(5.0, self._timeout),
            )
            if resp.status_code == 200:
                return True, f"{self._provider} endpoint online"
            return False, f"HTTP {resp.status_code} from {url}"
        except httpx.HTTPError as exc:
            return False, f"Connection error: {type(exc).__name__}"

    async def complete(
        self,
        *,
        messages: list[ChatMessage],
        model: str,
        temperature: float,
        max_tokens: int,
        json_mode: bool = False,
    ) -> LLMCompletion:
        if not self.is_configured:
            raise LLMGatewayError("LLM_NOT_CONFIGURED", "LLM endpoint is not configured.")

        url = f"{self._base_url}/chat/completions"
        payload = self.build_payload(
            messages=messages,
            model=model,
            temperature=temperature,
            max_tokens=max_tokens,
            stream=False,
            json_mode=json_mode,
        )

        last_exc: Exception | None = None
        for attempt in range(self._max_retries + 1):
            try:
                resp = await self._client.post(
                    url,
                    headers=self._headers(),
                    json=payload,
                    timeout=self._timeout,
                )
                if resp.status_code in _RETRYABLE_STATUS_CODES and attempt < self._max_retries:
                    await asyncio.sleep(0.2 * (attempt + 1))
                    continue
                if resp.status_code >= 400:
                    snippet = self._sanitize_error_text(resp.text[:240])
                    raise LLMGatewayError(
                        f"LLM_HTTP_{resp.status_code}",
                        f"Provider {self._provider} returned HTTP {resp.status_code}: {snippet}",
                        status_code=resp.status_code,
                        retryable=resp.status_code in _RETRYABLE_STATUS_CODES,
                    )
                try:
                    data = resp.json()
                except ValueError as exc:
                    raise LLMGatewayError(
                        "LLM_INVALID_RESPONSE",
                        f"Provider {self._provider} returned non-JSON completion payload.",
                        retryable=False,
                    ) from exc
                if not isinstance(data, dict):
                    raise LLMGatewayError(
                        "LLM_INVALID_RESPONSE",
                        f"Provider {self._provider} returned unexpected JSON structure.",
                        retryable=False,
                    )
                choices = data.get("choices") or []
                first_choice = choices[0] if isinstance(choices, list) and choices else {}
                message = first_choice.get("message", {}) if isinstance(first_choice, dict) else {}
                if not isinstance(message, dict):
                    message = {}
                raw_content = str(message.get("content") or "")
                reasoning_direct = str(message.get("reasoning_content") or "")

                demux = ThinkStreamDemuxer()
                think_parts: list[str] = []
                answer_parts: list[str] = []
                for channel, seg in demux.feed_delta(
                    content=raw_content, reasoning_content=reasoning_direct
                ):
                    if channel == "think":
                        think_parts.append(seg)
                    else:
                        answer_parts.append(seg)
                for channel, seg in demux.flush():
                    if channel == "think":
                        think_parts.append(seg)
                    else:
                        answer_parts.append(seg)

                usage_raw = data.get("usage")
                usage_dict = usage_raw if isinstance(usage_raw, dict) else {}
                usage = LLMUsage(
                    prompt_tokens=_safe_nonneg_int(usage_dict.get("prompt_tokens")),
                    completion_tokens=_safe_nonneg_int(usage_dict.get("completion_tokens")),
                )
                return LLMCompletion(
                    content="".join(answer_parts),
                    reasoning_content="".join(think_parts),
                    model=str(data.get("model") or model),
                    provider=self._provider,
                    raw_llm_used=True,
                    usage=usage,
                )
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last_exc = exc
                if attempt < self._max_retries:
                    await asyncio.sleep(0.2 * (attempt + 1))
                    continue
                raise LLMGatewayError(
                    "LLM_UNREACHABLE",
                    f"Transient network failure reaching {self._provider}: {type(exc).__name__}",
                    retryable=True,
                ) from exc

        raise LLMGatewayError(
            "LLM_UNREACHABLE",
            f"Exhausted retries reaching {self._provider}: {last_exc}",
            retryable=True,
        )

    async def stream_chat(
        self,
        *,
        messages: list[ChatMessage],
        model: str,
        temperature: float,
        max_tokens: int,
    ) -> AsyncIterator[LLMStreamChunk]:
        if not self.is_configured:
            raise LLMGatewayError("LLM_NOT_CONFIGURED", "LLM endpoint is not configured.")

        url = f"{self._base_url}/chat/completions"
        payload = self.build_payload(
            messages=messages,
            model=model,
            temperature=temperature,
            max_tokens=max_tokens,
            stream=True,
            json_mode=False,
        )
        demux = ThinkStreamDemuxer()

        for attempt in range(self._max_retries + 1):
            try:
                async with self._client.stream(
                    "POST",
                    url,
                    headers=self._headers(),
                    json=payload,
                    timeout=self._timeout,
                ) as resp:
                    if resp.status_code in _RETRYABLE_STATUS_CODES and attempt < self._max_retries:
                        await resp.aread()
                        await asyncio.sleep(0.2 * (attempt + 1))
                        continue
                    if resp.status_code >= 400:
                        body = self._sanitize_error_text(
                            (await resp.aread()).decode("utf-8", errors="replace")[:240]
                        )
                        raise LLMGatewayError(
                            f"LLM_HTTP_{resp.status_code}",
                            f"Provider {self._provider} returned HTTP {resp.status_code}: {body}",
                            status_code=resp.status_code,
                            retryable=resp.status_code in _RETRYABLE_STATUS_CODES,
                        )

                    async for raw_line in resp.aiter_lines():
                        line = raw_line.strip()
                        if not line or not line.startswith("data: "):
                            continue
                        data_str = line[6:].strip()
                        if data_str == "[DONE]":
                            break
                        try:
                            chunk = json.loads(data_str)
                        except json.JSONDecodeError:
                            continue
                        if not isinstance(chunk, dict):
                            continue

                        usage_raw = chunk.get("usage")
                        if isinstance(usage_raw, dict):
                            yield LLMStreamChunk(
                                kind="usage",
                                usage=LLMUsage(
                                    prompt_tokens=_safe_nonneg_int(usage_raw.get("prompt_tokens")),
                                    completion_tokens=_safe_nonneg_int(
                                        usage_raw.get("completion_tokens")
                                    ),
                                ),
                            )

                        choices = chunk.get("choices") or []
                        if (
                            not isinstance(choices, list)
                            or not choices
                            or not isinstance(choices[0], dict)
                        ):
                            continue
                        delta = choices[0].get("delta") or {}
                        if not isinstance(delta, dict):
                            continue
                        content_delta = delta.get("content")
                        reasoning_delta = delta.get("reasoning_content")
                        for channel, seg in demux.feed_delta(
                            content=str(content_delta) if content_delta else None,
                            reasoning_content=str(reasoning_delta) if reasoning_delta else None,
                        ):
                            yield LLMStreamChunk(kind=channel, text=seg)

                    for channel, seg in demux.flush():
                        yield LLMStreamChunk(kind=channel, text=seg)
                    return
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                if attempt < self._max_retries:
                    await asyncio.sleep(0.2 * (attempt + 1))
                    continue
                raise LLMGatewayError(
                    "LLM_UNREACHABLE",
                    f"Transient network failure streaming {self._provider}: {type(exc).__name__}",
                    retryable=True,
                ) from exc
