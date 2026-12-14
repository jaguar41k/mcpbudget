# MCPBudget User Guide & Reference

Complete documentation for installing, configuring, running, and troubleshooting MCPBudget `0.1.0`.

## 1. Installation

Requires Python 3.11+. The PyPI distribution name is **`mcpbudget-cli`** (distinct from unrelated `mcp-budget`); installing it provides the **`mcpbudget`** CLI command and **`mcpbudget`** Python import namespace.

```sh
pip install mcpbudget-cli
mcpbudget --version
```

Or try it without installing into a local environment using [uv](https://docs.astral.sh/uv/):

```sh
uvx --from mcpbudget-cli mcpbudget --version
```

For reproducible lockfile installs from source (including the bundled `examples/` and `benchmarks/filesystem/` harness):

```sh
git clone https://github.com/jaguar41k/mcpbudget.git
cd mcpbudget
uv sync --locked
uv run --locked mcpbudget --version
```

### Offline tokenizer cache

`tiktoken` downloads public BPE vocabulary files on first use (outside MCP request timeouts). For offline or air-gapped CI, set `TIKTOKEN_CACHE_DIR` to a persistent directory and prefetch once while connected:

```sh
export TIKTOKEN_CACHE_DIR="$PWD/.tiktoken-cache"
python -c "import tiktoken; tiktoken.get_encoding('o200k_base'); tiktoken.get_encoding('cl100k_base')"
```

## 2. Quickstart

### Standalone 60-second demo (no repository clone required)

`mcpbudget-cli` bundles the local synthetic search server (`synthetic-search-v1`). In any empty directory:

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

Run individual revisions to check CI exit codes (`--revision baseline` exits `0`; `--revision inflated` fails budget with exit `1`; `--revision missing` fails correctness with exit `1`).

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

All commands share a strict exit-code contract:
* **`0`**: success, or all correctness assertions and configured budgets passed.
* **`1`**: correctness failure or token budget policy violation.
* **`2`**: CLI usage error, invalid configuration, incompatible baseline/snapshot, unsupported response format, timeout, response-size cap, or transport failure.

`--json` emits a single compact JSON line on stdout with zero ANSI escape sequences and suppresses SDK logs and child stderr.

| Command | Mode | Key flags |
| --- | --- | --- |
| `mcpbudget --version` (`-V`) | Local | Prints installed package version and exits `0`. |
| `mcpbudget inspect` | Discovery only | `-c PATH`, `--json` |
| `mcpbudget snapshot` | Discovery only | `-c PATH`, `-o PATH`, `--include-definitions` (file only, omitted from `--json` stdout), `--json` |
| `mcpbudget diff` | Offline | `BASELINE CURRENT`, `--json` |
| `mcpbudget check` | Live discovery or offline (`--current`) | `-c PATH`, `--baseline PATH`, `--current PATH`, `--json` |
| `mcpbudget benchmark` | Bundled local synthetic server | `-c PATH`, `--allow-calls` (required), `--revision baseline\|inflated\|missing`, `--csv PATH`, `--json` |
| `mcpbudget workload run` | Configured MCP server | `-c PATH`, `--allow-calls` (required), `-o PATH`, `--csv PATH`, `--omit-timing`, `--json` |
| `mcpbudget workload diff` | Offline | `BASELINE CURRENT`, `--json` |
| `mcpbudget workload check` | Live (`--allow-calls`) or offline (`--current`) | `-c PATH`, `--baseline PATH`, `--current PATH`, `--allow-calls`, `-o PATH`, `--csv PATH`, `--omit-timing`, `--json` |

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

### Generalized workload configuration (`workload run`, `workload check`)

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

## 5. Declarative assertions & extraction adapters

MCPBudget never evaluates Python expressions, shell strings, or arbitrary user regexes:

| Adapter | Input source | Supported options |
| --- | --- | --- |
| `structured_json` | `CallToolResult.structured_content` | `path` (list of nested object keys; empty for root array), `flatten_children`, `name_field` |
| `text_json` | Concatenated `TextContent` blocks parsed as strict JSON | `path`, `flatten_children` (flattens recursive trees adding `path`, `parent`, `depth`), `name_field` |
| `text_lines` | Lines of `TextContent` blocks | `prefix_tags` (maps prefix -> `type`), `ignore_prefixes`, `ignore_blank`, `stop_at_blank`, `trailing_size` (parses right-aligned size suffix into `size_text`) |

Assertion fields under `[scenarios.assert]`:
* `count_equals_size`, `expected_count`: exact record count (`"count"`).
* `required_fields`: non-null presence on every record (`"missing_fields"`).
* `id_field`, `unique_ids`: duplicate detection (`"duplicates"`).
* `expected_ids`, `ordered`: exact sequence when `ordered = true` (`"ids_or_order"`) or exact multiset when `ordered = false` (`"missing_or_extra_ids"`).
* `expected_values`: constant field values across all records (`"expected_values"`).
* `exact_records`: per-record exact field matching, ordered or keyed by `id_field` (`"exact_records"`).
* `manifest_key`: resolves `manifest["scenarios"][manifest_key][str(size)]` for `expected_count`, `expected_ids`, `exact_records`, and `expected_total_ids`.
* `cross_page_unique`, `expected_total_ids`: validates zero duplicate IDs across pages (`"cross_page_duplicates"`) and full union completeness (`"cross_page_completeness"`).

## 6. Baselines & compatibility validation

* **Catalog snapshots (`snapshot_version = 1`):** Compare compatible snapshots on `server_id`, `fixture_id`, `protocol_version`, `transport`, `tokenizer`, `encoding`, `serialization`, `measurement`, `sdk_version`, and differing non-null `server_name`. Equal-token schema edits are detected via per-tool `sha256` digests (`status = "changed"`).
* **Workload baselines (`benchmark_version = 1`):** Validate compatibility across `benchmark_version`, `server_id`, `fixture_id`, `fixture_fingerprint`, `transport`, `tokenizer`, `encoding`, `serialization`, `measurement`, and per-scenario `name`, `tool`, `sizes`, `canonical_arguments`, `extract_fingerprint`, and `assert_fingerprint`. Server `server_version` and `revision` may differ across cross-revision checks. Volatile `timing` data is ignored during comparison and can be stripped with `--omit-timing`.

## 7. Regression policies

* **Catalog budgets:** `total_schema_tokens`, `tool_tokens`, `max_growth_tokens`, `max_growth_percent`, `allow_additions`, `allow_removals`, and `[budgets.tools.<name>]` overrides. Positive growth from a zero baseline has `percent = null` and violates any finite `max_growth_percent`. Unmatched tool overrides fail with exit `2`.
* **Workload budgets:** `max_response_tokens`, `max_growth_tokens`, `max_growth_percent`, and `max_tokens_per_useful_result` (optional per-scenario `[scenarios.budgets]` overrides). Every failure explicitly separates `failure_reasons` into `"correctness"` and/or `"budget"`; a cheaper response that drops or duplicates required records always fails with exit `1`.

## 8. GitHub Actions integration

See [.github/workflows/context-budget.yml](../.github/workflows/context-budget.yml) and [.github/workflows/ci.yml](../.github/workflows/ci.yml):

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
