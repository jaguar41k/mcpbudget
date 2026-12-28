"""Private, synchronous observation interface for one actual workload execution.

The ordinary execution path has no observer. No context-local or process-global
callback, payload copy, additional RPC, or tokenizer is installed by this module.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Protocol

from .tokenizers import Tokenizer

Phase = Literal["warmup", "measured"]
StructuredState = Literal["absent", "null", "value"]


@dataclass(frozen=True, slots=True)
class CallCoordinate:
    scenario: int
    size: int
    phase: Phase
    trial: int
    page: int


@dataclass(frozen=True, slots=True)
class TextCapture:
    index: int
    text: str
    primary_tokens: int


@dataclass(frozen=True, slots=True)
class CallCapture:
    """Ephemeral SDK-derived data; never written or retained by the numeric observer."""

    raw_serialized: str
    measured_serialized: str
    structured_serialized: str | None
    structured_state: StructuredState
    top_meta: bool
    content_present: bool
    content_count: int
    text: tuple[TextCapture, ...]
    response_tokens: int
    structured_tokens: int


class WorkloadObserver(Protocol):
    def start(self) -> None: ...

    def abort(self) -> None: ...

    def reserve(self, coordinate: CallCoordinate, raw_bytes: int, content_count: int) -> None: ...

    def catalog(self, serialized: str, tokens: int, tool_count: int) -> None: ...

    def arguments(self, scenario: int, size: int, serialized: str, tokens: int) -> None: ...

    def begin(self, coordinate: CallCoordinate) -> None: ...

    def complete(
        self, coordinate: CallCoordinate, capture: CallCapture, tokenizer: Tokenizer
    ) -> None: ...
