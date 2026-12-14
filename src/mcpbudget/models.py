"""Internal discovery data and public measurement records."""

from dataclasses import dataclass
from typing import Any


class InspectionError(Exception):
    """A fixed, safe diagnostic for users. Never include a remote error body."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def unwrap_exception(exc: Exception) -> Exception:
    """Extract the highest-priority leaf from nested ExceptionGroups."""
    if not isinstance(exc, ExceptionGroup):
        return exc
    leaves: list[Exception] = []
    stack: list[BaseException] = list(reversed(exc.exceptions))
    while stack:
        current = stack.pop()
        if isinstance(current, BaseExceptionGroup):
            stack.extend(reversed(current.exceptions))
        elif isinstance(current, Exception):
            leaves.append(current)
    for leaf in leaves:
        if isinstance(leaf, InspectionError):
            return leaf
    for leaf in leaves:
        if isinstance(leaf, TimeoutError):
            return leaf
    return leaves[0] if leaves else exc


@dataclass(frozen=True)
class Catalog:
    protocol_version: str
    tools: list[dict[str, Any]]
    server_name: str | None = None
    server_version: str | None = None


def safe_identifier(value: str) -> bool:
    return 0 < len(value) <= 256 and value.isprintable() and "##[" not in value


@dataclass(frozen=True)
class ToolEstimate:
    name: str
    tokens: int
    bytes: int
    name_tokens: int
    description_tokens: int
    input_schema_tokens: int
    output_schema_tokens: int


@dataclass(frozen=True)
class Report:
    server_id: str
    transport: str
    protocol_version: str
    tokenizer: str
    encoding: str
    sdk_version: str
    mcpbudget_version: str
    tool_count: int
    total_schema_tokens: int
    total_schema_bytes: int
    tools: list[ToolEstimate]
    format_version: int = 1
    measurement: str = "estimated_serialized_json"
    serialization: str = "sdk-tool-array-v1"
