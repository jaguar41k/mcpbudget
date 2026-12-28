# MCPBudget User Guide & Reference

This guide covers MCPBudget 0.4.0. Review
[migration from 0.1.1](workload-migration.md) and [the A/B profile boundary](verified-ab.md)
before reusing measurements.

## 1. Installation

Requires Python 3.11+. The PyPI distribution name is **`mcpbudget-cli`** (distinct from unrelated `mcp-budget`); installing it provides the **`mcpbudget`** CLI command and **`mcpbudget`** Python import namespace.

```sh
python -m pip install mcpbudget-cli==0.4.0
mcpbudget --version
```

The demo catalog baseline (171 estimated tokens) uses MCP SDK 2.3.0 from uv.lock.
A different SDK may change the catalog. Reproduce the baseline with the locked dependencies.

For reproducible lockfile installs from source (including the bundled `examples/` and `benchmarks/filesystem/` harness):

```sh
# From the v0.4.0 source directory
uv sync --locked
uv run --locked mcpbudget --version
```

### Offline tokenizer cache

`tiktoken` downloads public BPE vocabulary files on first use (outside MCP request timeouts). For offline or air-gapped CI, set `TIKTOKEN_CACHE_DIR` to a persistent directory and prefetch once while connected:

```sh
export TIKTOKEN_CACHE_DIR="$PWD/.tiktoken-cache"
python -c "import tiktoken; tiktoken.get_encoding('o200k_base'); tiktoken.get_encoding('cl100k_base')"
```

When upgrading from 0.3.0, rerun both sides of any strict Verified A/B
comparison with the same version. The ordinary Format 2 rules still apply.
See [Explain measured differences](explain-cost.md) to record cost diagnostics
during the run and review them offline.

## 2. Quickstart

See [Verified A/B](verified-ab.md) for comparing two revisions against a shared contract.

### Standalone one-command demo

From any empty directory in the installed environment:

```sh
mcpbudget demo
mcpbudget demo --json
```

There are four real checks on a fixed bundled MCP SDK server. The expected
individual check codes are 0 (normal), 1 (budget growth), 1 (missing record),
and 0 (safe reduction within the listed-field contract). Demo exit 0 means
all four results matched the self-check, not that every check passed. Demo
exit 1 means an unexpected result; exit 2 means invalid arguments or inability
to produce trustworthy evidence. The first run may require the public
`o200k_base` tokenizer vocabulary; prefetch as described above before going
offline. See the [complete demo contract](demo-command.md).

The older synthetic search prototype remains available and intentionally
requires a separately reviewed TOML and `--allow-calls`:

```sh
cat <<'EOF' > workload.toml
version = 1
fixture = "synthetic-search-v1"
allow_tools = ["search"]
limits = [10, 100]
max_growth_tokens = 0
EOF
mcpbudget benchmark -c workload.toml --allow-calls
```

Run individual benchmark revisions with `--revision baseline`, `inflated`,
or `missing` for their actual check exit codes 0, 1, and 1 respectively.

### Audit your own MCP server (discovery-only)

```sh
cat <<'EOF' > mcpbudget.toml
version = 1
server_id = "my-mcp-server"

[server]
transport = "stdio"
command = "python"
args = ["path/to/your_server.py"]

[tokenizer]
encoding = "o200k_base"

[budgets]
max_growth_tokens = 50
max_growth_percent = 10
EOF

mcpbudget inspect -c mcpbudget.toml
mcpbudget snapshot -c mcpbudget.toml -o baseline.json
mcpbudget check -c mcpbudget.toml --baseline baseline.json --json
```

### From a cloned repository checkout

```sh
# 1. Inspect a local demo MCP server (discovery-only, never calls tools)
uv run --locked mcpbudget inspect -c examples/demo.toml

# 2. Save a deterministic v1 catalog snapshot and check against baseline
uv run --locked mcpbudget snapshot -c examples/demo.toml -o /tmp/demo-snapshot.json
uv run --locked mcpbudget diff examples/baseline.json /tmp/demo-snapshot.json
uv run --locked mcpbudget check -c examples/demo.toml --baseline examples/baseline.json --json

# 3. Run the bundled synthetic response scaling demo across all 5 sizes (1..100)
uv run --locked mcpbudget benchmark -c examples/workload.toml --allow-calls --revision baseline   # exit 0
uv run --locked mcpbudget benchmark -c examples/workload.toml --allow-calls --revision inflated   # exit 1 (budget)
uv run --locked mcpbudget benchmark -c examples/workload.toml --allow-calls --revision missing    # exit 1 (correctness)
```

