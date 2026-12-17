"""Synthetic stdio MCP peer with a private trace of startup and declared calls."""

import argparse
import json
import os
from pathlib import Path
from typing import Any

import anyio
from mcp.server import MCPServer
from mcp.types import CallToolResult, TextContent


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trace", type=Path)
    trace = parser.parse_args().trace

    def append(event: dict[str, Any]) -> None:
        with trace.open("a", encoding="utf-8") as file:
            file.write(json.dumps(event, sort_keys=True) + "\n")

    append({"event": "start", "pid": os.getpid()})
    server = MCPServer[None]("workload-plan-fixture", version="1")

    @server.tool()
    async def fetch(
        key: str, page: int, requested: int, size: int, stall: bool, tag: str
    ) -> CallToolResult:
        """Return synthetic page records, or cooperatively wait in the deadline test."""
        append(
            {
                "event": "tools/call",
                "arguments": {
                    "key": key,
                    "page": page,
                    "requested": requested,
                    "size": size,
                    "stall": stall,
                    "tag": tag,
                },
            }
        )
        if stall:
            await anyio.sleep_forever()
        payload = {"items": [{"id": f"{key}-{page}-{i}"} for i in range(requested)]}
        return CallToolResult(
            content=[TextContent(type="text", text=json.dumps(payload, sort_keys=True))],
            structured_content=payload,
        )

    server.run(transport="stdio")


if __name__ == "__main__":
    main()
