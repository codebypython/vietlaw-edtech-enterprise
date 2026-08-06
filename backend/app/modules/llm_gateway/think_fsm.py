"""Stateful streaming demuxer separating <think>...</think> and reasoning_content from answer."""

from __future__ import annotations

from typing import Literal

StreamChannel = Literal["think", "answer"]

_OPEN_TAGS: tuple[str, ...] = ("<think>", "<{think>", "{think>")
_CLOSE_TAGS: tuple[str, ...] = ("</think>", "</{think>", "{/think>")
_ALL_TAGS: tuple[str, ...] = _OPEN_TAGS + _CLOSE_TAGS


def _find_earliest_tag(text: str, tags: tuple[str, ...]) -> tuple[int, str]:
    best_idx = -1
    best_tag = ""
    low = text.lower()
    for tag in tags:
        idx = low.find(tag)
        if idx != -1 and (best_idx == -1 or idx < best_idx):
            best_idx = idx
            best_tag = tag
    return best_idx, best_tag


def _longest_tag_prefix_suffix(text: str, tags: tuple[str, ...]) -> int:
    """Return length of trailing suffix of text that could start any delimiter tag."""
    low = text.lower()
    max_len = min(len(low), max(len(t) for t in tags) - 1)
    for size in range(max_len, 0, -1):
        suffix = low[-size:]
        if any(tag.startswith(suffix) for tag in tags):
            return size
    return 0


class ThinkStreamDemuxer:
    """Real-time finite state machine handling both <think> tags and delta.reasoning_content."""

    def __init__(self) -> None:
        self._in_think = False
        self._buffer = ""

    @property
    def in_think(self) -> bool:
        return self._in_think

    def feed_delta(
        self,
        *,
        content: str | None = None,
        reasoning_content: str | None = None,
    ) -> list[tuple[StreamChannel, str]]:
        """Demux an incoming provider delta chunk into typed ('think' | 'answer') segments."""
        emissions: list[tuple[StreamChannel, str]] = []
        if reasoning_content:
            emissions.append(("think", reasoning_content))
        if content:
            emissions.extend(self.feed_text(content))
        return emissions

    def feed_text(self, chunk: str) -> list[tuple[StreamChannel, str]]:
        """Feed raw text delta and emit segments while buffering partial BPE delimiter tags."""
        if not chunk:
            return []
        self._buffer += chunk
        emissions: list[tuple[StreamChannel, str]] = []

        while self._buffer:
            tags = _CLOSE_TAGS if self._in_think else _ALL_TAGS
            idx, matched = _find_earliest_tag(self._buffer, tags)
            if idx != -1:
                if idx > 0:
                    channel: StreamChannel = "think" if self._in_think else "answer"
                    emissions.append((channel, self._buffer[:idx]))
                self._buffer = self._buffer[idx + len(matched) :]
                if self._in_think or matched in _OPEN_TAGS:
                    self._in_think = not self._in_think
                # Stray closing tag while outside <think> is stripped silently.
                continue

            hold_len = _longest_tag_prefix_suffix(self._buffer, tags)
            emit_len = len(self._buffer) - hold_len
            if emit_len > 0:
                channel = "think" if self._in_think else "answer"
                emissions.append((channel, self._buffer[:emit_len]))
                self._buffer = self._buffer[emit_len:]
            break

        return emissions

    def flush(self) -> list[tuple[StreamChannel, str]]:
        """Flush any remaining buffered characters at end of stream."""
        if not self._buffer:
            return []
        channel: StreamChannel = "think" if self._in_think else "answer"
        rem = self._buffer
        self._buffer = ""
        return [(channel, rem)]
