"""Private compact catalog observations and bounded collection state.

Only SDK-visible canonical fields participate. Raw tool names and keyed digests
remain in memory; the report contains numeric, series-local identities only.
"""

from __future__ import annotations

import hashlib
import math
import secrets
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal, cast

from .inspection import canonical_json
from .models import InspectionError

Blocking = Literal[
    "order", "membership", "description", "input_schema", "output_schema", "tool_metadata"
]
Dimension = Literal[
    "order",
    "membership",
    "description",
    "input_schema",
    "output_schema",
    "tool_metadata",
    "pagination",
    "server_metadata",
    "cache_metadata",
    "result_metadata",
]
Scope = Literal["fresh_process", "in_process"]
Profile = Literal["quick", "standard", "deep"]
Reason = Literal[
    "no_tools_capability",
    "input_required",
    "unknown_result",
    "invalid_catalog",
    "unsafe_tool_name",
    "duplicate_tool",
    "page_limit",
    "catalog_limit",
    "series_bytes_limit",
    "series_records_limit",
    "transport",
    "process_timeout",
    "total_deadline",
    "cancelled",
    "unsupported_protocol",
    "protocol_mismatch",
    "analysis_deadline",
    "unassessed_policy",
]
BLOCKING: tuple[Blocking, ...] = (
    "order",
    "membership",
    "description",
    "input_schema",
    "output_schema",
    "tool_metadata",
)
DIMENSIONS: tuple[Dimension, ...] = (
    *BLOCKING,
    "pagination",
    "server_metadata",
    "cache_metadata",
    "result_metadata",
)
SCOPES: tuple[Scope, ...] = ("fresh_process", "in_process")
PROFILES: dict[Profile, tuple[int, int]] = {"quick": (2, 2), "standard": (5, 2), "deep": (30, 2)}
Protocol = Literal["2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25", "2026-07-28"]
FieldPath = Literal[
    "relative_order",
    "name",
    "description",
    "inputSchema",
    "outputSchema",
    "toolMetadata",
    "page_sizes",
    "serverInfo/instructions",
    "ttlMs/cacheScope",
    "_meta",
]
PROTOCOLS: tuple[Protocol, ...] = (
    "2024-11-05",
    "2025-03-26",
    "2025-06-18",
    "2025-11-25",
    "2026-07-28",
)
MODERN: Protocol = "2026-07-28"
FIELD_DIMENSIONS: tuple[Blocking, ...] = (
    "description",
    "input_schema",
    "output_schema",
    "tool_metadata",
)
FIELD_PATH: dict[Dimension, FieldPath] = {
    "order": "relative_order",
    "membership": "name",
    "description": "description",
    "input_schema": "inputSchema",
    "output_schema": "outputSchema",
    "tool_metadata": "toolMetadata",
    "pagination": "page_sizes",
    "server_metadata": "serverInfo/instructions",
    "cache_metadata": "ttlMs/cacheScope",
    "result_metadata": "_meta",
}
CATALOG_BYTES = 4 * 1024 * 1024
SERIES_BYTES = 128 * 1024 * 1024
SERIES_RECORDS = 250_000
EXAMPLES = 20


class Stop(Exception):
    """A fixed reason, never an arbitrary server error."""

    def __init__(self, reason: Reason):
        self.reason = reason
        super().__init__(reason)


@dataclass(frozen=True)
class Settings:
    profile: Profile
    runs: int
    in_process: int
    max_total_seconds: float
    fail_on: tuple[Blocking, ...]
    probability: float | None = None

    @classmethod
    def resolve(
        cls,
        profile: str,
        runs: int | None,
        in_process: int | None,
        max_total_seconds: float,
        fail_on: list[str],
        probability: float | None,
    ) -> Settings:
        if profile not in PROFILES:
            raise InspectionError("config", "Choose profile quick, standard or deep.")
        chosen = profile
        n, k = PROFILES[chosen]
        n = runs if runs is not None else n
        k = in_process if in_process is not None else k
        if type(n) is not int or not 2 <= n <= 100 or type(k) is not int or not 1 <= k <= 10:
            raise InspectionError("config", "Runs must be 2-100 and in-process traversals 1-10.")
        if (
            isinstance(max_total_seconds, bool)
            or not math.isfinite(max_total_seconds)
            or not 1 <= max_total_seconds <= 3600
        ):
            raise InspectionError(
                "config", "Total deadline must be finite and between 1 and 3600 seconds."
            )
        if any(name not in BLOCKING for name in fail_on):
            raise InspectionError("config", "Unknown or unsupported catalog stability policy.")
        if probability is not None and (
            isinstance(probability, bool)
            or not math.isfinite(probability)
            or not 0 < probability < 1
        ):
            raise InspectionError(
                "config", "Assumed probability must be finite and strictly between 0 and 1."
            )
        return cls(
            chosen,
            n,
            k,
            float(max_total_seconds),
            tuple(cast(Blocking, key) for key in sorted(set(fail_on))),
            probability,
        )


