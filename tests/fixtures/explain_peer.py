"""Reviewed synthetic stdio peer and independent numeric oracle, never imports MCPBudget."""

from __future__ import annotations

import argparse
import asyncio
import base64
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

import tiktoken
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server
from mcp.types import (
    AudioContent,
    BlobResourceContents,
    CallToolRequestParams,
    CallToolResult,
    ContentBlock,
    EmbeddedResource,
    ImageContent,
    ListToolsResult,
    PaginatedRequestParams,
    ResourceLink,
    TextContent,
    TextResourceContents,
    Tool,
)
from mcp_types import SERVER_INFO_META_KEY
from mcp_types.methods import serialize_server_result
from mcp_types.version import MODERN_PROTOCOL_VERSIONS


def compact(value: object) -> str:
    return json.dumps(
        value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    )


def records(size: int, page: int, pages: int) -> list[dict[str, Any]]:
    return [
        {
            "id": str(i),
            "value": i,
            "float": 1.0,
            "negative_zero": -0.0,
            "truth": True,
            "nested": {"null": None, "text": 'é🙂 <|endoftext|> \\ " Ω'},
        }
        for i in range(size * (page - 1) // pages + 1, size * page // pages + 1)
    ]


def response(
    variant: str, size: int, page: int, pages: int, attempt: int, marker: str, padding: str
) -> CallToolResult:
    if variant == "slow":
        time.sleep(8)
    if variant == "error" or (variant == "warmup-error" and attempt == 1):
        return CallToolResult(
            content=[TextContent(type="text", text="fixture error")], is_error=True
        )
    if variant == "incomplete":
        return CallToolResult(content=[], result_type="input_required")
    rows = records(size, page, pages)
    if variant == "loss" and page == pages:
        rows.pop()
    if variant == "swap" and page == pages:
        rows[-1]["value"] = rows[-1]["value"] + 1
    if variant == "reverse":
        rows.reverse()
    payload: dict[str, Any] = {"rows": rows, "audit": [{"id": f"a{page}", "active": True}]}
    if (
        variant == "padded"
        or (variant == "mixed-a" and size == 4)
        or (variant == "mixed-b" and size != 4)
    ):
        payload["padding"] = " redundant local presentation" * 50
    if variant == "unstable":
        payload["padding"] = "alpha" if attempt % 2 else "gamma"
    if variant == "large":
        payload["padding"] = " local structured data é🙂 0123456789" * 900
    if padding:
        payload["padding"] = padding
    if marker:
        payload["hidden-" + marker] = {"_meta": marker}
    text = compact(payload)
    content: list[ContentBlock] = [TextContent(type="text", text=text)]
    if variant in ("split", "split-inside"):
        cut = text.index(":") + 1
        if variant == "split-inside":
            cut = text.index("endoftext") + 3
        content = [
            TextContent(type="text", text=text[:cut]),
            TextContent(type="text", text=text[cut:]),
        ]
    if variant in ("nontext", "mixed-blocks"):
        image = ImageContent(type="image", mime_type="image/png", data="AA==")
        content = [image] if variant == "nontext" else [content[0], image]
    if variant == "empty-content" or (variant == "partial-text" and page == 1):
        content = []
    if variant == "empty-block":
        content = [TextContent(type="text", text="")]
    if variant == "empty-blocks":
        content = [TextContent(type="text", text=""), TextContent(type="text", text="")]
    if variant == "lf-only" or (variant == "lf-warmup" and attempt == 1):
        content = [TextContent(type="text", text="") for _ in range(12)]
    if variant == "empty-array-split":
        content = [TextContent(type="text", text=value) for value in ("[", "", "]")]
    if variant in ("all-kinds", "all-kinds-large"):
        data = base64.b64encode(bytes(32768 if variant.endswith("large") else 1)).decode()
        content = [
            ImageContent(type="image", mime_type="image/png", data=data),
            content[0],
            AudioContent(type="audio", mime_type="audio/wav", data=data),
            ResourceLink(type="resource_link", uri="file:///synthetic/fixture", name="fixture"),
            EmbeddedResource(
                type="resource",
                resource=TextResourceContents(uri="file:///synthetic/text", text="local é🙂"),
            ),
            EmbeddedResource(
                type="resource",
                resource=BlobResourceContents(uri="file:///synthetic/blob", blob=data),
            ),
        ]
        # Top and nested metadata stay distinct; a non-text extra named text
        # does not create an SDK text block.
        content[0] = ImageContent.model_validate(
            {
                **content[0].model_dump(by_alias=True),
                "text": "not a text block",
                "_meta": {"local": 1},
            }
        )
        return CallToolResult(content=content, structured_content=payload, _meta={"fixture": 1})
    if variant == "many-blocks":
        content = [TextContent(type="text", text="") for _ in range(129)]
    if variant == "absent":
        return CallToolResult(content=content)
    if variant == "null":
        return CallToolResult(content=content, structured_content=None)
    if variant == "scalar":
        return CallToolResult(content=content, structured_content=0)
    if variant == "empty-object":
        return CallToolResult(content=content, structured_content={})
    if variant == "meta-null":
        return CallToolResult(content=content, structured_content=payload, _meta=None)
    if variant == "meta" or marker:
        return CallToolResult(
            content=content,
            structured_content=payload,
            _meta={"fixture": marker or "local metadata"},
        )
    return CallToolResult(content=content, structured_content=payload)


def numeric_metric(text: str) -> dict[str, int]:
    return {
        "utf8_bytes": len(text.encode("utf-8")),
        "o200k_base": len(tiktoken.get_encoding("o200k_base").encode_ordinary(text)),
        "cl100k_base": len(tiktoken.get_encoding("cl100k_base").encode_ordinary(text)),
    }


def oracle(result: CallToolResult) -> dict[str, Any]:
    """Independently count SDK-visible serialization; only numbers leave this function."""

    raw = result.model_dump(mode="json", by_alias=True, exclude_unset=True)
    filtered = {key: value for key, value in raw.items() if key != "_meta"}
    blocks = [(i, b.text) for i, b in enumerate(result.content, 1) if b.type == "text"]
    return {
        "raw": numeric_metric(compact(raw)),
        "response": numeric_metric(compact(filtered)),
        "top_meta": "_meta" in raw,
        "content_present": "content" in raw,
        "content_count": len(result.content),
        "structured_state": (
            "value"
            if result.structured_content is not None
            else "null"
            if "structuredContent" in raw
            else "absent"
        ),
        "structured": numeric_metric(compact(result.structured_content))
        if result.structured_content is not None
        else None,
        "text_blocks": [{"index": i, "metric": numeric_metric(t)} for i, t in blocks],
        "text_joined": numeric_metric("\n".join(t for _, t in blocks)) if blocks else None,
    }


def main(runner: asyncio.Runner) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--variant", required=True)
    parser.add_argument("--journal", type=Path, required=True)
    parser.add_argument("--pages", type=int, required=True)
    parser.add_argument("--oracle", action="store_true")
    parser.add_argument("--vocab-cache", default="")
    parser.add_argument("--raw-legacy", action="store_true")
    parser.add_argument("--pid-file", type=Path)
    parser.add_argument("--marker", default="")
    parser.add_argument("--padding", default="")
    args = parser.parse_args()
    if args.vocab_cache:
        os.environ["TIKTOKEN_CACHE_DIR"] = args.vocab_cache

    # The fixture has no external network dependency. Prefetch both vocabularies.
    def deny_network(event: str, _values: tuple[Any, ...]) -> None:
        if event in ("socket.connect", "socket.getaddrinfo"):
            raise RuntimeError("Fixture networking is disabled.")

    sys.addaudithook(deny_network)
    counts: dict[tuple[int, int, int], int] = {}
    seen_args: dict[tuple[int, int], dict[int, dict[str, Any]]] = {}

    def record(event: dict[str, Any]) -> None:
        with args.journal.open("a", encoding="utf-8") as stream:
            stream.write(compact(event) + "\n")

    record({"event": "start"})
    if args.pid_file is not None:
        args.pid_file.write_text(str(os.getpid()), encoding="ascii")
    if args.marker:
        print(args.marker, file=sys.stderr, flush=True)

    tool = Tool(
        name="list_items" + args.marker,
        description="Synthetic local " + args.marker,
        input_schema={
            "type": "object",
            "properties": {
                "limit": {"type": "integer"},
                "page": {"type": "integer"},
                "scenario": {"type": "integer"},
                "label": {"type": "string"},
            },
            "required": ["limit", "page", "scenario", "label"],
        },
    )

    def catalog_oracle(wire: dict[str, Any]) -> None:
        view = ListToolsResult.model_validate(wire, by_name=False)
        definitions = [
            t.model_dump(by_alias=True, mode="json", exclude_unset=True)
            for t in sorted(view.tools, key=lambda tool: tool.name)
        ]
        record({"event": "catalog_oracle", "measurement": numeric_metric(compact(definitions))})

    async def list_tools(ctx: Any, _params: PaginatedRequestParams | None) -> ListToolsResult:
        record({"event": "list"})
        result = ListToolsResult(tools=[tool])
        if args.oracle:
            catalog_oracle(
                serialize_server_result(
                    "tools/list",
                    ctx.protocol_version,
                    result.model_dump(by_alias=True, mode="json", exclude_none=True),
                )
            )
        return result

    def make_call(values: dict[str, Any]) -> CallToolResult:
        size, page, scenario = int(values["limit"]), int(values["page"]), int(values["scenario"])
        key = (scenario, size, page)
        attempt = counts.get(key, 0) + 1
        counts[key] = attempt
        if args.oracle and attempt == 1:
            collected = seen_args.setdefault((scenario, size), {})
            collected[page] = dict(values)
            if len(collected) == args.pages:
                order = [collected[p] for p in range(1, args.pages + 1)]
                record(
                    {
                        "event": "arguments_oracle",
                        "scenario": scenario,
                        "size": size,
                        "measurement": numeric_metric(
                            compact(order[0] if args.pages == 1 else order)
                        ),
                    }
                )
        record(
            {"event": "call", "scenario": scenario, "size": size, "page": page, "attempt": attempt}
        )
        return response(args.variant, size, page, args.pages, attempt, args.marker, args.padding)

    async def call_tool(ctx: Any, params: CallToolRequestParams) -> CallToolResult:
        result = make_call(dict(params.arguments or {}))
        if args.oracle and not result.is_error and result.result_type == "complete":
            # Official server protocol surface + 2026 serverInfo stamp are
            # independent of MCPBudget. Count what the client SDK is sent,
            # rather than ignoring defaults or claiming wire-preserved nulls.
            wire = serialize_server_result(
                "tools/call",
                ctx.protocol_version,
                result.model_dump(by_alias=True, mode="json", exclude_none=True),
            )
            if ctx.protocol_version in MODERN_PROTOCOL_VERSIONS:
                meta = wire.get("_meta") or {}
                wire["_meta"] = {**meta, SERVER_INFO_META_KEY: server.server_info_stamp}
            client_view = CallToolResult.model_validate(wire, by_name=False)
            record({"event": "oracle", "measurement": oracle(client_view)})
        return result

    # A separate raw synthetic legacy peer exercises literal field presence
    # (including explicit null and no top _meta) that the official server's
    # surface serializer normalizes. The measured client is still the actual
    # official SDK over stdio; no alternate tokenizer or product path.
    if args.raw_legacy:
        for line in sys.stdin.buffer:
            message = json.loads(line.decode("utf-8"))
            method = message.get("method")
            if "id" not in message:
                continue
            reply: dict[str, Any] = {"jsonrpc": "2.0", "id": message["id"]}
            if method == "server/discover":
                reply["error"] = {"code": -32601, "message": "legacy method"}
            elif method == "initialize":
                reply["result"] = {
                    "protocolVersion": "2025-11-25",
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "explain-fixture", "version": "1"},
                }
            elif method == "tools/list":
                record({"event": "list"})
                reply["result"] = {
                    "tools": [tool.model_dump(by_alias=True, mode="json", exclude_none=True)]
                }
                if args.oracle:
                    catalog_oracle(reply["result"])
            elif method == "tools/call":
                result = make_call(message["params"]["arguments"])
                wire = result.model_dump(by_alias=True, mode="json", exclude_unset=True)
                if args.oracle and not result.is_error and result.result_type == "complete":
                    record(
                        {
                            "event": "oracle",
                            "measurement": oracle(
                                CallToolResult.model_validate(wire, by_name=False)
                            ),
                        }
                    )
                reply["result"] = wire
            else:
                reply["error"] = {"code": -32601, "message": "unsupported fixture method"}
            sys.stdout.buffer.write(compact(reply).encode("utf-8") + b"\n")
            sys.stdout.buffer.flush()
        return

    server = Server[None](
        "explain-fixture", version="1", on_list_tools=list_tools, on_call_tool=call_tool
    )

    async def run() -> None:
        async with stdio_server() as (incoming, outgoing):
            await server.run(incoming, outgoing, server.create_initialization_options())

    runner.run(run())


if __name__ == "__main__":
    # Windows creates its local wakeup socket pair while initializing the loop.
    # Install the network guard in main before processing any fixture requests.
    with asyncio.Runner() as runner:
        main(runner)