## 3. CLI reference

Read redirected demo text and workload `--explain` reports as UTF-8, including
on Windows with a legacy console code page.

[Catalog stability](catalog-stability.md) uses the existing reviewed stdio configuration.

Discovery and ordinary workload commands share a strict exit-code contract. The
standalone `demo` uses the same individual check codes but has its own
self-check verdict as described above:
* **`0`**: success, or all correctness assertions and configured budgets passed.
* **`1`**: correctness failure or token budget policy violation.
* **`2`**: CLI usage error, invalid configuration, incompatible baseline/snapshot, unsupported response format, timeout, response-size cap, or transport failure.

`--json` emits a single compact JSON line on stdout with zero ANSI escape sequences and suppresses SDK logs and child stderr.
Specify it before a command or inside it, for example `mcpbudget --json inspect -c PATH`
or `mcpbudget workload check --json -c PATH --baseline BASELINE`. A group-level
flag is inherited by its subcommands. Usage errors return exit 2 with
`{"error":{"code":"usage","message":"..."}}`; execution errors keep their
existing codes. Flag values and positional arguments after `--` are data,
not flags. `--help` and `--version` remain human-readable.

| Command | Mode | Key flags |
| --- | --- | --- |
| `mcpbudget --version` (`-V`) | Local | Prints installed package version and exits `0`. |
| `mcpbudget inspect` | Discovery only | `-c PATH`, `--json` |
| `mcpbudget snapshot` | Discovery only | `-c PATH`, `-o PATH`, `--include-definitions` (file only, omitted from `--json` stdout), `--json` |
| `mcpbudget diff` | Offline | `BASELINE CURRENT`, `--json` |
| `mcpbudget check` | Live discovery or offline (`--current`) | `-c PATH`, `--baseline PATH`, `--current PATH`, `--json` |
| `mcpbudget stability` | Repeated stdio discovery | `-c PATH`, `--profile`, `--fail-on`, `--json`, `--markdown PATH` |
| `mcpbudget workload ab plan` | Offline paired planning | `--reference-config`, `--candidate-config`, `--json` |
| `mcpbudget workload ab run` | Live paired workloads | Both configs, `--allow-calls`, `--save-evidence PATH`, `--markdown PATH`, `--json` |
| `mcpbudget workload ab check` | Offline paired verification | Both configs, `--evidence PATH`, `--require-reduction`, `--markdown PATH`, `--json` |
| `mcpbudget demo` | Fixed bundled synthetic workload | `--json`, `--help`; self-check 0/1/2 |
| `mcpbudget benchmark` | Bundled local synthetic server | `-c PATH`, `--allow-calls` (required), `--revision baseline\|inflated\|missing`, `--csv PATH`, `--json` |
| `mcpbudget workload plan` | Local config and manifests only; no MCP server | `-c PATH`, `--strict`, `--explain` (text only), `--json`, `--show-arguments` (JSON only) |
| `mcpbudget workload run` | Configured MCP server | `-c PATH`, `--allow-calls` (required), `-o PATH`, `--csv PATH`, `--omit-timing`, `--strict`, `--json` |
| `mcpbudget workload diff` | Offline | `BASELINE CURRENT`, `--json` |
| `mcpbudget workload check` | Live (`--allow-calls`) or offline (`--current`) | `-c PATH`, `--baseline PATH`, `--current PATH`, `--allow-calls`, `-o PATH`, `--csv PATH`, `--omit-timing`, `--strict`, `--explain` (text only), `--markdown PATH`, `--json` |

## 4. TOML configuration

All TOML files use Python's `tomllib` and strict Pydantic validation (`extra="forbid"`, `strict=True`, `allow_inf_nan=False`). Unknown keys and duplicate keys fail with exit `2` without echoing raw secret values.