def detection_probability(p: float, n: int) -> float:
    q = min(p, 1.0 - p)
    return min(1.0, max(0.0, -math.expm1(n * math.log1p(-q)) - q**n))


@dataclass(frozen=True, slots=True, order=True)
class Point:
    process: int
    traversal: int


Digests = tuple[bytes, bytes, bytes, bytes]


@dataclass(frozen=True, slots=True)
class Observation:
    point: Point
    protocol: Protocol
    names: tuple[int, ...]
    definitions: dict[int, Digests]
    page_sizes: tuple[int, ...]
    server_metadata: bytes
    cache_metadata: tuple[bytes, ...] | None
    result_metadata: tuple[bytes, ...]


@dataclass
class IdentityTable:
    """Series-local identities; no external name mapping or unkeyed hashes."""

    names: dict[str, int] = field(default_factory=dict)
    key: bytes = field(default_factory=lambda: secrets.token_bytes(32), repr=False)

    def identity(self, name: str) -> int:
        return self.names.setdefault(name, len(self.names) + 1)

    def digest(self, value: Any) -> bytes:
        data = canonical_json(value).encode("utf-8")
        return hashlib.blake2b(data, key=self.key, digest_size=32).digest()

    def field(self, payload: dict[str, Any], key: str) -> bytes:
        return self.digest([True, payload[key]] if key in payload else [False])

    def tool(self, payload: dict[str, Any]) -> Digests:
        return (
            self.field(payload, "description"),
            self.field(payload, "inputSchema"),
            self.field(payload, "outputSchema"),
            self.digest(
                {
                    key: value
                    for key, value in payload.items()
                    if key not in {"name", "description", "inputSchema", "outputSchema"}
                }
            ),
        )


@dataclass
class Budget:
    """Monotonic work budget, charging failed traversals as well as successful ones."""

    catalog_limit: int = CATALOG_BYTES
    byte_limit: int = SERIES_BYTES
    record_limit: int = SERIES_RECORDS
    consumed_bytes: int = 0
    consumed_records: int = 0
    walk_bytes: int = 0
    walk_records: int = 0

    def remaining(self) -> None:
        if self.consumed_bytes >= self.byte_limit:
            raise Stop("series_bytes_limit")
        if self.consumed_records >= self.record_limit:
            raise Stop("series_records_limit")

    def begin(self) -> None:
        self.remaining()
        self.walk_bytes = 2
        self.walk_records = 0
        self._charge_bytes(2)

    def _charge_bytes(self, size: int) -> None:
        # Do not silently drop rejected work; cap the reported charged counter at the limit.
        total = self.consumed_bytes + size
        self.consumed_bytes = min(total, self.byte_limit)
        if total > self.byte_limit:
            raise Stop("series_bytes_limit")

    def record(self) -> None:
        self.remaining()
        self.consumed_records += 1

    def definition(self, size: int) -> None:
        cost = size + int(self.walk_records > 0)
        self.walk_bytes += cost
        self.walk_records += 1
        try:
            self._charge_bytes(cost)
        except Stop:
            if self.walk_bytes > self.catalog_limit:
                raise Stop("catalog_limit") from None
            raise
        if self.walk_bytes > self.catalog_limit:
            raise Stop("catalog_limit")

    def before_request(self) -> None:
        self.remaining()
        # A page may be empty; the catalog boundary allows an exactly full
        # array. Every additional definition is checked before accumulation.


@dataclass
class Deadline:
    ends: float
    clock: Callable[[], float]

    def remaining(self) -> float:
        return max(0.0, self.ends - self.clock())

    def check(self, reason: Reason = "total_deadline") -> None:
        if self.remaining() <= 0:
            raise Stop(reason)
