# Benchmark Methodology & Independent Audit Notes

## 1. What MCPBudget actually measures

* **Complete serialized `CallToolResult` (`response_tokens`, `response_bytes`):** Counted locally with `tiktoken/0.14.0` (`o200k_base`, `encode_ordinary`) over canonical compact UTF-8 JSON of the SDK-visible `CallToolResult` with `_meta` stripped (`serialization = "sdk-call-result-no-meta-v1"`).
* **Independent content views (`text_tokens`, `structured_tokens`):**
  * `text_tokens`: sum of `encode_ordinary(block.text)` across `TextContent` blocks.
  * `structured_tokens`: `encode_ordinary(canonical_json(structured_content))` when present (`0` otherwise).
  * Because BPE token boundaries change across JSON delimiters and string escaping (`\n`, `\"`), `text_tokens + structured_tokens` does not equal `response_tokens`.
* **Client forwarding caveat (dual representation):** `@modelcontextprotocol/server-filesystem` (`2026.8.31` and `2.4.3`) populates **both** `content[0].text` and `structuredContent: { content }` with the same formatted listing. **Not every AI client forwards the complete serialized `CallToolResult` to an LLM**—some clients forward only `content[].text`, some prefer `structuredContent`, and some serialize the full result object. MCPBudget reports all three quantities independently so teams can evaluate the view matching their client.
* **Estimated tokens vs. provider billing:** All token metrics are deterministic local `tiktoken` serialization estimates, **never** provider-reported billing usage, prompt framing totals, or guaranteed cost savings.
* **Tokens per useful result (`tokens_per_useful_result`):** `round(response_tokens / valid_record_count, 2)` for display **only** when every configured correctness assertion passes across all measured trials; `null` otherwise. Budget checks (`max_tokens_per_useful_result`) compare the exact unrounded rational ratio `Fraction(response_tokens, valid_record_count)`.
* **Measured vs. checked vs. unchecked vs. model-input representations:**
  1. *Measured:* `response_tokens` (canonical SDK `CallToolResult` without `_meta`), `text_tokens` (`content[].text`), and `structured_tokens` (`structuredContent`).
  2. *Checked by assertions:* only the channel configured in `[scenarios.extract]` (`text_lines` for `list_directory*`, `text_json` for `directory_tree`).
  3. *Unchecked:* `structuredContent` and summary footers (`Total:`, `Combined size:`) are not asserted in this `filesystem-v1` contract.
  4. *Actual model input:* unknown without host-level evidence.
* **Tool catalog (`catalog.total_schema_tokens`):** Canonical compact UTF-8 JSON array of all SDK-visible tools returned by `tools/list` (`sdk-tool-array-v1`), plus individual counts for each allowlisted tool.

## 2. Provenance & separation of upstream vs. experimental runs

* **Unmodified upstream releases (`synthetic = false`):**
  * `@modelcontextprotocol/server-filesystem@2026.8.31` (git `a40bc270fb5ece62673f8a1196f57116d885c5eb`, `@modelcontextprotocol/sdk@1.32.2`, protocol `2025-11-25`, reported `serverInfo.version = "0.2.0"`).
  * `@modelcontextprotocol/server-filesystem@2.4.3` (`@modelcontextprotocol/server@2.5.0`, protocol `2026-07-28`, reported `serverInfo.version = "2.4.3"`, SLSA v1 provenance), measured both with default flags and with upstream `--read-only`.
* **Local experimental variant (`synthetic = true`, NOT upstream):**
  * `mcpbudget-fs-experimental:2.4.3-compact-tree` ([Dockerfile.experimental](Dockerfile.experimental)) modifies exactly one line in `2.4.3`'s `dist/server.js`: `JSON.stringify(treeData, null, 2)` -> `JSON.stringify(treeData)`.
  * It is explicitly labeled `synthetic = true` in config, JSON, CSV, and charts, and is never attributed to upstream maintainers.

## 3. Fixture design (`filesystem-v1`)

Generated deterministically by [generate_fixtures.py](generate_fixtures.py) with zero host files (manifest canonical SHA-256 `f859adf095be9cfe46b17a4dc77117262e30814bc1d706b6affbd355e8cf21f1`):