### Catalog configuration (`inspect`, `snapshot`, `check`)

```toml
version = 1
server_id = "local-demo"      # 1-80 chars: [a-zA-Z0-9._-]
revision = "1.0.0"            # optional label
fixture_id = "demo-v1"        # optional label

[server]
transport = "stdio"           # or "streamable_http"
command = "python"            # stdio only (no shell expansion)
args = ["examples/demo_server.py"]
# url = "http://127.0.0.1:8000/mcp"  # streamable_http: HTTPS or loopback HTTP only
timeout_seconds = 30          # (0, 300]
max_pages = 100               # 1..1000

[tokenizer]
encoding = "o200k_base"       # "o200k_base" or "cl100k_base", OR model = "gpt-4o"

[budgets]
total_schema_tokens = 200
tool_tokens = 120
max_growth_tokens = 10
max_growth_percent = 10       # exact rational Fraction comparison
allow_additions = false       # bool or explicit tool name list
allow_removals = false        # bool or explicit tool name list

[budgets.tools.status]        # per-tool override inheriting unset defaults
tool_tokens = 75
```

### Generalized workload configuration (`workload plan`, `workload run`, `workload check`)

Start with the [offline workload plan Quick Start](workload-planning.md) for strict validation,
total limits, per-page counts, and explicit extraction/matching modes.

```toml
version = 1
server_id = "my-mcp-server"
revision = "v1.0.0"
synthetic = false

[server]
transport = "stdio"
command = "docker"
args = ["run", "--rm", "-i", "--network=none", "--read-only", "my-server:1.0.0", "/fixtures"]
timeout_seconds = 30.0

[tokenizer]
encoding = "o200k_base"

[workload]
fixture_id = "my-fixture-v1"
fixture_manifest = "manifest.json"        # optional relative JSON manifest
fixture_fingerprint = "<64-hex-sha256>"   # verified against manifest if both given
allowed_tools = ["list_directory"]        # explicit tool allowlist
repetitions = 5                           # 1..50 measured trials per size
warmup_runs = 1                           # 0..10 unmeasured warmups
request_timeout_seconds = 15.0            # (0, 300]
max_response_bytes = 524288               # post-decode bound (1..16 MiB)

[budgets]
max_response_tokens = 20000
max_growth_tokens = 100
max_growth_percent = 5.0
max_tokens_per_useful_result = 50.0

[[scenarios]]
name = "flat_listing"
tool = "list_directory"                   # must appear in workload.allowed_tools
sizes = [1, 10, 25, 50, 100]              # strictly increasing positive ints
arguments = { path = "/fixtures/flat-{size}" }
# size_arg = "limit"                      # optional integer argument set to size
# pages = [{ page_idx = 0 }, { page_idx = 1 }]  # optional multi-page call overlays
# allow_duplicate_calls = true  # only for intentionally identical call sequences

[scenarios.extract]
adapter = "text_lines"                    # "structured_json" | "text_json" | "text_lines"
prefix_tags = { "[FILE] " = "file", "[DIR] " = "directory" }

[scenarios.assert]
count_equals_size = true
id_field = "name"
unique_ids = true
ordered = false
required_fields = ["name", "type"]
manifest_key = "flat_names"
```

### Argument preflight

`{size}` is replaced in string values in both `arguments` and `pages`.
`{page}` is replaced in page overlays only, with a zero-based index. Overlays can
still intentionally replace ordinary base arguments. If a surviving base
argument contains `{page}`, move it to the relevant overlays. Do not define a
`size_arg` key anywhere else: it is reserved for the injected integer. To use
fixed per-page values instead, remove `size_arg` and define the values in
`pages`. Different sizes must produce different **ordered** sequences of calls
by default. Use `allow_duplicate_calls = true` only when intentionally measuring
identical requests at multiple sizes. It does not bypass key or template checks.
The same preflight runs live and offline; no arguments are silently rewritten.

## 5. Declarative assertions & extraction adapters

MCPBudget never evaluates Python expressions, shell strings, or arbitrary user regexes:

