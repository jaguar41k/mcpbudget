# Federal Regulations MCP Server Case Study (`#102`: Pagination vs. Large Single Response)

This directory contains a minimal, self-contained, reproducible case study built with **MCPBudget `v0.1.1`** (`benchmark_version = 2`) evaluating the pagination versus large-response tradeoff proposed in [cyanheads/federal-regulations-mcp-server#102](https://github.com/cyanheads/federal-regulations-mcp-server/issues/102).

> **Read-only study:** No issue, pull request, comment, or outreach was sent to upstream maintainers.

## Pinned upstream provenance vs. local experimental & synthetic boundaries

| Component | Source / Pin | Classification |
| --- | --- | --- |
| Upstream MCP server binary | `@cyanheads/federal-regulations-mcp-server@0.7.0` (`166e6b7b60190746d984cfdc61cebc016d1e66be`, Apache-2.0, npm integrity `sha512-jUo7AGW2rFclwBm8gZn8tKwdMo4zxQcnmgUdjBPI+p8QvXOxBQHq7Kk80Qs9H/EtbcFaphYMKvkNwVFIw8Hopg==`) | **Unmodified upstream binary** (`per_page` cap `= 100`) |
| Large-response candidate | `Dockerfile.experimental`: 1-line edit (`max: 100` → `max: 1500`) in `list-open-comments.tool.js` and `list-public-inspection.tool.js` only | **Local experimental patch (`synthetic = true`, NOT upstream)** |
| Federal Register API data | `generate_fixtures.py` replayed over loopback (`127.0.0.1`) by `replay-entrypoint.mjs` inside `--network=none` containers | **Deterministic synthetic replay fixture** modeled on issue #102's 131-row and 1,051-row scales (NOT live `federalregister.gov` responses) |
| Base container image | `node:24-alpine@sha256:0b019592717d952c939500c73f855a8441f7b6d0b9ad4b4cdcaf086c7de477c4` | Digest-pinned, `--ignore-scripts`, non-root `65534:65534`, `--network=none`, `--read-only` |

## Discovery-only catalog measurement (`o200k_base`)

* **Upstream `0.7.0`:** `9` tools · `24,197` schema tokens · `106,667` bytes.
* **Local experimental `0.7.0-per-page-1500`:** `9` tools · `24,201` schema tokens (`+4`) · `106,671` bytes (`+4`, solely from `"100"` → `"1500"` in two `per_page` descriptions).

## Verified workload measurements (`MCPBudget 0.1.1`, `benchmark_version = 2`, 3 trials + 1 warmup)

Both strategies run against the **identical frozen synthetic fixture** (`fixture_id = "federal-regulations-synthetic-v1"`, `fixture_fingerprint = "6aef84f27f8193cce1f2aff9e0993f8cb715eceb2b96854f21fb630eff45373c"`) and validate **identical ordered records and IDs** (`count_equals_size`, `unique_ids`, `cross_page_unique`, `ordered`, `expected_total_ids`, and `exact_records` over `structuredContent.results`). Every measured cell passed `100%` of assertions and was `100%` deterministic across trials (`size_stable_across_trials = true`, `content_stable_across_trials = true`), and per-page sums matched multi-page totals exactly.

### 1. `regulations_list_public_inspection` (`131` identical synthetic filings)

| Metric (`o200k_base` estimated tokens) | Paginated upstream `0.7.0` (`per_page=100`, `2` calls) | Experimental single call (`per_page=1500`, `1` call) | Delta (Single vs. Paginated) |
| --- | ---: | ---: | ---: |
| MCP tool calls | 2 | 1 | -1 |
| **Total** full `CallToolResult` tokens | 39,749 | 39,539 | -210 (-0.53%) |
| **Peak single-call** full `CallToolResult` tokens | 30,245 | 39,539 | **1.31×** |
| **Total** response bytes | 140,251 | 139,645 | -606 |
| **Peak single-call** response bytes | 106,808 | 139,645 | **1.31×** |
| **Total** `content[].text` tokens (Markdown table) | 20,393 | 20,283 | -110 (-0.54%) |
| **Peak single-call** `content[].text` tokens | 15,516 | 20,283 | 1.31× |
| **Total** `structuredContent` tokens (JSON) | 19,157 | 19,091 | -66 (-0.34%) |
| **Peak single-call** `structuredContent` tokens | 14,595 | 19,091 | 1.31× |
| Loopback round-trip latency p50 / p95 (ms) | 18.52 / 27.03 | 14.23 / 19.91 | -4.29 ms (-23.17%) |
| Valid records / correctness | 131 / 131 (`pass`) | 131 / 131 (`pass`) | identical |

### 2. `regulations_list_open_comments` (`1,051` identical synthetic documents)

| Metric (`o200k_base` estimated tokens) | Paginated upstream `0.7.0` (`per_page=100`, `11` calls) | Experimental single call (`per_page=1500`, `1` call) | Delta (Single vs. Paginated) |
| --- | ---: | ---: | ---: |
| MCP tool calls | 11 | 1 | -10 |
| **Total** full `CallToolResult` tokens | 316,393 | 314,713 | -1,680 (-0.53%) |
| **Peak single-call** full `CallToolResult` tokens | 30,103 | 314,713 | **10.45×** |
| **Total** response bytes | 1,103,891 | 1,098,405 | -5,486 |
| **Peak single-call** response bytes | 105,166 | 1,098,405 | **10.44×** |
| **Total** `content[].text` tokens (Markdown table) | 150,237 | 149,247 | -990 (-0.66%) |
| **Peak single-call** `content[].text` tokens | 14,293 | 149,247 | 10.44× |
| **Total** `structuredContent` tokens (JSON) | 164,742 | 164,382 | -360 (-0.22%) |
| **Peak single-call** `structuredContent` tokens | 15,677 | 164,382 | 10.49× |
| Loopback round-trip latency p50 / p95 (ms) | 146.80 / 172.23 | 97.87 / 110.61 | -48.94 ms (-33.33%) |
| Valid records / correctness | 1,051 / 1,051 (`pass`) | 1,051 / 1,051 (`pass`) | identical |

## Key engineering observations

1. **Minimal total-token difference (-0.53%), massive peak-response jump (10.45×):** Raising `per_page` from `100` to `1,500` eliminates repeated Markdown/JSON envelopes (`-1,680` tokens on `open_comments`), cuts MCP tool calls from `11` to `1`, and avoids `10` redundant full-window API fetches—but spikes single-call payload size to `1.10 MB` (`314,713` full `CallToolResult` tokens; `149,247` Markdown `text` tokens; `164,382` `structuredContent` tokens).
2. **Dual-channel amplification:** Because both tools return a full Markdown table in `content[0].text` **and** the complete JSON list in `structuredContent`, the full serialized `CallToolResult` is `1.91×–2.11×` the size of one channel by estimated tokens (e.g. `314,713 / 164,382 ≈ 1.91` for the experimental open-comments result vs. its structured channel). Actual tokens sent to a model depend on what the specific MCP client/SDK forwards (see Task 3 in `examples/client_aware_demo/`).
3. **Multi-turn amplification vs. single-turn peak:** In sequential agent loops where each page requires a new model request, `11` paginated calls cause earlier pages to be re-transmitted across later turns, whereas `1` single call avoids multi-turn re-transmission at the cost of a `10.45×` higher single-response peak.

## Verified negative controls

`reproduce.sh` injects deterministic replay faults (`REPLAY_FAULT=missing` and `REPLAY_FAULT=duplicate`) against **both** strategies and verifies MCPBudget `v0.1.1` fails closed with exit `1` and `failure_reasons = ["correctness"]`:

* **Missing record (`REPLAY_FAULT=missing`):** Both upstream paginated and experimental single-call return `130/131` (`public_inspection`) and `1,050/1,051` (`open_comments`) and fail with `["count", "ids_or_order", "exact_records", "cross_page_completeness"]`.
* **Duplicate record (`REPLAY_FAULT=duplicate`):** Replaces row `100` (first row of page 2 at `per_page=100`) with a copy of row `0`.
  * On `public_inspection`, both strategies emit the duplicate ID and fail with `["duplicates", "ids_or_order", "exact_records", "cross_page_duplicates", "cross_page_completeness"]`.
  * On `open_comments`, upstream `listOpenComments` deduplicates raw API rows by `documentNumber` in a `Map`, reducing the returned count to `1,050/1,051`, which MCPBudget still catches as `["count", "ids_or_order", "exact_records", "cross_page_completeness"]`.

The summary verifies the exact error set (not just one matching reason),
record counts, scenario/size, pagination and contract identity against the
matching positive artifact. Missing, extra or unrelated errors fail
verification, including under `python -O`.

## Reproducibility

Requires Python 3.11+, `uv`, and a running Docker daemon. Put the intended
Python environment on `PATH` for CLI servers. By default the runner writes a
fresh `run-v2.*` directory and does not change the historical data. If you pass
an output path, it must be a new directory:

```sh
./benchmarks/federal-regulations/reproduce.sh
```

## Limitations

* **Synthetic replay fixture, not live API data:** Fixture text lengths approximate issue #102's reported sizes (`131` filings / `1,051` documents), but real Federal Register titles, abstracts, and docket arrays vary daily.
* **Loopback replay latency ≠ live WAN latency:** Measured `round_trip_ms` reflects local IPC + loopback HTTP + JSON/Markdown serialization inside Docker, not network latency to `www.federalregister.gov`. On live networks, eliminating 10 full-window upstream HTTP fetches would yield substantially larger latency savings than loopback shows.
* **Checked vs. unchecked channels:** Assertions verify `structuredContent.results` (`exact_records`, `unique_ids`, `cross_page_unique`, `expected_total_ids`). `content[0].text` Markdown output is measured separately (`text_tokens`) and is not parsed by assertions.
* **Local estimates ≠ provider billing:** All token figures are local `tiktoken` (`o200k_base`) estimates, not provider usage or billing figures.
