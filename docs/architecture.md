# Architecture decisions

## M1 • Discovery-only inspection (implemented)

`mcpbudget inspect --config PATH [--json]` launches a reviewed stdio command or contacts an explicitly configured Streamable HTTP endpoint. It reads the whole tool catalog, measures it and exits. Stdio is the reference path. TOML uses Python 3.11's `tomllib`, rejects duplicate keys and avoids an additional YAML runtime. Pydantic enforces a closed, versioned schema (`extra="forbid"`, `strict=True`, `allow_inf_nan=False`). No implicit working-directory configuration, shell, tool calls, environment expansion, token collection or writes to project files.

1. Parse configuration and resolve the local tokenizer before starting the server.
2. Use official SDK (`mcp 2.3.0`) negotiation, fresh discovery, one deadline (`anyio.fail_after`) and bounded pagination (`max_pages`). Reject ambiguous duplicate tool names (during enumeration and inside `measure()`) and incomplete results. Unwrap nested single- or multi-exception `ExceptionGroup`s cleanly (`unwrap_exception`) while preserving caller cancellation.
3. Serialize SDK-visible tool objects with aliases, omitting unset defaults (`sdk-tool-array-v1`). Sort tools by name and object keys recursively; preserve nested array order. Compact Unicode UTF-8 JSON defines the measurement. Measure the complete array once; per-tool and field counts are independent diagnostics.
4. Render versioned deterministic JSON or a human summary without leaking raw schemas, connection args, or server logs. Exit `0` on success, `1` on regressions, `2` on errors.

## M2 • Versioned snapshots and catalog regression engine (implemented)

Implemented in [snapshots.py](../src/mcpbudget/snapshots.py), [regression.py](../src/mcpbudget/regression.py), [config.py](../src/mcpbudget/config.py), and [cli.py](../src/mcpbudget/cli.py) (`snapshot`, `diff`, `check`):

1. **Versioned snapshot format (`snapshot_version = 1`)** storing measurement identity, server metadata, operational bounds, catalog counts, and per-tool metrics plus SHA-256 definition digests.
2. **Privacy & integrity:** Raw `definitions` are omitted unless `--include-definitions` is passed (and never printed to `--json` stdout); connection params are never stored. Writes are atomic (`NamedTemporaryFile` -> `flush` -> `fsync` -> `os.replace`). Reads enforce a `32 MiB` cap, reject duplicate keys and `NaN`/`Infinity`, and verify exact byte totals and SHA-256 digests.
3. **Compatibility & policies:** `ensure_compatible` fails closed (`incompatible`, exit `2`) on mismatched identity or measurement method. `compare()` evaluates `added`, `removed`, `changed` (including zero-delta SHA-256 changes), and `unchanged` tools against catalog and per-tool budgets using exact `Fraction` percentage math and explicit zero-baseline semantics.

## M3 • Generalized correctness-aware response scaling (implemented)

Implemented across [assertions.py](../src/mcpbudget/assertions.py), [suite.py](../src/mcpbudget/suite.py), [workload.py](../src/mcpbudget/workload.py), and [cli.py](../src/mcpbudget/cli.py):

1. **Bounded synthetic prototype (`mcpbudget benchmark --allow-calls`):** Preserved intact for the bundled `synthetic-search-v1` fixture (`_search_server.py`, `workload.py`) with `--revision` selection, configurable response budgets, explicit duplicate-ID checks, distinct correctness vs. budget failure fields, and CSV export.
2. **Generalized workload engine (`mcpbudget workload run | diff | check`):**
   * Supports arbitrary explicitly configured stdio or local/HTTPS MCP servers, explicit `workload.allowed_tools`, named `[[scenarios]]`, literal `{size}`/`{page}` placeholder expansion and integer `size_arg`, multi-page call overlays (`pages`), `fixture_id` + canonical SHA-256 `fixture_fingerprint` / `fixture_manifest`, `repetitions`, `warmup_runs`, `request_timeout_seconds`, and `max_response_bytes`.
   * Startup timeout is bounded via an outer AnyIO `CancelScope` whose deadline is lifted to `math.inf` after `Client.__aenter__` succeeds, preserving strict LIFO cancel-scope nesting while individual discovery and `call_tool` operations enforce their own `fail_after` deadlines.
3. **Declarative response extraction & correctness assertions (`assertions.py`):**
   * Three explicit, non-executable adapters: `structured_json` (dot-path traversal), `text_json` (strict JSON with optional recursive `flatten_children` tree flattening with collision-checked, configurable `path`, `parent`, `depth` metadata), and `text_lines` (explicit `prefix_tags`, `ignore_prefixes`, `stop_at_blank`, and `trailing_size`).
   * Unsupported non-text content fails explicitly with `response_format`; format mismatches emit actionable `extract:*` errors rather than silently passing.
   * Supports exact counts, required fields, unique IDs (`duplicates`, `missing_ids`), ordered and unordered expected IDs, recursive type-aware constant expected values and exact records (including nested arrays/objects, `True != 1`, `1 != 1.0`), strict pre-execution manifest schema validation (`ManifestEntry`), unconditional `expected_total_ids` completeness enforcement, optional secondary checks (`[[scenarios.checks]]`), and opt-in `require_text_structured_equivalence`.
4. **Deterministic execution plan, artifact integrity & timing (`suite.py`, `_io.py`):**
   * `build_workload_plan()` defines a single deterministic contract plan shared by live execution and offline `workload check` validation against both `--baseline` and `--current`, with budgets excluded from evidence identity. See the [format 2 design](workload-contract.md).
   * `WorkloadBaseline` validates strict schema, 1:1 size-to-result invariants, unique scenario names, consistent pass/error flags, and finite nonnegative timing statistics (structural validation does not cryptographically authenticate untrusted artifacts).
   * Distinguishes metric stability (`size_stable_across_trials`) from in-memory SHA-256 canonical response-content stability (`content_stable_across_trials`), evaluates `max_tokens_per_useful_result` on exact unrounded `Fraction` ratios, and centralizes atomic writes and input/manifest path-collision guards in `_io.py`.
   * Separates `startup_ms`, `discovery_ms`, per-call `round_trip_ms`, and local `tokenization_ms` (which includes serialization, extraction, and assertion evaluation) using `time.perf_counter_ns()`.
5. **First real-world validation (`benchmarks/filesystem/`):** Validated end-to-end against pinned upstream `@modelcontextprotocol/server-filesystem` (`2026.8.31`, `2.4.3`, `2.4.3 --read-only`) and a clearly labeled local experimental variant inside hardened `--network=none`, `--read-only`, non-root Docker containers.

## M4 • Strict workload planning

The CLI reads configuration and its local manifest, compiles one immutable
execution plan, and passes that same plan to live execution and contract
validation. Offline checking compares saved artifacts to the same compiler;
preview reports the result without loading tokenizer vocabularies or opening
transports. Source dictionaries, lists, and Pydantic inputs are detached from
the plan. Canonical strings and frozen tuples describe call pages once per
size; the runtime materializes fresh models locally and repeats pages with a
loop rather than storing millions of calls. Equivalent extraction projections
share parsed records per response; they retain independent assertions.
[Usage and operational limits](workload-planning.md).
