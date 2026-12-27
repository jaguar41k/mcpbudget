"""Independent equivalent response fixture for ordinary workload check tests."""

import argparse
import json
from typing import Any

from mcp.server import MCPServer
from mcp.types import CallToolResult, TextContent


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "variant", choices=("compact", "expanded", "missing", "replaced", "combined")
    )
    variant = parser.parse_args().variant
    server = MCPServer[None]("demo-independent-peer", version="1")

    @server.tool()
    def list_items(limit: int) -> CallToolResult:
        """Independent test catalog, response only comparable to the demo."""
        data: list[dict[str, Any]] = []
        for idx in range(limit):
            value = idx + 1
            data.append({"value": value, "id": "item-" + str(value)})
        if variant == "missing":
            data.pop()
        if variant in ("replaced", "combined"):
            data[0]["value"] = True
        if variant in ("expanded", "combined"):
            data[0]["metadata"] = "Additional synthetic context outside the checked fields. " * 24
        body = {"items": data}
        return CallToolResult(
            content=[
                TextContent(
                    type="text", text=json.dumps(body, separators=(",", ":"), sort_keys=True)
                )
            ],
            structured_content=body,
        )

    server.run(transport="stdio")


if __name__ == "__main__":
    main()