| Adapter | Input source | Supported options |
| --- | --- | --- |
| `structured_json` | `CallToolResult.structured_content` | `path` (list of nested object keys; empty for root array), `flatten_children`, `name_field`, `tree_metadata_fields` |
| `text_json` | Concatenated `TextContent` blocks parsed as strict JSON | `path`, `flatten_children`, `name_field`, `tree_metadata_fields` |
| `text_lines` | Lines of `TextContent` blocks | `prefix_tags` (maps prefix -> `type`), `ignore_prefixes`, `ignore_blank`, `stop_at_blank`, `trailing_size` (parses right-aligned size suffix into `size_text`) |

A tree projection adds computed `path`, `parent` and `depth` without changing
the remaining source fields. An existing field using a computed name fails
with `extract:tree_metadata_collision` even if both values happen to agree.
Choose distinct output names to keep and assert both sets of fields:
`tree_metadata_fields = { path = "tree_path", parent = "tree_parent", depth = "tree_depth" }`.
Update any assertions and manifests that refer to the computed fields.

Assertion fields under `[scenarios.assert]`:
* `count_equals_size`, `expected_count`: exact record count (`"count"`).
* `required_fields`: non-null presence on every record (`"missing_fields"`).
* `id_field`, `unique_ids`: duplicate detection (`"duplicates"`) and missing-identifier detection (`"missing_ids"`).
* `expected_ids`, `ordered`: exact sequence when `ordered = true` (`"ids_or_order"`) or exact multiset when `ordered = false` (`"missing_or_extra_ids"`).
* `expected_values`: recursive, strictly type-aware constant field values across all records (`"expected_values"`). Supports scalars, nested arrays, and nested objects.
* `exact_records`: per-record recursive, strictly type-aware field matching, ordered or keyed by `id_field` (`"exact_records"`). When `ordered = false`, every expected record must provide a valid unique identifier (missing or duplicate expected IDs fail configuration validation with exit `2`).
* `manifest_key`: resolves and strictly validates `manifest["scenarios"][manifest_key][str(size)]` for `expected_count`, `expected_ids`, `exact_records`, and `expected_total_ids` before execution.
* `cross_page_unique`, `expected_total_ids`: validates zero duplicate IDs across calls (`"cross_page_duplicates"`) and full union completeness (`"cross_page_completeness"`). `expected_total_ids` is always enforced when configured (including on single-call workloads without `cross_page_unique`).
* Optional secondary checks (`[[scenarios.checks]]`) evaluate additional `extract` + `assert` contracts on the same tool response (e.g., validating both `entities` and `relations` on a graph response).
* Optional `require_text_structured_equivalence = true` (default `false`) opts into verifying that `content[].text` parses as strict JSON equal to `structuredContent`; it is never forced universally so tools with intentionally distinct text summaries and structured payloads remain supported. Parity accepts non-null JSON values (including one-byte numbers) and does not make JSON adapters accept scalars. Under this contract, `structuredContent: null` still counts as absent; an explicit `{}`, `[]`, `false`, or JSON string `""` does not.

Selected manifest entries must be nonempty. Inline and manifest constraints
apply together. Duplicated definitions must agree, including list order.
Omit unused constraints. Null is allowed within expected records.
Explicit counts, size checks and lengths of ID and record lists must agree.
Use disjoint nonblank tag and ignore prefixes. Per-row rules alone permit
an empty list. Require a count or expected IDs to enforce completeness.

**Numeric and identifier comparison semantics:**
* Comparisons and hashes use decoded JSON values. Integer zero includes -0.
  Float values use finite binary64. For example, 1.00000000000000001 and 1.0
  decode identically. Underflow may yield signed zero. Integers remain exact
  within decoder limits. Float budget limits use the shortest round-trip
  decimal representation of the decoded value. Arbitrary decimal precision
  and original SDK wire spelling are unavailable. Duplicate keys are rejected
  in JSON parsed here. Earlier SDK decoding may have already lost information.
  Workload arguments, expected JSON values and decoded response channels
  have a depth limit of 64.
