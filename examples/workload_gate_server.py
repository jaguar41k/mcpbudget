"""Deterministic, local-only MCP workload for the CI gate and its negative controls."""

import argparse
import json
from typing import Any

from mcp.server import MCPServer
from mcp.types import CallToolResult, TextContent


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--variant", choices=("normal", "inflated", "missing"), default="normal")
    variant = parser.parse_args().variant
    server = MCPServer[None]("workload-gate-fixture", version="1")

    @server.tool()
    def list_items(limit: int) -> CallToolResult:
        """Return the deterministic records for this workload size."""
        stop = limit - (variant == "missing")
        payload: dict[str, Any] = {
            "items": [{"id": f"item-{i}", "value": i} for i in range(1, stop + 1)]
        }
        if variant == "inflated":
            payload["items"][0]["padding"] = "additional synthetic metadata " * 32
        text = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        return CallToolResult(
            content=[TextContent(type="text", text=text)], structured_content=payload
        )

    server.run(transport="stdio")


if __name__ == "__main__":
    main()
