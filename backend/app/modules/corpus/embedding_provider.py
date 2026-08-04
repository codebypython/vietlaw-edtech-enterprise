"""Pluggable Embedding Provider (OpenAI-compatible API or deterministic 384-d n-gram projection)."""

from __future__ import annotations

import hashlib
import math
from collections.abc import Sequence
from typing import Protocol

import httpx

from app.core.config import Settings
from app.modules.corpus.text_normalizer import fold_vietnamese_accents, normalize_nfc


class EmbeddingProvider(Protocol):
    """Protocol for pluggable text embedding backends."""

    @property
    def backend_name(self) -> str:
        """Honest identifier of the active embedding backend."""
        ...

    @property
    def dimension(self) -> int:
        """Vector dimensionality."""
        ...

    async def embed_texts(self, texts: Sequence[str]) -> list[list[float]]:
        """Compute L2-normalized embeddings for input texts."""
        ...


class DeterministicNgramEmbeddingProvider:
    """Fast, zero-dependency L2-normalized 384-d Vietnamese n-gram + token projection."""

    def __init__(self, dim: int = 384) -> None:
        self._dim = dim

    @property
    def backend_name(self) -> str:
        return f"deterministic_ngram_{self._dim}d"

    @property
    def dimension(self) -> int:
        return self._dim

    def embed_sync(self, text: str) -> list[float]:
        vec = [0.0] * self._dim
        nfc = normalize_nfc(text).lower()
        folded = fold_vietnamese_accents(nfc)

        tokens = [tok for tok in folded.split() if tok]
        features: list[tuple[str, float]] = [(f"w:{t}", 2.0) for t in tokens]
        for idx in range(len(tokens) - 1):
            features.append((f"bi:{tokens[idx]}_{tokens[idx + 1]}", 1.5))

        compact = folded.replace(" ", "_")
        for n in (3, 4):
            if len(compact) >= n:
                for i in range(len(compact) - n + 1):
                    features.append((f"c{n}:{compact[i : i + n]}", 0.6))

        if not features:
            vec[0] = 1.0
            return vec

        for feat, weight in features:
            digest = hashlib.blake2b(feat.encode("utf-8"), digest_size=8).digest()
            bucket = int.from_bytes(digest[:4], "big") % self._dim
            sign = 1.0 if (digest[4] & 1) == 0 else -1.0
            vec[bucket] += sign * weight

        norm = math.sqrt(sum(v * v for v in vec))
        if norm <= 1e-12:
            vec[0] = 1.0
            return vec
        return [round(v / norm, 6) for v in vec]

    async def embed_texts(self, texts: Sequence[str]) -> list[list[float]]:
        return [self.embed_sync(item) for item in texts]


class OpenAICompatibleEmbeddingProvider:
    """Async OpenAI-compatible /embeddings client with graceful fallback."""

    def __init__(
        self,
        *,
        api_url: str,
        api_key: str,
        model_name: str,
        dim: int = 384,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._api_url = api_url.rstrip("/")
        self._api_key = api_key
        self._model_name = model_name or "text-embedding-3-small"
        self._dim = dim
        self._client = http_client

    @property
    def backend_name(self) -> str:
        return f"openai_compatible:{self._model_name}"

    @property
    def dimension(self) -> int:
        return self._dim

    async def embed_texts(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []
        headers = {"Content-Type": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        payload = {
            "model": self._model_name,
            "input": list(texts),
            "dimensions": self._dim,
        }
        if self._client is not None:
            resp = await self._client.post(
                f"{self._api_url}/embeddings", json=payload, headers=headers, timeout=15.0
            )
            resp.raise_for_status()
            data = resp.json()["data"]
        else:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.post(
                    f"{self._api_url}/embeddings", json=payload, headers=headers
                )
                resp.raise_for_status()
                data = resp.json()["data"]
        ordered = sorted(data, key=lambda item: int(item["index"]))
        return [[float(x) for x in item["embedding"][: self._dim]] for item in ordered]


def build_embedding_provider(
    settings: Settings,
    http_client: httpx.AsyncClient | None = None,
) -> EmbeddingProvider:
    """Construct configured embedding provider without heavyweight local PyTorch locks."""
    if settings.embedding_api_url.strip():
        return OpenAICompatibleEmbeddingProvider(
            api_url=settings.embedding_api_url.strip(),
            api_key=settings.embedding_api_key.strip(),
            model_name=settings.embedding_model_name.strip(),
            dim=settings.embedding_dim,
            http_client=http_client,
        )
    return DeterministicNgramEmbeddingProvider(dim=settings.embedding_dim)
