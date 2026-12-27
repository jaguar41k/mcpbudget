"""Local synthetic official MCP SDK peer used only by Phase 5.2.3 tests."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from mcp.server import MCPServer
from mcp.types import CallToolResult, TextContent


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--fixture", required=True, type=Path)
    parser.add_argument("--trace", required=True, type=Path)
    parser.add_argument("--private-marker", default="")
    args = parser.parse_args()
    scripted = json.loads(args.fixture.read_text(encoding="utf-8"))
    count: dict[int, int] = {}
    server = MCPServer[None]("phase523-local-synthetic", version="1.0")

    @server.tool()
    def list_items(limit: int, page: int = 0, hidden_arg: str = "") -> CallToolResult:
        """Return the deterministic authored test catalog; never access external data."""
        i = count.get(page, 0)
        count[page] = i + 1
        with args.trace.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps({"event": "call", "page": page, "trial": i}) + "\n")
        entries = scripted[str(page)]
        payload: dict[str, Any] = entries[min(i, len(entries) - 1)]
        return CallToolResult(
            content=[TextContent(type="text", text=json.dumps(payload, sort_keys=True))],
            structured_content=payload,
        )

    server.run(transport="stdio")


if __name__ == "__main__":
    main()