* Field comparisons are strictly type-aware and recursive: `bool`, `int`, `float`, `str`, `null`, `list`, and `dict` are distinct types (`true != 1`, `false != 0`, `1 != 1.0`, `-0.0 != 0.0`).
* Record identifiers extracted via `id_field` accept non-empty strings (compared by exact Unicode code points with no implicit NFC/NFD normalization or trimming) and exact integers (excluding `bool` and `float`), which canonicalize to base-10 strings for ID matching and uniqueness checks (`1` and `"1"` collide under `unique_ids = true`). Field values in `exact_records` and `expected_values` remain strictly type-aware without integer-to-string coercion.

**Measured vs. checked vs. unchecked vs. actual model input:**
1. *Measured response representation:* canonical compact SDK `CallToolResult` without `_meta` (`response_tokens`), plus separate `text_tokens` and `structured_tokens`.
2. *Checked representation:* only the channel targeted by `[scenarios.extract]` (plus any configured `[[scenarios.checks]]` or opt-in `require_text_structured_equivalence = true`).
3. *Unchecked representations:* any fields or channels not explicitly targeted by assertions.
4. *Actual model input:* unknown without host-level evidence.

## 6. Baselines & compatibility validation

* **Catalog snapshots (`snapshot_version = 1`):** Compare compatible snapshots on `server_id`, `fixture_id`, `protocol_version`, `transport`, `tokenizer`, `encoding`, `serialization`, `measurement`, `sdk_version`, and differing non-null `server_name`. Equal-token schema edits are detected via per-tool `sha256` digests (`status = "changed"`).
* **Workload baselines (`benchmark_version = 2`):** Live runs and offline `workload check` share a single deterministic `WorkloadExecutionPlan`. Offline checks validate **both** `--baseline` and `--current` against the current TOML configuration across `benchmark_version`, `server_id`, `fixture_id`, `fixture_fingerprint`, `transport`, allowed tools, repetitions, warmups, tokenizer version, `encoding`, `serialization`, `measurement`, and per-scenario `name`, `tool`, `sizes`, `call_count`, `canonical_arguments` (including pagination overlays), `extract_fingerprint`, and `assert_fingerprint`. Changing assertions, extractors, arguments, sizes, or scenario names while reusing older artifacts fails closed with exit `2` (`incompatible`) instead of inheriting a stale `PASS`. Intentional budget-only policy changes remain compatible with recorded measurements.
* **Tree extraction migration:** Format 2 and its schema stay the same, but the
  tree extraction contract has a new fingerprint because old evidence could
  silently reflect overwritten data. Regenerate **both** artifacts and invalidate
  cached runs for workloads with `flatten_children` in primary or secondary
  checks. `workload diff` describes compatible historical pairs only; differing
  extraction fingerprints still prevent comparison. Exit 0 on descriptive
  diff is not a budget PASS. Valid non-tree fingerprints remain unchanged. V1 and
  unknown workload versions still fail closed.
* **Artifact integrity & trust boundary:** `read_workload_baseline` enforces 1:1 size-to-result invariants, unique scenario names, strict numeric ranges, finite nonnegative timing statistics, and consistent pass/correctness/error flags (malformed artifacts return exit `2` with structured JSON error). Structural validation does not cryptographically authenticate externally supplied artifacts.
* **Configured arguments in workload JSON:** Workload JSON artifacts store configured `canonical_arguments` for contract verification even though raw responses are omitted; use synthetic, non-sensitive arguments only.
* **Trial stability vs. median budgeting:** `deterministic_across_trials` requires both identical byte/token metrics (`size_stable_across_trials`) and identical in-memory SHA-256 digests of canonical serialized responses (`content_stable_across_trials`). Budgets evaluate the nearest-rank median (`response_tokens_median`), not worst-case trials, and evaluate `max_tokens_per_useful_result` on exact unrounded rational ratios (`Fraction`).

## 7. Regression policies

* **Catalog budgets:** `total_schema_tokens`, `tool_tokens`, `max_growth_tokens`, `max_growth_percent`, `allow_additions`, `allow_removals`, and `[budgets.tools.<name>]` overrides. Positive growth from a zero baseline has `percent = null` and violates any finite `max_growth_percent`. Unmatched tool overrides fail with exit `2`.
* **Workload budgets:** `max_response_tokens`, `max_growth_tokens`, `max_growth_percent`, and `max_tokens_per_useful_result` (optional per-scenario `[scenarios.budgets]` overrides). Check reports distinguish `"baseline_correctness"`, `"correctness"` and `"budget"`; a cheaper response that drops or duplicates required records always fails with exit `1`.

