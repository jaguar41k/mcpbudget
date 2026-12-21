"""Positive and negative regression tests for the client-aware pre-API capture prototype."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest
from agents.mcp import MCPServerStdioParams

from examples.client_aware_demo.capture import (
    BILLING_DISCLAIMER,
    ScriptedToolTurn,
    build_capture_report,
    extract_provider_usage,
    run_captured_session,
)

SERVER_SCRIPT = (
    Path(__file__).resolve().parents[2]
    / "examples"
    / "client_aware_demo"
    / "synthetic_dual_server.py"
)


def _server_params(*, env: dict[str, str] | None = None) -> MCPServerStdioParams:
    params: MCPServerStdioParams = {
        "command": sys.executable,
        "args": [str(SERVER_SCRIPT)],
    }
    if env is not None:
        params["env"] = env
    return params


@pytest.mark.asyncio
async def test_positive_default_text_vs_structured_forwarding_captured_distinctly() -> None:
    """Real openai-agents SDK forwards text by default and structuredContent when opted in."""
    turns = [
        ScriptedToolTurn(
            tool_calls=(("call_single", "list_synthetic_filings", {"per_page": 10, "page": 1}),)
        )
    ]

    report_text = await run_captured_session(
        scenario_name="default_text_mode",
        mcp_params=_server_params(),
        scripted_turns=turns,
        use_structured_content=False,
    )
    report_struct = await run_captured_session(
        scenario_name="structured_mode",
        mcp_params=_server_params(),
        scripted_turns=turns,
        use_structured_content=True,
    )

    tc_text = report_text["tool_calls"][0]
    tc_struct = report_struct["tool_calls"][0]

    # MCP wire metrics are identical across both client configurations and strictly distinct.
    assert (
        tc_text["full_serialized_mcp_result_tokens"]
        == tc_struct["full_serialized_mcp_result_tokens"]
    )
    assert tc_text["text_content_tokens"] == tc_struct["text_content_tokens"]
    assert tc_text["structured_content_tokens"] == tc_struct["structured_content_tokens"]
    assert tc_text["full_serialized_mcp_result_tokens"] > tc_text["text_content_tokens"]
    assert tc_text["full_serialized_mcp_result_tokens"] > tc_text["structured_content_tokens"]
    assert tc_text["text_content_tokens"] != tc_text["structured_content_tokens"]

    # Default mode (use_structured_content=False) observed forwarding Markdown text only.
    assert tc_text["forwarded_observed"] is True
    assert tc_text["observed_forwarded_shape"] == "list[input_text]"
    assert tc_text["observed_matches_text_content"] is True
    assert tc_text["observed_matches_structured_content"] is False

    # Structured mode (use_structured_content=True) observed forwarding JSON string only.
    assert tc_struct["forwarded_observed"] is True
    assert tc_struct["observed_forwarded_shape"] == "string"
    assert tc_struct["observed_matches_structured_content"] is True
    assert tc_struct["observed_matches_text_content"] is False
    assert (
        tc_text["actual_forwarded_tool_output_tokens"]
        != tc_struct["actual_forwarded_tool_output_tokens"]
    )

    # Provider usage is strictly null when unmeasured (no live provider billing).
    assert report_text["conversation_summary"]["provider_usage"] is None
    assert report_struct["conversation_summary"]["provider_usage"] is None
    assert report_text["billing_disclaimer"] == BILLING_DISCLAIMER


@pytest.mark.asyncio
async def test_positive_repeated_conversation_history_transmission_paginated_vs_single() -> None:
    """Multi-turn pagination retransmits earlier tool outputs across subsequent model API calls."""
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
        )
    ]

    pag = await run_captured_session(
        scenario_name="paginated_3x10",
        mcp_params=_server_params(),
        scripted_turns=paginated_turns,
        use_structured_content=False,
    )
    single = await run_captured_session(
        scenario_name="single_30",
        mcp_params=_server_params(),
        scripted_turns=single_turns,
        use_structured_content=False,
    )

    pag_sum = pag["conversation_summary"]
    single_sum = single["conversation_summary"]

    # 3 sequential tool calls produce 4 model requests:
    # req 1: user prompt only (0 tool outputs)
    # req 2: call_p1 (new)
    # req 3: call_p1 (retransmitted) + call_p2 (new)
    # req 4: call_p1 (retransmitted) + call_p2 (retransmitted) + call_p3 (new)
    assert pag_sum["mcp_tool_call_count"] == 3
    assert pag_sum["model_request_count"] == 4
    assert pag_sum["per_call_transmission_counts"] == {
        "call_p1": 3,
        "call_p2": 2,
        "call_p3": 1,
    }
    t1 = pag["tool_calls"][0]["actual_forwarded_tool_output_tokens"]
    t2 = pag["tool_calls"][1]["actual_forwarded_tool_output_tokens"]
    t3 = pag["tool_calls"][2]["actual_forwarded_tool_output_tokens"]
    assert pag_sum["unique_forwarded_tool_output_tokens"] == t1 + t2 + t3
    assert pag_sum["cumulative_forwarded_tool_output_tokens"] == (3 * t1) + (2 * t2) + t3
    assert pag_sum["retransmitted_tool_output_tokens"] == (2 * t1) + t2
    assert pag_sum["history_amplification_ratio"] > 1.9

    # Single-call retrieves all 30 records in 1 tool call -> 2 model requests, 0 retransmission.
    assert single_sum["mcp_tool_call_count"] == 1
    assert single_sum["model_request_count"] == 2
    assert single_sum["per_call_transmission_counts"] == {"call_all": 1}
    assert single_sum["retransmitted_tool_output_tokens"] == 0
    assert single_sum["history_amplification_ratio"] == 1.0
    assert (
        pag_sum["cumulative_forwarded_tool_output_tokens"]
        > single_sum["cumulative_forwarded_tool_output_tokens"]
    )
    # Peak single-call forwarded payload is larger for single-call than for one 10-row page.
    assert single["tool_calls"][0]["actual_forwarded_tool_output_tokens"] > max(t1, t2, t3)


@pytest.mark.asyncio
async def test_positive_text_only_tool_reports_null_structured_content() -> None:
    """Absent structuredContent must be reported as null rather than fabricated 0."""
    report = await run_captured_session(
        scenario_name="text_only",
        mcp_params=_server_params(),
        scripted_turns=[ScriptedToolTurn(tool_calls=(("call_txt", "get_text_only_summary", {}),))],
        use_structured_content=True,
    )
    tc = report["tool_calls"][0]
    assert tc["structured_content_tokens"] is None
    assert tc["structured_content_bytes"] is None
    assert tc["text_content_tokens"] is not None and tc["text_content_tokens"] > 0
    assert tc["forwarded_observed"] is True
    assert tc["observed_matches_text_content"] is True
    assert tc["observed_matches_structured_content"] is None
    assert report["conversation_summary"]["total_structured_content_tokens"] is None


@pytest.mark.asyncio
async def test_positive_provider_usage_kept_distinct_when_supplied_in_fixture() -> None:
    """When response carries usage, record it separately without overwriting local estimates."""
    turns = [
        ScriptedToolTurn(
            tool_calls=(("call_u1", "get_text_only_summary", {}),),
            synthetic_usage={
                "input_tokens": 120,
                "output_tokens": 18,
                "total_tokens": 138,
                "input_tokens_details": {"cached_tokens": 0},
            },
        )
    ]
    report = await run_captured_session(
        scenario_name="synthetic_usage_schema_check",
        mcp_params=_server_params(),
        scripted_turns=turns,
        final_synthetic_usage={
            "input_tokens": 210,
            "output_tokens": 25,
            "total_tokens": 235,
            "input_tokens_details": {"cached_tokens": 64},
        },
        usage_source="synthetic_test_fixture_not_real_billing",
    )
    usage = report["conversation_summary"]["provider_usage"]
    assert usage == {
        "sources": ["synthetic_test_fixture_not_real_billing"],
        "input_tokens": 330,
        "output_tokens": 43,
        "total_tokens": 373,
        "cached_input_tokens": 64,
    }
    # Local estimate remains independent of provider usage.
    assert (
        report["conversation_summary"]["unique_forwarded_tool_output_tokens"]
        != usage["input_tokens"]
    )


def test_negative_unobserved_forwarding_reports_null_never_fabricates_channel() -> None:
    """If no pre-API HTTP request carried the tool output, forwarded metrics MUST be null."""
    mcp_calls: list[dict[str, Any]] = [
        {
            "mcp_call_index": 1,
            "tool_name": "list_synthetic_filings",
            "arguments_sha256": "a" * 64,
            "is_error": False,
            "full_serialized_mcp_result_tokens": 500,
            "full_serialized_mcp_result_bytes": 2000,
            "full_serialized_mcp_result_sha256": "b" * 64,
            "text_content_tokens": 240,
            "text_content_bytes": 960,
            "text_content_sha256": "c" * 64,
            "structured_content_tokens": 250,
            "structured_content_bytes": 1000,
            "structured_content_sha256": "d" * 64,
        }
    ]
    # Simulate an aborted run where req 1 ran, MCP tool executed, and req 2 never occurred.
    captured_requests: list[dict[str, Any]] = [
        {
            "request_index": 1,
            "url_path": "/v1/responses",
            "full_request_body_tokens_estimate": 50,
            "full_request_body_bytes": 200,
            "full_request_body_sha256": "e" * 64,
            "input_array_tokens_estimate": 20,
            "input_item_count": 1,
            "tool_outputs_in_request": [],
            "provider_usage": None,
        }
    ]
    report = build_capture_report(
        scenario_name="unobserved_negative_control",
        use_structured_content=False,
        tokenizer_encoding="o200k_base",
        mcp_calls=mcp_calls,
        captured_requests=captured_requests,
        call_id_order=["call_missing"],
    )
    tc = report["tool_calls"][0]
    assert tc["forwarded_observed"] is False
    assert tc["actual_forwarded_tool_output_tokens"] is None
    assert tc["actual_forwarded_tool_output_bytes"] is None
    assert tc["observed_forwarded_shape"] is None
    assert tc["observed_matches_text_content"] is None
    assert tc["observed_matches_structured_content"] is None
    assert tc["transmitted_in_model_requests_count"] == 0
    summary = report["conversation_summary"]
    assert summary["unique_forwarded_tool_output_tokens"] is None
    assert summary["cumulative_forwarded_tool_output_tokens"] is None
    assert summary["retransmitted_tool_output_tokens"] is None
    assert summary["history_amplification_ratio"] is None
    assert summary["provider_usage"] is None


@pytest.mark.asyncio
async def test_negative_sensitive_canary_never_persisted_in_default_report() -> None:
    """Default capture report must never store sensitive prompt text or tool output payloads."""
    prompt_canary = "CANARY_SENSITIVE_PROMPT_SECRET_987654321"
    tool_canary = "CANARY_SENSITIVE_TOOL_OUTPUT_123456789"
    report = await run_captured_session(
        scenario_name="privacy_canary_negative_control",
        mcp_params=_server_params(env={"MCPBUDGET_DEMO_CANARY": tool_canary}),
        scripted_turns=[
            ScriptedToolTurn(
                tool_calls=(("call_priv", "list_synthetic_filings", {"per_page": 2, "page": 1}),)
            )
        ],
        user_prompt=f"Analyze synthetic input containing {prompt_canary}",
        use_structured_content=False,
    )
    serialized = json.dumps(report)
    assert prompt_canary not in serialized
    assert tool_canary not in serialized
    assert report["client_config"]["store_raw_payloads"] is False
    assert report["tool_calls"][0]["forwarded_observed"] is True


@pytest.mark.asyncio
async def test_negative_is_error_overrides_use_structured_content_assumption() -> None:
    """Even with use_structured_content=True, isError=True causes SDK to forward error text.

    Demonstrates why hypothetical channel selection fails compared to observed pre-API capture.
    """
    report = await run_captured_session(
        scenario_name="is_error_channel_override",
        mcp_params=_server_params(),
        scripted_turns=[ScriptedToolTurn(tool_calls=(("call_err", "get_error_dual_result", {}),))],
        use_structured_content=True,
    )
    tc = report["tool_calls"][0]
    assert tc["is_error"] is True
    assert tc["structured_content_tokens"] is not None
    assert tc["text_content_tokens"] is not None
    assert tc["structured_content_tokens"] > tc["text_content_tokens"]
    assert tc["forwarded_observed"] is True
    # Observed reality: SDK forwarded the error text block, NOT the larger structuredContent!
    assert tc["observed_matches_text_content"] is True
    assert tc["observed_matches_structured_content"] is False
    assert tc["actual_forwarded_tool_output_tokens"] < tc["structured_content_tokens"]


def test_negative_malformed_or_boolean_provider_usage_rejected_to_null() -> None:
    """Boolean or negative usage values must not be treated as valid integer token counts."""
    assert extract_provider_usage(None, source=None) is None
    assert extract_provider_usage({"id": "resp_1"}, source=None) is None
    parsed = extract_provider_usage(
        {
            "usage": {
                "input_tokens": True,
                "output_tokens": -5,
                "total_tokens": "999",
                "input_tokens_details": {"cached_tokens": False},
            }
        },
        source="synthetic_test_fixture_not_real_billing",
    )
    assert parsed == {
        "source": "synthetic_test_fixture_not_real_billing",
        "input_tokens": None,
        "output_tokens": None,
        "total_tokens": None,
        "cached_input_tokens": None,
    }


def test_socks_proxy_initialization_in_clean_process(monkeypatch: pytest.MonkeyPatch) -> None:
    """The Agents SDK creates its exporter client even when disabling tracing."""
    import subprocess

    monkeypatch.setenv("ALL_PROXY", "socks5://127.0.0.1:9")
    monkeypatch.delenv("all_proxy", raising=False)
    monkeypatch.delenv("NO_PROXY", raising=False)
    monkeypatch.delenv("no_proxy", raising=False)
    subprocess.run(
        [
            sys.executable,
            "-I",
            "-c",
            "from agents import set_tracing_disabled; set_tracing_disabled(True)",
        ],
        timeout=30,
        check=True,
    )
