"""Pydantic schemas for the Pluggable Multi-Provider LLM Gateway."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ChatMessage(BaseModel):
    """Single chat completion turn."""

    model_config = ConfigDict(extra="forbid")

    role: Literal["system", "user", "assistant"]
    content: str


class LLMUsage(BaseModel):
    """Token accounting reported by provider or estimated fallback."""

    prompt_tokens: int = 0
    completion_tokens: int = 0


class LLMStreamChunk(BaseModel):
    """Normalized incremental chunk emitted by an LLM adapter."""

    kind: Literal["think", "answer", "usage"]
    text: str = ""
    usage: LLMUsage | None = None


class LLMCompletion(BaseModel):
    """Non-streaming completion result."""

    content: str
    reasoning_content: str = ""
    model: str
    provider: str
    raw_llm_used: bool
    usage: LLMUsage = Field(default_factory=LLMUsage)


class LLMStatusResponse(BaseModel):
    """Admin/Lecturer diagnostic status for configured LLM Gateway."""

    provider: str
    configured: bool
    reachable: bool
    raw_llm_available: bool
    model_name: str | None
    fast_model_name: str | None
    endpoint: str | None
    fallback_mode: str
    detail: str
