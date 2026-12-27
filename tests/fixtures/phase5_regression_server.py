"""Deterministic local-only MCP fixture for Phase 5.0 regression safety baselines."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from typing import Any

import anyio
from mcp.server import MCPServer
from mcp.types import CallToolResult, TextContent

VARIANTS = (
    "normal",
    "inflated",
    "missing",
    "value_sub",
    "type_sub",
    "inflated_value_sub",
    "empty",
    "channel_diverge",
    "secret_body",
    "slow",
    "resplit",
    "cross_dup",
    "secondary_bad",
    "size_second_bad",
)


def _compact(payload: dict[str, Any]) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--variant", choices=VARIANTS, default="normal")
    parser.add_argument("--trace", type=Path, default=None)
    parser.add_argument("--extra-marker", default="")
    args = parser.parse_args()
    variant: str = args.variant
    trace: Path | None = args.trace

    def record(event: dict[str, Any]) -> None:
        if trace is not None:
            with trace.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(event, sort_keys=True) + "\n")

    record({"event": "start", "pid": os.getpid(), "variant": variant})
    server = MCPServer[None]("phase5-gate-fixture", version="1")

    @server.tool()
    async def list_items(limit: int) -> CallToolResult:
        """Return the deterministic records for this workload size."""
        record({"event": "tools/call", "tool": "list_items", "limit": limit})
        if variant == "slow":
            await anyio.sleep_forever()
        if variant == "empty":
            payload: dict[str, Any] = {"items": []}
        else:
            stop = limit - 1 if variant == "missing" else limit
            items: list[dict[str, Any]] = [
                {"id": f"item-{i}", "value": i} for i in range(1, stop + 1)
            ]
            if variant in ("inflated", "inflated_value_sub") and items:
                items[0]["padding"] = "additional synthetic metadata " * 32
            if variant in ("value_sub", "inflated_value_sub") and items:
                items[0]["value"] = 9
            if variant == "type_sub" and items:
                items[0]["value"] = True
            if variant == "secret_body" and items:
                items[0]["note"] = "SECRET_BODY_CANARY"
            payload = {"items": items}

        if variant == "channel_diverge" and payload["items"]:
            text_payload = {
                "items": [dict(row) for row in payload["items"]],
            }
            text_payload["items"][0]["value"] = 9
            text = _compact(text_payload)
        else:
            text = _compact(payload)

        return CallToolResult(
            content=[TextContent(type="text", text=text)],
            structured_content=payload,
        )

    @server.tool()
    async def paged_catalog(size: int, page: int) -> CallToolResult:
        """Return deterministic paginated records and a secondary summary projection."""
        record({"event": "tools/call", "tool": "paged_catalog", "size": size, "page": page})
        half = size // 2
        if variant == "resplit":
            counts = (half + 1, size - (half + 1))
        else:
            counts = (half, size - half)

        start = 1 if page == 0 else counts[0] + 1
        end = start + counts[page]
        items: list[dict[str, Any]] = [
            {"id": f"rec-{i:02d}", "value": i, "bucket": f"s{size}"} for i in range(start, end)
        ]
        if variant == "cross_dup" and page == 1 and items:
            items[0] = {"id": "rec-01", "value": 1, "bucket": f"s{size}"}
        if variant == "size_second_bad" and size >= 6 and page == 1 and items:
            items[-1]["value"] = 999

        summary_count = len(items)
        if variant == "secondary_bad" and page == 1:
            summary_count = len(items) + 10
        summary = [{"id": f"page-{page}", "page": page, "count": summary_count}]
        payload = {"items": items, "summary": summary}
        text = _compact(payload)
        return CallToolResult(
            content=[TextContent(type="text", text=text)],
            structured_content=payload,
        )

    server.run(transport="stdio")


if __name__ == "__main__":
    main()
