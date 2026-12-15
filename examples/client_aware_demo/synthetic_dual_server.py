"""Deterministic local synthetic MCP server returning dual-channel tool outputs.

Models the dual-representation pattern seen in servers such as
federal-regulations-mcp-server (a formatted Markdown table in content[0].text
plus a JSON object in structuredContent), alongside a text-only tool and an
error-flagged dual-channel tool for negative controls.
"""

from __future__ import annotations

import os
from typing import Annotated, Any

from mcp.server import MCPServer
from mcp.types import CallToolResult, TextContent
from pydantic import Field

TOTAL_RECORDS = 30
AGENCIES: tuple[tuple[str, str], ...] = (
    ("Environmental Protection Agency", "environmental-protection-agency"),
    ("Federal Aviation Administration", "federal-aviation-administration"),
    ("Food and Drug Administration", "food-and-drug-administration"),
)


def _make_record(idx: int) -> dict[str, Any]:
    agency_name, agency_slug = AGENCIES[(idx - 1) % len(AGENCIES)]
    doc_num = f"2026-SYN-{idx:04d}"
    return {
        "documentNumber": doc_num,
        "title": (
            f"Synthetic Regulatory Filing {idx:03d}: "
            f"Compliance Reporting Standard for {agency_name}"
        ),
        "type": "Proposed Rule" if idx % 2 else "Rule",
        "agencies": [{"name": agency_name, "slug": agency_slug}],
        "publicationDate": "2026-12-15",
        "docketNumber": f"SYN-2026-{idx:04d}",
        "numPages": 4 + (idx % 12),
    }


def _format_markdown_table(records: list[dict[str, Any]], *, page: int, total_pages: int) -> str:
    lines = [
        "**Synthetic Federal Register Filings**",
        f"Page {page} of {total_pages} · Total records: {TOTAL_RECORDS}",
        "",
        "| Document | Title | Type | Agency | Published | Docket | Pages |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in records:
        agency = r["agencies"][0]["name"]
        lines.append(
            f"| {r['documentNumber']} | {r['title']} | {r['type']} | "
            f"{agency} | {r['publicationDate']} | {r['docketNumber']} | {r['numPages']} |"
        )
    return "\n".join(lines)


def main() -> None:
    canary = os.environ.get("MCPBUDGET_DEMO_CANARY", "")
    server = MCPServer[None]("synthetic-dual-channel", version="0.1.0")

    @server.tool()
    def list_synthetic_filings(
        per_page: Annotated[int, Field(ge=1, le=100)] = 10,
        page: Annotated[int, Field(ge=1, le=10)] = 1,
    ) -> CallToolResult:
        """Return synthetic filings in BOTH Markdown text and structuredContent."""
        all_rows = [_make_record(i) for i in range(1, TOTAL_RECORDS + 1)]
        total_pages = (TOTAL_RECORDS + per_page - 1) // per_page
        start = (page - 1) * per_page
        chunk = all_rows[start : start + per_page]
        text = _format_markdown_table(chunk, page=page, total_pages=total_pages)
        if canary:
            text = f"{text}\nCanary: {canary}"
        structured: dict[str, Any] = {
            "page": page,
            "perPage": per_page,
            "totalCount": TOTAL_RECORDS,
            "totalPages": total_pages,
            "results": chunk,
        }
        if canary:
            structured["canary"] = canary
        return CallToolResult(
            content=[TextContent(type="text", text=text)],
            structured_content=structured,
            is_error=False,
        )

    @server.tool()
    def get_text_only_summary() -> CallToolResult:
        """Return text-only content with no structuredContent (null structured metric)."""
        body = "Synthetic text-only summary with 30 filings and no structuredContent."
        if canary:
            body = f"{body} {canary}"
        return CallToolResult(
            content=[TextContent(type="text", text=body)],
            structured_content=None,
            is_error=False,
        )

    @server.tool()
    def get_error_dual_result() -> CallToolResult:
        """Return isError=True alongside both text and structuredContent (negative control)."""
        return CallToolResult(
            content=[TextContent(type="text", text="Synthetic error detail in text channel.")],
            structured_content={
                "errorCode": "synthetic_validation_error",
                "details": "Structured payload that SDKs may omit when isError=true.",
                "padding": ["x" * 80 for _ in range(10)],
            },
            is_error=True,
        )

    server.run(transport="stdio")


if __name__ == "__main__":
    main()
