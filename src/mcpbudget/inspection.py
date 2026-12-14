"""Measure compact, sorted JSON independently of server order and pagination."""

import json
from importlib.metadata import version
from typing import Any

from . import package_version
from .models import Catalog, InspectionError, Report, ToolEstimate, safe_identifier
from .tokenizers import Tokenizer

MAX_CATALOG_BYTES = 4 * 1024 * 1024


def check_catalog_size(size: int) -> None:
    if size > MAX_CATALOG_BYTES:
        raise InspectionError("measurement", "Serialized catalog exceeds the 4 MiB limit.")


def canonical_json(value: object) -> str:
    """The serialization used for definitions, schemas and the complete catalog."""
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    )


def _measure_tool(tool: dict[str, Any], tokenizer: Tokenizer) -> ToolEstimate:
    name = tool["name"]
    if not safe_identifier(name):
        raise InspectionError("measurement", "Unsafe or oversized tool identifier.")
    definition = canonical_json(tool)
    output = tool.get("outputSchema")
    return ToolEstimate(
        name=name,
        tokens=tokenizer.count(definition),
        bytes=len(definition.encode("utf-8")),
        name_tokens=tokenizer.count(name),
        description_tokens=tokenizer.count(tool.get("description") or ""),
        input_schema_tokens=tokenizer.count(canonical_json(tool["inputSchema"])),
        output_schema_tokens=tokenizer.count(canonical_json(output)) if output is not None else 0,
    )


def measure(catalog: Catalog, tokenizer: Tokenizer, *, server_id: str, transport: str) -> Report:
    """Estimate the SDK-visible catalog. Only identifiers and metrics leave this function."""
    try:
        names: set[str] = set()
        for tool in catalog.tools:
            name = tool["name"]
            if not isinstance(name, str) or not safe_identifier(name):
                raise InspectionError("measurement", "Unsafe or oversized tool identifier.")
            if name in names:
                raise InspectionError("duplicate_tool", "Catalog contains a duplicate tool name.")
            names.add(name)
        ordered = sorted(catalog.tools, key=lambda tool: tool["name"])
        payload = canonical_json(ordered)
        size = len(payload.encode("utf-8"))
        check_catalog_size(size)
        estimates = [_measure_tool(tool, tokenizer) for tool in ordered]
        return Report(
            server_id=server_id,
            transport=transport,
            protocol_version=catalog.protocol_version,
            tokenizer=tokenizer.name,
            encoding=tokenizer.encoding,
            sdk_version=version("mcp"),
            mcpbudget_version=package_version(),
            tool_count=len(ordered),
            total_schema_tokens=tokenizer.count(payload),
            total_schema_bytes=size,
            tools=estimates,
        )
    except (ValueError, KeyError, TypeError, RecursionError):
        raise InspectionError(
            "measurement", "Invalid or excessively nested tool metadata."
        ) from None
