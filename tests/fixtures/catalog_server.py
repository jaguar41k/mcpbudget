"""Two revisions of a synthetic legacy MCP server. Record every request method."""

import json
import sys
from pathlib import Path
from typing import Any


def main(version: str, transcript: Path) -> None:
    search: dict[str, Any] = {
        "name": "search",
        "description": "PRIVATE description",
        "inputSchema": {"type": "object"},
    }
    if version == "2.0":
        search["inputSchema"]["properties"] = {"query": {"type": "string"}}
        search["outputSchema"] = {
            "type": "object",
            "properties": {"results": {"type": "string", "description": "PRIVATE schema"}},
        }
    alias = {"name": "ping" if version == "1.0" else "status", "inputSchema": {"type": "object"}}
    with transcript.open("a", encoding="utf-8") as log:
        print("PRIVATE child log", file=sys.stderr, flush=True)
        for line in sys.stdin:
            request = json.loads(line)
            method = request["method"]
            print(method, file=log, flush=True)
            if "id" not in request:
                continue
            response: dict[str, Any] = {"jsonrpc": "2.0", "id": request["id"]}
            if method == "initialize":
                response["result"] = {
                    "protocolVersion": "2025-11-25",
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "catalog-test", "version": version},
                    "instructions": "PRIVATE instructions",
                }
            elif method == "tools/list":
                response["result"] = {"tools": [search, alias]}
            else:
                response["error"] = {"code": -32601, "message": "PRIVATE unknown method"}
            print(json.dumps(response), flush=True)


if __name__ == "__main__":
    main(sys.argv[1], Path(sys.argv[2]))