1. **Flat short names (`flat-{1,10,25,50,100,250,500}`):** `doc-0001.txt` .. `doc-0500.txt` (12 chars), cycling byte sizes `512`, `1024`, `1536`, `2048` (`512 B`, `1.00 KB`, `1.50 KB`, `2.00 KB`).
2. **Flat long names (`long-{1,10,25,50,100}`):** `service-telemetry-snapshot-archive-record-0001.json` .. `0100.json` (52 chars), same size cycle.
3. **Nested 3-level trees (`nested-{10,25,50,100}`):** `5` top-level directories (`group-01`..`group-05`) × `2` subdirectories (`sub-01`, `sub-02`) = `15` directories + `N` files (`item-0001.txt`..`item-{N:04d}.txt`) at depth `2` (`N + 15` total tree nodes).

## 4. Equivalent information contracts & assertion coverage

Operations are compared as equivalent **only** where their required information contracts match:

* `list_directory` vs. `directory_tree` on `flat-{size}`: both return the exact filenames and `file`/`directory` classification for every entry in a flat directory.
* `list_directory_with_sizes` carries additional per-file size metadata (`size_text`) and summary totals, so it is compared to `list_directory` as a **metadata overhead measurement**, not as an identical-information equivalent.

Configured declarative correctness assertions:

* `list_directory`: `text_lines` adapter (`[FILE] `, `[DIR] `); unordered exact filename multiset, exact `type`, exact count, zero duplicates.
* `list_directory_with_sizes`: `text_lines` adapter (`[FILE] `, `[DIR] `, `trailing_size = true`); ordered exact match on `name`, `type`, and `size_text`, exact count, zero duplicates. **Explicit assertion boundary:** summary footer lines starting with `Total:` and `Combined size:` are skipped via `ignore_prefixes` and are not asserted.
* `directory_tree`: `text_json` adapter with recursive `flatten_children = "children"`; unordered exact match on `path`, `type`, `parent`, and `depth` across every directory and file node, exact node count, zero duplicates.

**No general semantic equivalence claim:** Passing all configured assertions establishes only that the declared structural, identifier, type, size, and parent-child properties hold on this fixture.

## 5. Cross-revision protocol shift (`2026.8.31` -> `2.4.3`)

Between `2026.8.31` (protocol `2025-11-25`) and `2.4.3` (protocol `2026-07-28`), raw `text_tokens` changed by **exact `0`** across all 35 cells. Every `CallToolResult` in `2.4.3` includes the protocol-v2 field `"resultType":"complete"`, adding a constant **+24 bytes (+5 tokens)** to `response_tokens` independent of directory size (`+14.71%` at `size = 1`, `+0.02%` at `size = 500`). This is a protocol envelope change, not per-record content inflation.

## 6. Timing & statistical limitations

* Clock: `time.perf_counter_ns()` (monotonic), separating `startup_ms` (container + Node + handshake), `discovery_ms` (`tools/list`), `round_trip_ms` (client serialization + Docker stdio IPC + server work + SDK decoding—**not pure server processing time**), and local `tokenization_ms` (which includes canonical JSON serialization, extraction, and assertion evaluation, not BPE alone).
* Trials: `warmup_runs = 1`, `repetitions = 5` per cell. Budgets evaluate the nearest-rank median (`response_tokens_median`), not worst-case trials (`response_tokens_max`).
* Stability: historical `v0.1.0` JSON artifacts recorded metric stability (identical bytes, tokens, and pass status across trials). Starting in `v0.1.1`, `deterministic_across_trials` requires both metric stability (`size_stable_across_trials`) and identical in-memory SHA-256 digests of canonical serialized responses across trials (`content_stable_across_trials`).
* Transitive npm dependency note: `Dockerfile.upstream` pins the top-level package version (`@modelcontextprotocol/server-filesystem@2.4.3`), and npm integrity digests were recorded at benchmark time; transitive npm dependencies are not lockfile-pinned inside the image build unless a lockfile or prebuilt image digest is pinned.
* Percentiles: nearest-rank (`rank = ceil(p / 100 * n)`). With `n = 5`, `p50` is the 3rd sample and `p95` equals `max`; these are descriptive diagnostics, not statistically robust tail estimates.
* Deterministic measurements (`scenarios`, `catalog`) are isolated from volatile `timing` metadata (`diff` and `check` ignore `timing`).
* Post-decode SDK buffering (`mcp 2.3.0`): `max_response_bytes` (`2 MiB`) executes after single-message SDK decoding. Docker cgroup flags (`--memory=256m --memory-swap=256m --cpus=1 --pids-limit=64`) bound the external Filesystem Server container's own resources, not the host MCPBudget client process; bounding pre-decode memory exhaustion in the MCPBudget client process for untrusted servers additionally requires OS/container memory limits on the MCPBudget process itself.
