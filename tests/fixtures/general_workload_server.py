"""Synthetic multi-revision MCP server for testing generalized M3 workloads."""

import argparse
import json
import time
from typing import Annotated

from mcp.server import MCPServer
from pydantic import Field


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "mode",
        choices=("baseline", "inflated", "missing", "duplicate", "slow", "oversized"),
    )
    parser.add_argument("--version", dest="server_version", default="1.0.0")
    parser.add_argument("--log", default="")
    args = parser.parse_args()
    mode = args.mode
    log_path = args.log

    server = MCPServer[None]("general-fixture", version=args.server_version)

    def _record_call(name: str) -> None:
        if log_path:
            with open(log_path, "a", encoding="utf-8") as handle:
                handle.write(f"{name}\n")

    @server.tool()
    def list_items(limit: Annotated[int, Field(ge=1, le=50)]) -> str:
        """Return text-listed items with optional metadata."""
        _record_call("list_items")
        if mode == "slow":
            time.sleep(2.0)
        if mode == "oversized":
            return "[FILE] " + ("x" * 10000)
        items = [f"[FILE] item-{i:03d}.txt" for i in range(1, limit + 1)]
        if mode == "inflated":
            items = [
                f"[FILE] item-{i:03d}.txt" + ("   " + "extra context metadata " * 4)
                for i in range(1, limit + 1)
            ]
            # Keep valid prefix line format while bloating with extra text block
            return "\n".join([f"[FILE] item-{i:03d}.txt" for i in range(1, limit + 1)]) + (
                "\nTotal: " + "verbose summary metadata " * (limit * 2)
            )
        if mode == "missing":
            items = items[:-1]
        elif mode == "duplicate" and len(items) >= 2:
            items[-1] = items[0]
        return "\n".join(items)

    @server.tool()
    def paged_items(
        page_size: Annotated[int, Field(ge=1, le=50)],
        page_idx: Annotated[int, Field(ge=0, le=10)],
    ) -> str:
        """Return a JSON array page of deterministic records."""
        _record_call("paged_items")
        start = page_idx * page_size + 1
        end = start + page_size
        rows = [{"id": f"rec-{i:03d}", "label": f"Item {i}"} for i in range(start, end)]
        if mode == "duplicate" and page_idx > 0 and rows:
            rows[0] = {"id": "rec-001", "label": "Item 1"}
        return json.dumps({"items": rows})

    @server.tool()
    def forbidden_tool() -> str:
        """Must never be called by allowlisted workloads."""
        _record_call("forbidden_tool")
        return "FORBIDDEN"

    server.run(transport="stdio")


if __name__ == "__main__":
    main()
