"""Fixed local search fixture. Every revision exposes the same MCP definition."""

import argparse
from typing import Annotated

from mcp.server import MCPServer
from pydantic import Field

REVISIONS = ("baseline", "inflated", "missing")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("revision", choices=REVISIONS)
    revision = parser.parse_args().revision
    server = MCPServer[None]("synthetic-search", version=revision)

    @server.tool()
    def search(
        query: str, limit: Annotated[int, Field(ge=1, le=100)]
    ) -> dict[str, list[dict[str, str]]]:
        """Find matching synthetic records in ascending identifier order."""
        records = []
        for number in range(1, 101):
            title = f"Record {number}"
            if query.casefold() in title.casefold():
                record = {"id": f"doc-{number:03d}", "title": title}
                if revision == "inflated":
                    record["excerpt"] = "Synthetic excerpt with redundant search context. " * 4
                records.append(record)
        page = records[:limit]
        return {"results": page[:-1] if revision == "missing" else page}

    server.run(transport="stdio")


if __name__ == "__main__":
    main()
