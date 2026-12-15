"""Runnable CLI demonstration for Task 3: client-aware pre-API capture prototype.

Runs four observed scenarios using the real OpenAI Agents SDK (openai-agents)
against the local synthetic dual-channel MCP server with zero network calls:
  1. paginated_3x10_default_text       (use_structured_content=False, 3 sequential turns)
  2. paginated_3x10_structured         (use_structured_content=True,  3 sequential turns)
  3. single_call_30_default_text       (use_structured_content=False, 1 tool call)
  4. single_call_30_structured         (use_structured_content=True,  1 tool call)
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from typing import Any

from agents.mcp import MCPServerStdioParams

from examples.client_aware_demo.capture import ScriptedToolTurn, run_captured_session

SERVER_SCRIPT = Path(__file__).resolve().parent / "synthetic_dual_server.py"


async def run_all_demo_scenarios() -> dict[str, Any]:
    mcp_params: MCPServerStdioParams = {
        "command": sys.executable,
        "args": [str(SERVER_SCRIPT)],
    }
    paginated_turns = [
        ScriptedToolTurn(
            tool_calls=(("call_p1", "list_synthetic_filings", {"per_page": 10, "page": 1}),)
        ),
        ScriptedToolTurn(
            tool_calls=(("call_p2", "list_synthetic_filings", {"per_page": 10, "page": 2}),)
        ),
        ScriptedToolTurn(
            tool_calls=(("call_p3", "list_synthetic_filings", {"per_page": 10, "page": 3}),)
        ),
    ]
    single_turns = [
        ScriptedToolTurn(
            tool_calls=(("call_all", "list_synthetic_filings", {"per_page": 30, "page": 1}),)
        ),
    ]

    scenarios = [
        await run_captured_session(
            scenario_name="paginated_3x10_default_text",
            mcp_params=mcp_params,
            scripted_turns=paginated_turns,
            use_structured_content=False,
        ),
        await run_captured_session(
            scenario_name="paginated_3x10_structured",
            mcp_params=mcp_params,
            scripted_turns=paginated_turns,
            use_structured_content=True,
        ),
        await run_captured_session(
            scenario_name="single_call_30_default_text",
            mcp_params=mcp_params,
            scripted_turns=single_turns,
            use_structured_content=False,
        ),
        await run_captured_session(
            scenario_name="single_call_30_structured",
            mcp_params=mcp_params,
            scripted_turns=single_turns,
            use_structured_content=True,
        ),
    ]
    return {"scenarios": scenarios}


def main() -> None:
    report = asyncio.run(run_all_demo_scenarios())
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
