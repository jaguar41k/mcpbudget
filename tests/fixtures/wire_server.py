"""Small JSON-RPC peer for observing the client's actual requests over stdio."""

import json
import sys
from pathlib import Path
from typing import Any


def main(mode: str, transcript: Path) -> None:
    print("PRIVATE child stderr", file=sys.stderr, flush=True)
    metadata = {"resultType": "complete", "cacheScope": "private", "ttlMs": 0}
    with transcript.open("w", encoding="utf-8") as log:
        for line in sys.stdin:
            request = json.loads(line)
            method = request["method"]
            cursor = request.get("params", {}).get("cursor")
            print(json.dumps([method, cursor]), file=log, flush=True)
            if "id" not in request:
                continue
            response: dict[str, Any] = {"jsonrpc": "2.0", "id": request["id"]}
            if method == "server/discover":
                response["result"] = {
                    **metadata,
                    "supportedVersions": ["2026-07-28"],
                    "capabilities": {} if mode == "no-tools" else {"tools": {}},
                    "instructions": "PRIVATE instruction",
                }
            elif method == "tools/list" and mode == "wait":
                # Never answer the request. Exit as soon as the client closes stdin.
                continue
            elif method == "tools/list" and mode == "incomplete":
                response["result"] = {**metadata, "resultType": "input_required", "tools": []}
            elif method == "tools/list" and mode != "rpc-error":
                first = cursor is None
                tool = {
                    "name": "zulu" if first or mode == "duplicate" else "alpha",
                    "description": "PRIVATE résumé <|endoftext|>",
                    "inputSchema": {"type": "object"},
                    "annotations": {"readOnlyHint": True},
                }
                response["result"] = {**metadata, "tools": [tool]}
                if first:
                    # Even an empty string is a valid opaque cursor.
                    response["result"]["nextCursor"] = ""
            else:
                response["error"] = {"code": -32603, "message": "PRIVATE error"}
            print(json.dumps(response), flush=True)


if __name__ == "__main__":
    main(sys.argv[1], Path(sys.argv[2]))
