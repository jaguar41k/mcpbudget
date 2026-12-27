"""Local synthetic official MCP SDK peer for the standalone Verified A/B example."""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

from mcp.server import MCPServer
from mcp.types import CallToolResult, ContentBlock, TextContent


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--variant", default="compact")
    parser.add_argument("--trace", type=Path, required=True)
    parser.add_argument("--private-marker", default="")
    parser.add_argument("--stderr-marker", default="")
    parser.add_argument("--meta-marker", default="")
    parser.add_argument("--pid-file", type=Path)
    args = parser.parse_args()
    name = "other-example-peer" if args.variant == "different-name" else "verified-ab-example"
    version = "2" if args.variant == "extra-catalog" else "1"
    server = MCPServer[None](name, version=version)
    counts: dict[tuple[int, int, str], int] = {}
    if args.pid_file:
        args.pid_file.write_text(str(os.getpid()), encoding="ascii")
    if args.private_marker or args.stderr_marker:
        print(args.stderr_marker or args.private_marker, file=sys.stderr, flush=True)

    def list_items(limit: int, page: int = 0, group: str = "primary") -> CallToolResult:
        """Return deterministic synthetic records for the selected page."""
        key = (limit, page, group)
        n = counts.get(key, 0)
        counts[key] = n + 1
        with args.trace.open("a", encoding="utf-8") as handle:
            handle.write(
                json.dumps({"limit": limit, "page": page, "group": group, "trial": n}) + "\n"
            )
        if args.variant == "slow":
            time.sleep(8)
        if args.variant == "incomplete":
            return CallToolResult(
                content=[TextContent(type="text", text="incomplete")],
                result_type="input_required",
            )
        if args.variant == "error" or (args.variant == "warmup-error" and n == 0):
            return CallToolResult(
                content=[TextContent(type="text", text="synthetic error")], is_error=True
            )
        if args.variant in ("lines", "blank-lines"):
            if args.variant == "blank-lines":
                return CallToolResult(
                    content=[TextContent(type="text", text=""), TextContent(type="text", text="")]
                )
            lines = [f"line-{i}" for i in range(page * 2 + 1, page * 2 + 3)]
            return CallToolResult(content=[TextContent(type="text", text="\n".join(lines))])
        if args.variant in (
            "structured-only-large",
            "text-only-large",
            "structured-only-uneven",
            "structured-only-balanced",
        ):
            fixture_rows = [
                {
                    "id": str(i),
                    "data": ("x" * (512 if args.variant.endswith("large") else 100))
                    if i <= (1 if args.variant.endswith("large") else 2)
                    else "tiny",
                }
                for i in range(1, 5)
            ]
            if args.variant == "structured-only-balanced":
                fixture_rows[1], fixture_rows[2] = fixture_rows[2], fixture_rows[1]
            fixture_payload = {"rows": fixture_rows[page * 2 : (page + 1) * 2]}
            if args.variant == "text-only-large":
                return CallToolResult(
                    content=[
                        TextContent(type="text", text=json.dumps(fixture_payload, sort_keys=True))
                    ]
                )
            return CallToolResult(content=[], structured_content=fixture_payload)
        if args.variant == "tree":
            node = {"name": f"branch-{page}", "children": [{"name": "leaf", "kind": "file"}]}
            tree_payload = {"rows": [node]}
            return CallToolResult(
                content=[TextContent(type="text", text=json.dumps(tree_payload, sort_keys=True))],
                structured_content=tree_payload,
            )
        if args.variant == "short-lexeme":
            # Text JSON may encode the same finite binary64 with a shorter decimal spelling.
            text = '{"rows":[{"id":"' + str(page) + '","value":1e20,"label":"é"}]}'
            return CallToolResult(content=[TextContent(type="text", text=text)])
        rows: list[dict[str, Any]] = [
            {"id": str(i), "unit": "kg", "value": i} for i in range(1, limit + 1)
        ]
        audit = [{"id": "a0", "active": True}, {"id": "a1", "active": True}]
        if args.variant == "loss":
            rows.pop()
        if (
            args.variant in ("swap", "swap-typed")
            or (args.variant == "once" and n == 1)
            or (args.variant == "warmup-bad" and n == 0)
        ):
            rows[-1]["value"] = float(limit) if args.variant == "swap-typed" else limit + 1
        if args.variant == "aux":
            audit[1]["active"] = False
        if args.variant == "duplicate":
            rows[-1] = rows[0].copy()
        if args.variant == "reverse-order":
            rows.reverse()
        if args.variant == "shift-pages":
            rows[0], rows[limit // 2] = rows[limit // 2], rows[0]
        split = limit // 2 - int(args.variant == "split")
        payload: dict[str, Any] = {
            "rows": rows[:split] if page == 0 else rows[split:],
            "audit": [audit[page]],
            "empty": [],
        }
        padded = args.variant == "default" or (args.variant == "noisy" and n == 2)
        if args.variant == "mixed-a":
            padded = group == "primary" and limit == 4
        if args.variant == "mixed-b":
            padded = group != "primary" or limit != 4
        if padded:
            payload["notes"] = " redundant presentation" * 80
        if args.variant == "same-size-content":
            payload["notes"] = "alpha" if n == 0 else "gamma"
        if args.private_marker:
            # Unselected content may affect costs but must never appear in a public report.
            payload["private"] = args.private_marker
        text_payload = dict(payload)
        if args.variant == "parity":
            text_payload["unselected"] = "different text channel"
        content: list[ContentBlock] = [
            TextContent(type="text", text=json.dumps(text_payload, sort_keys=True))
        ]
        if args.variant == "bad-text":
            content = [TextContent(type="text", text="not json")]
        if args.meta_marker:
            return CallToolResult(
                content=content, structured_content=payload, _meta={"private": args.meta_marker}
            )
        return CallToolResult(content=content, structured_content=payload)

    if args.variant != "missing-tool":
        server.tool()(list_items)
    if args.variant == "extra-catalog":

        @server.tool()
        def unused() -> str:
            """Not selected by the workload allowlist."""
            return "unused"

    server.run(transport="stdio")


if __name__ == "__main__":
    main()
