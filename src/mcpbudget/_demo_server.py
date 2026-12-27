"""Only the fixed synthetic demo dataset; no file, network or client config I/O."""

import argparse
import json
import os
from typing import Annotated, Any, Literal

from mcp.server import MCPServer
from mcp.types import CallToolResult, TextContent
from pydantic import Field

from ._demo_lifetime import watch_parent

Case = Literal["normal", "inflated", "missing", "reduced"]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=("baseline", "current"))
    parser.add_argument("--owner-pid", type=int, required=True)
    args = parser.parse_args()
    watch_parent(args.owner_pid, lambda: os._exit(2))
    server = MCPServer[None]("mcpbudget-demo-fixture", version="1")

    @server.tool()
    def list_items(limit: Annotated[int, Field(ge=2, le=16)], case: Case) -> CallToolResult:
        """Return deterministic synthetic inventory items."""
        variant = (
            ("inflated" if case == "reduced" else "normal")
            if args.phase == "baseline"
            else ("normal" if case == "reduced" else case)
        )
        stop = limit - (variant == "missing")
        items: list[dict[str, Any]] = [{"id": f"item-{i}", "value": i} for i in range(1, stop + 1)]
        if variant == "inflated":
            items[0]["metadata"] = "Additional synthetic context outside the checked fields. " * 24
        payload = {"items": items}
        return CallToolResult(
            content=[
                TextContent(
                    type="text", text=json.dumps(payload, sort_keys=True, separators=(",", ":"))
                )
            ],
            structured_content=payload,
        )

    server.run(transport="stdio")


if __name__ == "__main__":
    main()
