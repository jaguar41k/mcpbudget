"""Local, deterministic MCP server for inspecting a small in-memory catalog."""

from typing import Annotated

from mcp.server import MCPServer
from pydantic import Field

server = MCPServer[None]("mcpbudget-demo", version="1.0.0")
DOCUMENTS = ("Example guide", "Example reference", "Installation", "Troubleshooting")


@server.tool()
def search(query: str, limit: Annotated[int, Field(ge=1, le=100)] = 10) -> list[str]:
    """Find document titles containing the query, ignoring case."""
    return [title for title in DOCUMENTS if query.casefold() in title.casefold()][:limit]


@server.tool()
def status() -> str:
    """Report the number of indexed documents."""
    return f"{len(DOCUMENTS)} documents indexed"


if __name__ == "__main__":
    server.run(transport="stdio")
