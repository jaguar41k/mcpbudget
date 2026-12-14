"""Fresh, discovery-only MCP sessions. Server data never becomes a command."""

import os
from contextlib import AsyncExitStack
from typing import Any

import httpx2
from anyio import fail_after
from mcp import Client, StdioServerParameters, stdio_client
from mcp.client import Transport
from mcp.client.streamable_http import streamable_http_client

from .config import ServerConfig, StdioServer
from .inspection import canonical_json, check_catalog_size
from .models import Catalog, InspectionError, unwrap_exception


async def _list_tools(client: Client, max_pages: int) -> Catalog:
    if client.server_capabilities.tools is None:
        raise InspectionError("transport", "Server did not advertise the MCP tools capability.")

    tools: list[dict[str, Any]] = []
    size = 2  # Array brackets. Count each comma after the first definition.
    names: set[str] = set()
    cursor: str | None = None
    for _ in range(max_pages):
        page = await client.list_tools(cursor=cursor)
        if page.result_type != "complete":
            raise InspectionError("transport", "Server returned an incomplete tools/list result.")
        for tool in page.tools:
            if tool.name in names:
                raise InspectionError("duplicate_tool", "Server returned a duplicate tool name.")
            names.add(tool.name)
            definition = tool.model_dump(mode="json", by_alias=True, exclude_unset=True)
            size += len(canonical_json(definition).encode("utf-8")) + int(bool(tools))
            check_catalog_size(size)
            tools.append(definition)
        # MCP cursors are opaque. Even an empty string requests another page.
        cursor = page.next_cursor
        if cursor is None:
            info = client.server_info
            return Catalog(
                protocol_version=client.protocol_version,
                tools=tools,
                server_name=info.name if info else None,
                server_version=info.version if info else None,
            )
    raise InspectionError("page_limit", "Tool discovery exceeded max_pages. No partial result.")


async def discover(server: ServerConfig) -> Catalog:
    """Negotiate and list all tools within one deadline. Allow SDK cleanup on cancellation."""
    try:
        with fail_after(server.timeout_seconds):
            async with AsyncExitStack() as stack:
                transport: Transport
                if isinstance(server, StdioServer):
                    params = StdioServerParameters(command=server.command, args=server.args)
                    # The SDK requires a real file descriptor. The null device has no disk I/O.
                    stderr = stack.enter_context(
                        open(os.devnull, "w", encoding="utf-8")  # noqa: ASYNC230
                    )
                    transport = stdio_client(params, errlog=stderr)
                else:
                    http = await stack.enter_async_context(
                        httpx2.AsyncClient(trust_env=False, timeout=None)
                    )
                    # Never send a legacy HTTP DELETE during inspection.
                    transport = streamable_http_client(
                        server.url, http_client=http, terminate_on_close=False
                    )
                async with Client(transport, cache=None) as client:
                    return await _list_tools(client, server.max_pages)
    except Exception as exc:
        # SDK task groups can wrap one or more errors in nested ExceptionGroups.
        exc = unwrap_exception(exc)
        if isinstance(exc, InspectionError):
            raise exc from None
        if isinstance(exc, TimeoutError):
            raise InspectionError("timeout", "MCP discovery exceeded timeout_seconds.") from None
        # Protocol errors can contain arbitrary server content, URLs or command arguments.
        raise InspectionError(
            "transport", "MCP discovery failed. Check the server configuration and protocol."
        ) from None
