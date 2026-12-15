"""Pre-API HTTP capture of MCP tool outputs forwarded by OpenAI Agents SDK.

Captures BOTH boundaries simultaneously without modifying MCPBudget format 2:
1. MCP wire boundary (via ObservedMCPServerStdio): measures canonical full
   serialized CallToolResult, text content, and structuredContent (null when absent).
2. Pre-API HTTP boundary (via PreApiCaptureTransport): intercepts the actual
   outbound HTTP POST /v1/responses JSON request body emitted by openai-agents
   before it reaches the model API, measuring exact forwarded tool-output tokens,
   observed wire shape, repeated conversation-history transmission across turns,
   and provider-reported usage (strictly null when unavailable).

Privacy by default: raw prompts, tool outputs, and HTTP bodies are hashed
(SHA-256) and never stored in reports.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any, Literal

import agents
import httpx2 as httpx
from agents import Agent, OpenAIResponsesModel, RunConfig, Runner, set_tracing_disabled
from agents.mcp import MCPServerStdio, MCPServerStdioParams
from mcp.types import CallToolResult, TextContent
from openai import AsyncOpenAI

from mcpbudget.config import TokenizerConfig
from mcpbudget.tokenizers import Tiktoken, Tokenizer

BILLING_DISCLAIMER = (
    "Local tiktoken estimates of serialized MCP results and captured pre-API "
    "HTTP payloads are NOT provider billing usage and do not guarantee provider "
    "billing cost savings."
)


def _canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _utf8_bytes(text: str) -> int:
    return len(text.encode("utf-8"))


def _measure_mcp_result(result: CallToolResult, tokenizer: Tokenizer) -> dict[str, Any]:
    """Measure MCP wire channels separately, using null for absent channels."""
    dumped = result.model_dump(mode="json", by_alias=True, exclude_none=True)
    dumped.pop("_meta", None)
    full_json = _canonical_json(dumped)

    text_blocks = [item.text for item in result.content if isinstance(item, TextContent)]
    if text_blocks:
        joined_text = "\n".join(text_blocks)
        text_tokens: int | None = tokenizer.count(joined_text)
        text_bytes: int | None = _utf8_bytes(joined_text)
        text_sha256: str | None = _sha256_text(joined_text)
    else:
        text_tokens = None
        text_bytes = None
        text_sha256 = None

    structured = result.structured_content
    if structured is not None:
        structured_json = _canonical_json(structured)
        structured_tokens: int | None = tokenizer.count(structured_json)
        structured_bytes: int | None = _utf8_bytes(structured_json)
        structured_sha256: str | None = _sha256_text(structured_json)
    else:
        structured_tokens = None
        structured_bytes = None
        structured_sha256 = None

    return {
        "is_error": bool(result.is_error),
        "full_serialized_mcp_result_tokens": tokenizer.count(full_json),
        "full_serialized_mcp_result_bytes": _utf8_bytes(full_json),
        "full_serialized_mcp_result_sha256": _sha256_text(full_json),
        "text_content_tokens": text_tokens,
        "text_content_bytes": text_bytes,
        "text_content_sha256": text_sha256,
        "structured_content_tokens": structured_tokens,
        "structured_content_bytes": structured_bytes,
        "structured_content_sha256": structured_sha256,
    }


def _describe_forwarded_output(
    output_value: Any, tokenizer: Tokenizer
) -> tuple[str, int, int, str, str | None, str | None]:
    """Measure the EXACT `output` field of a captured `function_call_output` item.

    Returns (shape, tokens, utf8_bytes, output_sha256, extracted_text_sha256,
    parsed_json_canonical_sha256).
    """
    if isinstance(output_value, str):
        shape = "string"
        tokens = tokenizer.count(output_value)
        nbytes = _utf8_bytes(output_value)
        out_sha = _sha256_text(output_value)
        extracted_text_sha: str | None = out_sha
        parsed_json_sha = _try_canonical_json_sha(output_value)
        return shape, tokens, nbytes, out_sha, extracted_text_sha, parsed_json_sha

    serialized = _canonical_json(output_value)
    tokens = tokenizer.count(serialized)
    nbytes = _utf8_bytes(serialized)
    out_sha = _sha256_text(serialized)

    if isinstance(output_value, list):
        item_types = sorted(
            {str(item.get("type", "unknown")) for item in output_value if isinstance(item, dict)}
        )
        shape = f"list[{','.join(item_types) or 'items'}]"
        text_parts = [
            item["text"]
            for item in output_value
            if isinstance(item, dict)
            and item.get("type") in {"input_text", "text"}
            and isinstance(item.get("text"), str)
        ]
        if text_parts:
            joined = "\n".join(text_parts)
            extracted_text_sha = _sha256_text(joined)
            parsed_json_sha = _try_canonical_json_sha(joined)
        else:
            extracted_text_sha = None
            parsed_json_sha = None
        return shape, tokens, nbytes, out_sha, extracted_text_sha, parsed_json_sha

    return type(output_value).__name__, tokens, nbytes, out_sha, None, None


def _try_canonical_json_sha(raw: str) -> str | None:
    try:
        parsed = json.loads(raw)
    except ValueError:
        return None
    if isinstance(parsed, dict):
        return _sha256_text(_canonical_json(parsed))
    return None


def extract_provider_usage(
    response_body: dict[str, Any] | None,
    *,
    source: Literal["live_provider", "synthetic_test_fixture_not_real_billing"] | None,
) -> dict[str, Any] | None:
    """Extract provider-reported usage strictly when present; otherwise return null."""
    if not isinstance(response_body, dict):
        return None
    raw_usage = response_body.get("usage")
    if not isinstance(raw_usage, dict):
        return None

    def _opt_int(mapping: dict[str, Any], key: str) -> int | None:
        val = mapping.get(key)
        if isinstance(val, int) and not isinstance(val, bool) and val >= 0:
            return val
        return None

    input_details = raw_usage.get("input_tokens_details")
    cached_tokens = (
        _opt_int(input_details, "cached_tokens") if isinstance(input_details, dict) else None
    )
    return {
        "source": source,
        "input_tokens": _opt_int(raw_usage, "input_tokens"),
        "output_tokens": _opt_int(raw_usage, "output_tokens"),
        "total_tokens": _opt_int(raw_usage, "total_tokens"),
        "cached_input_tokens": cached_tokens,
    }


@dataclass(frozen=True)
class ScriptedToolTurn:
    """One deterministic synthetic model turn requesting one or more tool calls."""

    tool_calls: tuple[tuple[str, str, dict[str, Any]], ...]
    # Optional synthetic usage block ONLY for testing usage-parsing schemas;
    # MUST remain None in benchmark/demo measurements (never fabricate billing).
    synthetic_usage: dict[str, Any] | None = None


class ObservedMCPServerStdio(MCPServerStdio):
    """Non-invasive observer on MCPServerStdio recording wire-level CallToolResult metrics."""

    def __init__(
        self,
        *,
        params: MCPServerStdioParams,
        use_structured_content: bool,
        tokenizer: Tokenizer,
        name: str = "observed-mcp-stdio",
    ) -> None:
        super().__init__(
            params=params,
            use_structured_content=use_structured_content,
            name=name,
        )
        self._tokenizer = tokenizer
        self.observed_mcp_calls: list[dict[str, Any]] = []

    async def call_tool(
        self,
        tool_name: str,
        arguments: dict[str, Any] | None,
        meta: dict[str, Any] | None = None,
    ) -> CallToolResult:
        result = await super().call_tool(tool_name, arguments, meta=meta)
        metrics = _measure_mcp_result(result, self._tokenizer)
        self.observed_mcp_calls.append(
            {
                "mcp_call_index": len(self.observed_mcp_calls) + 1,
                "tool_name": tool_name,
                "arguments_sha256": _sha256_text(_canonical_json(arguments or {})),
                **metrics,
            }
        )
        return result


class PreApiCaptureTransport(httpx.AsyncBaseTransport):
    """Captures outbound HTTP POST /v1/responses payloads immediately before API dispatch.

    Delegates to `inner_transport` if provided, or to a local deterministic
    synthetic responder when `scripted_turns` is given (zero network calls).
    """

    def __init__(
        self,
        *,
        tokenizer: Tokenizer,
        scripted_turns: list[ScriptedToolTurn] | None = None,
        final_text: str = "Synthetic completion.",
        final_synthetic_usage: dict[str, Any] | None = None,
        inner_transport: httpx.AsyncBaseTransport | None = None,
        usage_source: Literal["live_provider", "synthetic_test_fixture_not_real_billing"]
        | None = None,
    ) -> None:
        self._tokenizer = tokenizer
        self._scripted_turns = list(scripted_turns or [])
        self._final_text = final_text
        self._final_synthetic_usage = final_synthetic_usage
        self._inner_transport = inner_transport
        self._usage_source = usage_source
        self._turn_index = 0
        self.captured_requests: list[dict[str, Any]] = []

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        raw_body = request.content.decode("utf-8")
        parsed_body = json.loads(raw_body)
        if not isinstance(parsed_body, dict):
            raise ValueError("Expected JSON object in outbound model API request.")

        request_index = len(self.captured_requests) + 1
        input_items = parsed_body.get("input", [])
        tool_outputs_in_request: list[dict[str, Any]] = []
        if isinstance(input_items, list):
            for item in input_items:
                if isinstance(item, dict) and item.get("type") == "function_call_output":
                    call_id = str(item.get("call_id", ""))
                    shape, tokens, nbytes, out_sha, text_sha, json_sha = _describe_forwarded_output(
                        item.get("output"), self._tokenizer
                    )
                    tool_outputs_in_request.append(
                        {
                            "call_id": call_id,
                            "observed_forwarded_shape": shape,
                            "actual_forwarded_tool_output_tokens": tokens,
                            "actual_forwarded_tool_output_bytes": nbytes,
                            "forwarded_output_sha256": out_sha,
                            "forwarded_extracted_text_sha256": text_sha,
                            "forwarded_parsed_json_sha256": json_sha,
                        }
                    )

        if self._inner_transport is not None:
            response = await self._inner_transport.handle_async_request(request)
            resp_json = response.json() if response.status_code == 200 else None
        else:
            resp_json = self._build_synthetic_response()
            response = httpx.Response(200, json=resp_json)

        usage = extract_provider_usage(resp_json, source=self._usage_source)
        input_serialized = _canonical_json(input_items)
        self.captured_requests.append(
            {
                "request_index": request_index,
                "url_path": request.url.path,
                "full_request_body_tokens_estimate": self._tokenizer.count(raw_body),
                "full_request_body_bytes": _utf8_bytes(raw_body),
                "full_request_body_sha256": _sha256_text(raw_body),
                "input_array_tokens_estimate": self._tokenizer.count(input_serialized),
                "input_item_count": len(input_items) if isinstance(input_items, list) else 0,
                "tool_outputs_in_request": tool_outputs_in_request,
                "provider_usage": usage,
            }
        )
        return response

    def _build_synthetic_response(self) -> dict[str, Any]:
        idx = self._turn_index
        self._turn_index += 1
        if idx < len(self._scripted_turns):
            turn = self._scripted_turns[idx]
            payload: dict[str, Any] = {
                "id": f"resp_syn_{idx + 1}",
                "object": "response",
                "created_at": 1700000000 + idx,
                "status": "completed",
                "model": "synthetic-local-model",
                "output": [
                    {
                        "id": f"fc_syn_{idx + 1}_{j + 1}",
                        "type": "function_call",
                        "call_id": call_id,
                        "name": tool_name,
                        "arguments": _canonical_json(tool_args),
                        "status": "completed",
                    }
                    for j, (call_id, tool_name, tool_args) in enumerate(turn.tool_calls)
                ],
            }
            if turn.synthetic_usage is not None:
                payload["usage"] = turn.synthetic_usage
            return payload

        final_payload: dict[str, Any] = {
            "id": f"resp_syn_{idx + 1}",
            "object": "response",
            "created_at": 1700000000 + idx,
            "status": "completed",
            "model": "synthetic-local-model",
            "output": [
                {
                    "id": f"msg_syn_{idx + 1}",
                    "type": "message",
                    "role": "assistant",
                    "status": "completed",
                    "content": [
                        {
                            "type": "output_text",
                            "text": self._final_text,
                            "annotations": [],
                        }
                    ],
                }
            ],
        }
        if self._final_synthetic_usage is not None:
            final_payload["usage"] = self._final_synthetic_usage
        return final_payload


def build_capture_report(
    *,
    scenario_name: str,
    use_structured_content: bool,
    tokenizer_encoding: str,
    mcp_calls: list[dict[str, Any]],
    captured_requests: list[dict[str, Any]],
    call_id_order: list[str] | None = None,
) -> dict[str, Any]:
    """Assemble a privacy-safe report separating MCP wire, pre-API forwarded, and usage metrics.

    Never fabricates actual_forwarded_tool_output_tokens when a tool call was
    not observed in an outbound pre-API HTTP request (reports null instead).
    """
    seen_call_ids: set[str] = set()
    first_seen_by_call_id: dict[str, dict[str, Any]] = {}
    transmission_counts: dict[str, int] = {}

    model_requests_summary: list[dict[str, Any]] = []
    unique_forwarded_tokens = 0
    cumulative_forwarded_tokens = 0
    retransmitted_tokens_total = 0
    unique_forwarded_bytes = 0
    cumulative_forwarded_bytes = 0

    all_usages: list[dict[str, Any] | None] = []

    for req in captured_requests:
        new_ids: list[str] = []
        retrans_ids: list[str] = []
        req_new_tokens = 0
        req_retrans_tokens = 0
        req_total_tokens = 0
        req_total_bytes = 0

        for item in req["tool_outputs_in_request"]:
            cid = item["call_id"]
            tok = item["actual_forwarded_tool_output_tokens"]
            nbytes = item["actual_forwarded_tool_output_bytes"]
            req_total_tokens += tok
            req_total_bytes += nbytes
            cumulative_forwarded_tokens += tok
            cumulative_forwarded_bytes += nbytes
            transmission_counts[cid] = transmission_counts.get(cid, 0) + 1
            if cid not in seen_call_ids:
                seen_call_ids.add(cid)
                first_seen_by_call_id[cid] = item
                new_ids.append(cid)
                req_new_tokens += tok
                unique_forwarded_tokens += tok
                unique_forwarded_bytes += nbytes
            else:
                retrans_ids.append(cid)
                req_retrans_tokens += tok
                retransmitted_tokens_total += tok

        all_usages.append(req["provider_usage"])
        model_requests_summary.append(
            {
                "request_index": req["request_index"],
                "url_path": req["url_path"],
                "input_item_count": req["input_item_count"],
                "full_request_body_tokens_estimate": req["full_request_body_tokens_estimate"],
                "full_request_body_bytes": req["full_request_body_bytes"],
                "full_request_body_sha256": req["full_request_body_sha256"],
                "input_array_tokens_estimate": req["input_array_tokens_estimate"],
                "new_tool_output_call_ids": new_ids,
                "retransmitted_tool_output_call_ids": retrans_ids,
                "new_forwarded_tool_output_tokens": req_new_tokens,
                "retransmitted_forwarded_tool_output_tokens": req_retrans_tokens,
                "total_forwarded_tool_output_tokens_in_request": req_total_tokens,
                "total_forwarded_tool_output_bytes_in_request": req_total_bytes,
                "provider_usage": req["provider_usage"],
            }
        )

    observed_order = call_id_order or list(first_seen_by_call_id.keys())
    tool_call_records: list[dict[str, Any]] = []
    for idx, mcp_call in enumerate(mcp_calls):
        cid = observed_order[idx] if idx < len(observed_order) else None
        forwarded = first_seen_by_call_id.get(cid) if cid is not None else None

        if forwarded is not None:
            forwarded_observed = True
            actual_tokens: int | None = forwarded["actual_forwarded_tool_output_tokens"]
            actual_bytes: int | None = forwarded["actual_forwarded_tool_output_bytes"]
            observed_shape: str | None = forwarded["observed_forwarded_shape"]
            fwd_sha: str | None = forwarded["forwarded_output_sha256"]
            matches_text: bool | None = (
                None
                if mcp_call["text_content_sha256"] is None
                else forwarded["forwarded_extracted_text_sha256"] == mcp_call["text_content_sha256"]
            )
            matches_structured: bool | None = (
                None
                if mcp_call["structured_content_sha256"] is None
                else (
                    forwarded["forwarded_parsed_json_sha256"]
                    == mcp_call["structured_content_sha256"]
                )
            )
            tx_count: int | None = transmission_counts.get(cid or "", 0)
        else:
            # Never guess or fall back to MCP wire channels when forwarding was not observed.
            forwarded_observed = False
            actual_tokens = None
            actual_bytes = None
            observed_shape = None
            fwd_sha = None
            matches_text = None
            matches_structured = None
            tx_count = 0

        tool_call_records.append(
            {
                "mcp_call_index": mcp_call["mcp_call_index"],
                "call_id": cid,
                "tool_name": mcp_call["tool_name"],
                "is_error": mcp_call["is_error"],
                "arguments_sha256": mcp_call["arguments_sha256"],
                # Distinct MCP wire metrics:
                "full_serialized_mcp_result_tokens": mcp_call["full_serialized_mcp_result_tokens"],
                "full_serialized_mcp_result_bytes": mcp_call["full_serialized_mcp_result_bytes"],
                "text_content_tokens": mcp_call["text_content_tokens"],
                "text_content_bytes": mcp_call["text_content_bytes"],
                "structured_content_tokens": mcp_call["structured_content_tokens"],
                "structured_content_bytes": mcp_call["structured_content_bytes"],
                # Distinct observed pre-API forwarded metrics (null if unobserved):
                "forwarded_observed": forwarded_observed,
                "observed_forwarded_shape": observed_shape,
                "actual_forwarded_tool_output_tokens": actual_tokens,
                "actual_forwarded_tool_output_bytes": actual_bytes,
                "forwarded_output_sha256": fwd_sha,
                "observed_matches_text_content": matches_text,
                "observed_matches_structured_content": matches_structured,
                "transmitted_in_model_requests_count": tx_count,
            }
        )

    observed_any_forwarded = any(r["forwarded_observed"] for r in tool_call_records)
    full_mcp_sum = sum(r["full_serialized_mcp_result_tokens"] for r in tool_call_records)
    text_values = [
        r["text_content_tokens"] for r in tool_call_records if r["text_content_tokens"] is not None
    ]
    struct_values = [
        r["structured_content_tokens"]
        for r in tool_call_records
        if r["structured_content_tokens"] is not None
    ]

    if all_usages and all(u is not None for u in all_usages):
        present = [u for u in all_usages if u is not None]
        sources = sorted({str(u["source"]) for u in present})
        provider_usage_totals: dict[str, Any] | None = {
            "sources": sources,
            "input_tokens": (
                sum(u["input_tokens"] for u in present)
                if all(u["input_tokens"] is not None for u in present)
                else None
            ),
            "output_tokens": (
                sum(u["output_tokens"] for u in present)
                if all(u["output_tokens"] is not None for u in present)
                else None
            ),
            "total_tokens": (
                sum(u["total_tokens"] for u in present)
                if all(u["total_tokens"] is not None for u in present)
                else None
            ),
            "cached_input_tokens": (
                sum(u["cached_input_tokens"] for u in present)
                if all(u["cached_input_tokens"] is not None for u in present)
                else None
            ),
        }
    else:
        provider_usage_totals = None

    return {
        "schema_version": "client-capture-prototype-v1",
        "experimental": True,
        "scenario": scenario_name,
        "observation_method": "pre_api_http_request_capture",
        "client_sdk": "openai-agents",
        "client_sdk_version": str(getattr(agents, "__version__", "unknown")),
        "api_surface": "openai_responses_v1",
        "client_config": {
            "use_structured_content": use_structured_content,
            "store_raw_payloads": False,
        },
        "tokenizer_encoding": tokenizer_encoding,
        "billing_disclaimer": BILLING_DISCLAIMER,
        "tool_calls": tool_call_records,
        "model_requests": model_requests_summary,
        "conversation_summary": {
            "mcp_tool_call_count": len(tool_call_records),
            "model_request_count": len(model_requests_summary),
            "total_full_serialized_mcp_result_tokens": full_mcp_sum,
            "total_text_content_tokens": sum(text_values) if text_values else None,
            "total_structured_content_tokens": sum(struct_values) if struct_values else None,
            "unique_forwarded_tool_output_tokens": (
                unique_forwarded_tokens if observed_any_forwarded else None
            ),
            "cumulative_forwarded_tool_output_tokens": (
                cumulative_forwarded_tokens if observed_any_forwarded else None
            ),
            "retransmitted_tool_output_tokens": (
                retransmitted_tokens_total if observed_any_forwarded else None
            ),
            "unique_forwarded_tool_output_bytes": (
                unique_forwarded_bytes if observed_any_forwarded else None
            ),
            "cumulative_forwarded_tool_output_bytes": (
                cumulative_forwarded_bytes if observed_any_forwarded else None
            ),
            "history_amplification_ratio": (
                round(cumulative_forwarded_tokens / unique_forwarded_tokens, 4)
                if observed_any_forwarded and unique_forwarded_tokens > 0
                else None
            ),
            "per_call_transmission_counts": transmission_counts,
            "provider_usage": provider_usage_totals,
        },
    }


async def run_captured_session(
    *,
    scenario_name: str,
    mcp_params: MCPServerStdioParams,
    scripted_turns: list[ScriptedToolTurn],
    user_prompt: str = "Fetch synthetic filings and summarize.",
    use_structured_content: bool = False,
    tokenizer_encoding: Literal["o200k_base", "cl100k_base"] = "o200k_base",
    final_synthetic_usage: dict[str, Any] | None = None,
    usage_source: Literal["live_provider", "synthetic_test_fixture_not_real_billing"] | None = None,
) -> dict[str, Any]:
    """Run an actual openai-agents Agent against a real local stdio MCP server and capture."""
    set_tracing_disabled(True)
    tokenizer: Tokenizer = Tiktoken(TokenizerConfig(encoding=tokenizer_encoding))
    transport = PreApiCaptureTransport(
        tokenizer=tokenizer,
        scripted_turns=scripted_turns,
        final_synthetic_usage=final_synthetic_usage,
        usage_source=usage_source,
    )
    ordered_call_ids = [cid for turn in scripted_turns for cid, _, _ in turn.tool_calls]

    async with httpx.AsyncClient(transport=transport) as http_client:
        openai_client = AsyncOpenAI(
            api_key="synthetic-local-only",
            base_url="http://127.0.0.1:9/v1",
            http_client=http_client,
        )
        model = OpenAIResponsesModel(model="synthetic-local-model", openai_client=openai_client)
        async with ObservedMCPServerStdio(
            params=mcp_params,
            use_structured_content=use_structured_content,
            tokenizer=tokenizer,
        ) as mcp_server:
            agent = Agent(
                name="client-capture-demo",
                instructions="Synthetic client capture harness.",
                model=model,
                mcp_servers=[mcp_server],
            )
            await Runner.run(
                agent,
                user_prompt,
                run_config=RunConfig(tracing_disabled=True),
            )
            mcp_calls = list(mcp_server.observed_mcp_calls)

    return build_capture_report(
        scenario_name=scenario_name,
        use_structured_content=use_structured_content,
        tokenizer_encoding=tokenizer_encoding,
        mcp_calls=mcp_calls,
        captured_requests=transport.captured_requests,
        call_id_order=ordered_call_ids,
    )
