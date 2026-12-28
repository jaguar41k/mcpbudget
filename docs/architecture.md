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

## M5 • Autonomous self-checking demonstration

The `demo` command plans four fixed synthetic experiments with `listed_fields`,
explicit ID/count/typed-value checks and zero permitted growth. The internal
worker invokes only the bundled `list_items` SDK server, with two real stdio
sessions (reference/current). It returns complete Format 2 measurements over
a private, bounded protocol. The parent validates both against the same strict
plan and calls the existing `compare_workloads` and transparency model, then
checks the measured facts against an independent expectation table. No score,
second assertion engine, substitute tokenizer or precomputed token counts.
The built-in subprocesses use the installed Python, a safe import path, a
private temporary directory and a restricted environment; a bounded worker
deadline also covers tokenizer preparation. See [demo-command.md](demo-command.md)
for public JSON, error classification and cache preparation. This does not
change ordinary workload's `--allow-calls` or external-server trust boundaries.


## M6 • Catalog stability

`transports._open_client` and `_tool_pages` share the SDK session and original
page traversal with ordinary discovery, which still sorts when measuring or
snapshotting. `_stability_collect` receives SDK-visible page models before
sorting, charges bounded canonical array work and retains complete observations
only. The untrusted names and keyed field fingerprints stay in memory;
`_stability_model` records series-local numeric tool IDs instead of values.

`_stability_analysis` is a pure all-pairs ledger, incrementally evaluating
completed processes after cleanup. For order, common-name inversions are
identified in linear scans; membership and typed field changes are independent.
Earlier confirmed facts survive later failures. Fresh-process and in-process
pairs never mix, and incompatible protocol versions are not compared. The
ledger distinguishes fully and partially compared page metadata, and marks
interrupted counts as lower bounds. See [comparison semantics](catalog-stability.md).

`_stability_report` constructs one strict typed observation, policy decision
and exit, and validates cross-field counts, witness scope and output cohesion.
`_stability` rejects path aliases before launch and rechecks before writing;
JSON/Markdown each replace atomically, not as a multi-file transaction. The
separate `scripts/stability_job_summary.py` uses first-run private paths and
strict report/exit/render consistency, without altering the ordinary workload
adapter. The SDK and resource trust boundaries remain as in SECURITY.md.

## M7 • Verified A/B v1

`_ab_plan` retains the ordinary compiler's already-read manifest provenance,
requires a full-record contract for every projection, and binds two frozen
plans to one typed logical identity. `_ab_profile` describes the existing
measurement implementation through metadata only; no second estimator is
introduced. `_ab_evidence` admits two complete Format 2 payloads via the
same existing validators, their own plan and role, a closed profile, exact
recorded accounting and pair binding. Corrective 01 adds a pinned ordinary-token
byte ceiling and `_ab_bounds` common-prefix, disjoint-path lower bounds; these
apply to every admitted trial without reading the vocabulary offline. Fresh
output is serialized and consumed
through the same controller used by replay. This verifies saved consistency,
not the truth of a coherently fabricated observation.

`_ab_decision` consumes the existing `compare_workloads` exact policy result
and resolves the separate axes of correctness, within-side observed stability,
row direction, current B policy and optional reduction goal. `_ab_render`
renders the same typed result as safe text/Markdown and JSON. `_ab_cli` starts
A then B only after both plans and outputs are validated, refuses incomplete
pairs, and uses the existing atomic output boundary. No ordinary schema,
assertion evaluator, budget arithmetic, dependencies or workflows changed.
See [Verified A/B](verified-ab.md).


## M8 · Optional measured cost diagnostics (local review candidate)

An explicit, single-use `WorkloadObserver` is threaded through the actual
A/B execution path rather than stored in a global or a ContextVar. The
engine exposes ephemeral SDK-derived strings and the already counted primary
metrics, retaining the raw serialization before top-level metadata removal.
Catalog and arguments reuse the same observed strings. When the observer is
absent, no additional serialization, tokenization, dictionary or RPC occurs.
A separately requested encoding is loaded once for the pair. Begin/reserve/
complete callbacks and immutable coordinates enforce exact call coverage;
each side is verified against the original complete evidence before the next
side starts. Failed/aborted instances cannot be reused.

`_cost_model` is a closed numeric trace and receipt validator;
`_cost_report` recomputes each trial sum, independent median, comparison
direction, original A/B outcome and bounded page details. The original A/B
budget/decision helpers are reused. `_cost_io` validates a saved numeric
trace and derives the same report without dictionary or server access. The
optional pair matching path uses the ordinary validator without saving its
private fields. Per-file atomic staging and best-effort rollback are limited
to the explicit diagnostic path. See [Explain cost](explain-cost.md).
