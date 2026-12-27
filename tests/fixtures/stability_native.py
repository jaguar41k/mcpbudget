"""Real official SDK on the server side, with deterministic registration order."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

from mcp.server import MCPServer
from mcp.types import CallToolResult, InputRequiredResult, ListToolsResult, Tool
from stability_peer import claim  # type: ignore[import-not-found]  # sibling fixture script


class LocalServer(MCPServer[Any]):
    counter = 0
    mode = "stable"
    run_number = 1
    trace: Any

    async def _handle_list_tools(self, ctx: Any, params: Any) -> ListToolsResult:
        print("tools/list", file=self.trace, flush=True)
        self.counter += 1
        names = ["a", "b", "c"]
        if (
            self.mode == "swap"
            and self.run_number == 2
            or self.mode == "inner"
            and self.counter % 2 == 0
        ):
            names.reverse()
        return ListToolsResult(
            tools=[Tool(name=name, input_schema={"type": "object"}) for name in names],
            ttl_ms=60000,
            cache_scope="private",
            result_type="complete",
        )

    async def _handle_call_tool(
        self, ctx: Any, params: Any
    ) -> CallToolResult | InputRequiredResult:
        print("tools/call", file=self.trace, flush=True)
        raise RuntimeError("discovery must never call a tool")


def main() -> None:
    server = LocalServer("synthetic-stability-sdk", version="1")
    server.mode = sys.argv[1]
    server.run_number, server.trace = claim(Path(sys.argv[2]))
    server.run(transport="stdio")


if __name__ == "__main__":
    main()
