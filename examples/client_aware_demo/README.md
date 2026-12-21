# Experimental Client-Aware Pre-API Capture Prototype

> **Experimental prototype in the 0.2.0 source tree:** This optional demo preserves workload format 2 semantics and requires no external API keys or network calls.

## Purpose

MCPBudget `v0.2.0` measures MCP wire channels (`CallToolResult`, `content[].text`, `structuredContent`), but different MCP clients and agent SDKs forward different representations to a model API—and multi-turn agent loops re-transmit earlier tool outputs on subsequent model requests.

This prototype demonstrates **observing actual client forwarding** directly before the model API call using a real supported agent SDK: **`openai-agents==0.27.0`** (`Agent`, `Runner`, `OpenAIResponsesModel`, `MCPServerStdio`) talking to a local stdio MCP server (`synthetic_dual_server.py`) with `set_tracing_disabled(True)`.

* **MCP wire observer (`ObservedMCPServerStdio`):** Non-invasively observes `CallToolResult` and measures `full_serialized_mcp_result_tokens`, `text_content_tokens`, and `structured_content_tokens` (`null` when absent).
* **Pre-API HTTP capturer (`PreApiCaptureTransport`):** Wraps `httpx2.AsyncBaseTransport` on `AsyncOpenAI` to intercept the **exact serialized HTTP `POST /v1/responses` JSON request body** before API dispatch, measuring:
  * `actual_forwarded_tool_output_tokens` (and bytes, SHA-256 digest, observed wire shape — strictly `null` if a tool call was never observed in an outbound model API request; never backfilled with hypothetical channel guesses).
  * Per-request and cumulative **repeated conversation-history transmission** (`unique_forwarded_tool_output_tokens`, `cumulative_forwarded_tool_output_tokens`, `retransmitted_tool_output_tokens`, `history_amplification_ratio`, `per_call_transmission_counts`).
  * `provider_usage` (strictly `null` when unavailable in local synthetic runs; extracted verbatim only when an API response includes a valid `usage` block, kept separate from local `tiktoken` estimates).
* **Privacy by default (`store_raw_payloads = false`):** Raw prompts, tool outputs, and HTTP request bodies are never persisted in reports—only lengths, token estimates, SHA-256 digests, and structural metadata.

## Observed measurements (`openai-agents==0.27.0`, `o200k_base`, `30` identical synthetic filings)

From `uv run --locked python -m examples.client_aware_demo.demo` ([sample-capture-output.json](sample-capture-output.json)):

| Scenario (`use_structured_content`) | Calls / Model Reqs | MCP Full | MCP Text | MCP Structured | Observed Shape | Forwarded Unique | Forwarded Cumulative | Retransmitted (`Ratio`) | Provider Usage |
| --- | --- | ---: | ---: | ---: | --- | ---: | ---: | ---: | --- |
| `paginated_3x10_default_text` (`False`) | 3 / 4 | 4,274 | 1,658 | 2,502 | `list[input_text]` (matches text) | 1,733 | 3,464 | 1,731 (`2.00×`) | `null` |
| `paginated_3x10_structured` (`True`) | 3 / 4 | 4,274 | 1,658 | 2,502 | `string` (matches structured) | 3,003 | 6,004 | 3,001 (`2.00×`) | `null` |
| `single_call_30_default_text` (`False`) | 1 / 2 | 4,068 | 1,556 | 2,454 | `list[input_text]` (matches text) | 1,601 | 1,601 | 0 (`1.00×`) | `null` |
| `single_call_30_structured` (`True`) | 1 / 2 | 4,068 | 1,556 | 2,454 | `string` (matches structured) | 2,941 | 2,941 | 0 (`1.00×`) | `null` |

### Why observed pre-API capture differs from hypothetical channel guesses

1. **SDK serialization overhead:** In default mode (`use_structured_content=False`), `openai-agents` wraps text blocks as `[{"type":"input_text","text":"..."}]` (`1,733` forwarded tokens vs. `1,658` raw text tokens). In `use_structured_content=True` mode, `openai-agents` serializes with Python's default `json.dumps` spacing (`", "`, `": "`), emitting `3,003` tokens vs. `2,502` compact canonical JSON tokens (`+501` tokens).
2. **Error override (`isError=True`):** Even when `use_structured_content=True` and `structuredContent` is present, `openai-agents` falls back to forwarding the error text block on `isError=True` (covered by `test_negative_is_error_overrides_use_structured_content_assumption`).
3. **Multi-turn conversation-history amplification:** Across 3 sequential paginated tool calls (`4` model API requests), `call_p1` is transmitted `3×`, `call_p2` `2×`, and `call_p3` `1×`, doubling cumulative forwarded tool-output tokens (`3,464` vs. `1,733` unique). A single 30-row call avoids retransmission (`1,601` cumulative, `1.00×`) at the cost of a larger single-call payload.

## Reproducibility

Use the locked development environment. The client-demo group includes
socksio because disabling tracing initializes an SDK HTTP client that
honors proxy variables. The CLI has no new runtime requirement.

```sh
uv sync --locked
uv run --locked pytest -q tests/integration/test_client_aware_demo.py
uv run --locked python -m examples.client_aware_demo.demo
```

## Limitations

* **Local token estimates ≠ provider billing:** All token figures are local `tiktoken` (`o200k_base`) estimates. They do not measure provider billing, prompt-cache discounts, or model-internal special-token overhead; `provider_usage` is `null` in local synthetic runs.
* **Single SDK and API surface:** Demonstrated on `openai-agents==0.27.0` with OpenAI Responses API (`/v1/responses`). Other MCP clients (Claude Desktop, Cursor, Chat Completions, Anthropic/Gemini SDKs) have distinct forwarding and compaction policies that must be observed directly rather than inferred.
* **No real provider prompt caching observed:** Prompt caching can reduce billed cost of retransmitted prefix turns on live providers, which can only be observed via real `provider_usage.cached_input_tokens`.