## 8. GitHub Actions integration

See [.github/workflows/context-budget.yml](../.github/workflows/context-budget.yml) and [.github/workflows/ci.yml](../.github/workflows/ci.yml).

The workload job keeps the original synthetic benchmark smoke test and
compares a new live measurement against
[`examples/workload-gate-baseline.json`](../examples/workload-gate-baseline.json).
The job writes the current measurement and comparison separately and never
regenerates the reference. For an intentional baseline change, measure to a
separate candidate, inspect the diff, and only then replace and review the
reference in the same code review:

```sh
uv run --locked mcpbudget workload run -c examples/workload-gate.toml \
  --allow-calls --omit-timing --output workload-candidate.json
uv run --locked mcpbudget workload diff examples/workload-gate-baseline.json workload-candidate.json
```

The catalog job uses a separate reference:

```yaml
- name: Enforce catalog budget
  run: |
    uv run --locked --no-dev mcpbudget check -c examples/demo.toml \
      --baseline examples/baseline.json --json > context-report.json
- name: Upload report even on failure
  if: always()
  uses: actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9 # v7.0.2
  with:
    name: context-report
    path: context-report.json
    if-no-files-found: error
```

Shell redirection (`>`) preserves the exact `0 / 1 / 2` exit code while `if: always()` retains the machine-readable JSON/CSV report on failures.

## 9. Reproducing the Filesystem Server benchmark

Requires Python 3.11+, `uv`, and a running Docker daemon:

```sh
./benchmarks/filesystem/reproduce.sh
```

See [benchmarks/filesystem/README.md](../benchmarks/filesystem/README.md) and [benchmarks/filesystem/methodology.md](../benchmarks/filesystem/methodology.md) for provenance, isolation controls, and methodology.

## 10. Security boundaries & known limitations

* **No built-in sandbox:** Always isolate unfamiliar external MCP servers inside `--network=none`, `--read-only`, non-root containers with memory/CPU/PID limits and read-only synthetic fixtures. See [SECURITY.md](../SECURITY.md) and [docs/security-audit.md](security-audit.md).
* **Post-decode SDK buffering (`mcp 2.3.0`):** `stdio_client` and `streamable_http` (`application/json`) buffer messages before MCPBudget's `4 MiB` catalog limit or `max_response_bytes` limit runs. Post-decode byte checks do not prevent pre-decode memory exhaustion in the MCPBudget client process; isolating only the server container is not enough—apply OS/container memory and runtime limits to the MCPBudget client process itself for unfamiliar servers.
* **Estimated serialized tokens != provider usage:** Counts measure canonical serialized JSON (`o200k_base` or `cl100k_base`), not provider billing or client-specific prompt projections.
* **Correctness != general semantic equivalence:** Assertions verify only the declared fixture contract.

## 11. Troubleshooting

| Symptom | Code / Exit | Cause & resolution |
| --- | --- | --- |
| `Cannot load tiktoken vocabulary` | `tokenizer` / `2` | Prefetch `o200k_base`/`cl100k_base` while online and set `TIKTOKEN_CACHE_DIR`. |
| `Active workload execution requires explicit --allow-calls` | `config` / `2` | Pass `--allow-calls` for live tool runs, or `--current` / `diff` for offline comparison. |
| `Snapshots differ in encoding` / `Workload baselines differ in fixture_fingerprint` | `incompatible` / `2` | Regenerate the baseline with matching tokenizer, fixture manifest, arguments, and assertions. |
| `Tool response exceeded max_response_bytes` | `response_limit` / `2` | Raise `workload.max_response_bytes` (up to `16 MiB`) if legitimate, or investigate server bloat. |
| `MCP discovery exceeded timeout_seconds` / `Workload operation exceeded configured timeout` | `timeout` / `2` | Check server startup/hangs, container image availability (`docker images`), or raise timeout. |
| `extract:missing_structured_content` / `extract:unmatched_line` | `correctness` / `1` | Server response format changed or adapter does not match tool output; inspect actual output. |
