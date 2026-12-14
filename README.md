# MCPBudget

**Reducing context consumption is only an improvement if the required information is preserved.**

MCPBudget is an open-source CLI and regression testing framework for Model Context Protocol (MCP) servers. It audits tool definition footprints, runs parameterized workloads against explicitly configured MCP servers, validates declarative record completeness and correctness assertions, and gates CI regressions using local `tiktoken` estimates — with no LLM calls or paid APIs.

![MCPBudget Filesystem Server Benchmark](https://raw.githubusercontent.com/jaguar41k/mcpbudget/main/benchmarks/filesystem/chart.svg)

> **Workload correctness warning for 0.1.0**
>
> Authentic old results can contain false PASS flags even with unchanged inputs.
> Regenerate both sides with 0.1.1 and invalidate CI caches. See
> [migration and negative control](https://github.com/jaguar41k/mcpbudget/blob/main/docs/workload-migration.md).

## Why correctness-aware context testing?

Catalog-only token counters miss two real MCP failure modes:

1. **Response bloat behind identical schemas:** A formatting or projection change can multiply per-record tokens while `tools/list` stays byte-identical.
2. **Cheaper-but-incomplete responses:** Silently dropping records or truncating pagination reduces token count and passes naive size ceilings while breaking callers.

MCPBudget enforces **both** token budgets and explicit declarative correctness assertions (`count`, `required_fields`, `duplicates`, ordered/unordered `expected_ids`, `exact_records`, nested tree `path`/`parent`/`depth`, and cross-page completeness) with clean `0 / 1 / 2` CI exit codes.

## Installation & Quickstart (under 5 minutes)

Requires Python 3.11+. The PyPI distribution name is **`mcpbudget-cli`** (distinct from unrelated `mcp-budget`); it installs the **`mcpbudget`** CLI command and **`mcpbudget`** Python package.

```sh
# After the verified replacement is published
python -m pip install "mcpbudget-cli==0.1.1"
mcpbudget --version
```

Or run the bundled examples and benchmark harness directly from source with [uv](https://docs.astral.sh/uv/):

```sh
git clone https://github.com/jaguar41k/mcpbudget.git
cd mcpbudget
uv sync --locked

# 1. Discovery-only catalog inspection and budget check (never calls tools)
uv run --locked mcpbudget inspect -c examples/demo.toml
uv run --locked mcpbudget check -c examples/demo.toml --baseline examples/baseline.json --json

# 2. Bundled synthetic scaling experiment (identical 106-token catalogs, 3 revisions)
uv run --locked mcpbudget benchmark -c examples/workload.toml --allow-calls --revision baseline   # exit 0
uv run --locked mcpbudget benchmark -c examples/workload.toml --allow-calls --revision inflated   # exit 1 (budget)
uv run --locked mcpbudget benchmark -c examples/workload.toml --allow-calls --revision missing    # exit 1 (correctness)
```

For arbitrary explicitly configured MCP servers, use `mcpbudget workload`:

```sh
# Measure and save a versioned baseline (requires explicit --allow-calls + allowed_tools)
uv run --locked mcpbudget workload run -c workload.toml --allow-calls -o baseline.json --csv results.csv

# Compare two runs offline (ignores volatile timing, enforces strict fixture/assertion compatibility)
uv run --locked mcpbudget workload diff baseline.json current.json

# Gate a candidate revision in CI (exit 0 pass, 1 correctness/budget regression, 2 error)
uv run --locked mcpbudget workload check -c workload.toml --baseline baseline.json --allow-calls --json
```

## Enforce budgets in CI

From [.github/workflows/context-budget.yml](https://github.com/jaguar41k/mcpbudget/blob/main/.github/workflows/context-budget.yml):

```yaml
- name: Compare catalog with reviewed baseline
  run: |
    uv run --locked --no-dev mcpbudget check -c examples/demo.toml \
      --baseline examples/baseline.json --json > context-report.json
- name: Preserve JSON report even on failure
  if: always()
  uses: actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9 # v7.0.2
  with:
    name: context-report
    path: context-report.json
    if-no-files-found: error
```

Exit codes: `0` pass, `1` correctness or budget regression, `2` configuration, compatibility, timeout, response-size, or operational error. `--json` prints a single compact JSON document with no ANSI codes or leaked SDK logs.

## Verified benchmark results

### 1. Real-world isolated benchmark: MCP Reference Filesystem Server

We measured pinned upstream releases of `@modelcontextprotocol/server-filesystem` (`2026.8.31`, `2.4.3`, and `2.4.3 --read-only`) plus a clearly labeled local experimental modification (`experimental-2.4.3-compact-tree`, `synthetic = true`) inside hardened `--network=none`, `--read-only`, non-root Docker containers on deterministic read-only synthetic fixtures (`1–500` files, short & 52-char filenames, and 3-level nested trees; 35 scenario-size cells × 5 measured repetitions = 175 measured trials per revision). The original runner reported 35/35 successful cells with stable byte/token metrics. These historical flags cannot establish format 2 correctness (historical `v0.1.0` artifacts recorded metric stability; `v0.1.1+` additionally verifies canonical serialized response-content digest stability in memory).

Full data, provenance, methodology, and one-command Docker reproduction (`./benchmarks/filesystem/reproduce.sh`) live in [benchmarks/filesystem/](https://github.com/jaguar41k/mcpbudget/blob/main/benchmarks/filesystem/README.md).

| Finding (500-file fixture unless noted, `o200k_base` estimated serialized tokens) | Upstream `2.4.3` | Comparison target | Delta | Assertions |
| --- | ---: | ---: | ---: | --- |
| **Upstream `--read-only` catalog reduction** (16 -> 10 tools) | 4,343 tok | 2,713 tok (`2.4.3 --read-only`) | **-37.53%** (-1,630) | 35/35 pass |
| **Upstream cross-revision catalog** (`2026.8.31` -> `2.4.3`, 14 -> 16 tools) | 4,343 tok | 2,841 tok (`2026.8.31`) | +52.87% (+1,502) | 35/35 pass |
| **Upstream `directory_tree` vs `list_directory`** (flat 500, full `CallToolResult`) | 27,027 tok | 9,021 tok (`list_directory`) | 3.00× (`2.45×` text) | 35/35 pass |
| **Local experimental compact-tree (`synthetic = true`, NOT upstream)** — full `CallToolResult` | 27,027 tok | **14,026 tok** | **-48.10%** (-13,001) | 35/35 pass |
| **Local experimental compact-tree (`synthetic = true`)** — `structuredContent` view only | 13,506 tok | 7,005 tok | -48.13% (-6,501) | 35/35 pass |
| **Local experimental compact-tree (`synthetic = true`)** — raw `content[].text` view only | 11,002 tok | 6,003 tok | -45.44% (-4,999) | 35/35 pass |

**Important distinctions:**
* **Upstream vs. experimental:** `2026.8.31`, `2.4.3`, and `2.4.3 --read-only` are unmodified upstream releases (`synthetic = false`). `experimental-2.4.3-compact-tree` is a local 1-line indentation change (`JSON.stringify(treeData, null, 2)` -> `JSON.stringify(treeData)`), labeled `synthetic = true` and never attributed to upstream maintainers.
* **Representation & assertion boundaries:** Distinguish four separate quantities:
  1. *Measured response representation:* canonical compact SDK `CallToolResult` without `_meta` (`response_tokens`), alongside separate `text_tokens` (`content[].text`) and `structured_tokens` (`structuredContent`).
  2. *Representation checked by assertions:* only the channel targeted by `[scenarios.extract]` (plus any explicit `[[scenarios.checks]]` or opt-in `require_text_structured_equivalence = true`).
  3. *Unchecked representations:* any field or channel not targeted by configured assertions (for example, `structuredContent` is unchecked when using `text_lines` or `text_json` unless explicitly checked).
  4. *Actual model input:* unknown without host-level evidence; hosts differ in whether they forward text, structured content, or custom wrappers.
* **Estimated tokens vs. provider usage:** Token counts are local `tiktoken` estimates over canonical compact JSON, not provider billing usage or guaranteed cost savings. Workload budgets evaluate the nearest-rank median (`response_tokens_median`), not worst-case trials, and evaluate `max_tokens_per_useful_result` on unrounded rational ratios.
* **Configured assertions != general semantic equivalence:** Passing assertions establishes only that the configured counts, identifiers, types, file sizes, and parent-child relationships held on the tested fixture.
* **Privacy of workload JSON artifacts:** Workload JSON artifacts store configured `canonical_arguments` for contract verification even though raw server responses are omitted; use synthetic, non-sensitive arguments only.

### 2. Synthetic regression experiment (`examples/workload.toml`)

All three bundled synthetic search revisions expose identical **106-token** catalogs (`o200k_base`). At `limit = 100` (explicitly labeled synthetic data in [examples/workload-results.json](https://github.com/jaguar41k/mcpbudget/blob/main/examples/workload-results.json) & [workload-results.csv](https://github.com/jaguar41k/mcpbudget/blob/main/examples/workload-results.csv)):

| Revision | Catalog tokens | Response tokens | Returned records | Tokens / useful result | Outcome |
| --- | ---: | ---: | ---: | ---: | --- |
| `baseline` | 106 | 3,943 | 100 | 39.43 | Pass (exit `0`) |
| `inflated` | 106 | 10,643 (+169.92%) | 100 | 106.43 | Fail `budget` (exit `1`) |
| `missing` | 106 | 3,904 (-0.99%) | 99 | n/a | Fail `correctness` (exit `1`) |

## Security boundaries

* `inspect`, `snapshot`, `diff`, and `check` are discovery-only and never invoke discovered tools.
* Active tool calls (`benchmark`, `workload run`, live `workload check`) require both `--allow-calls` and an explicit `allowed_tools` allowlist.
* **MCPBudget does not safely execute arbitrary untrusted MCP servers without external isolation.** Because the official MCP Python SDK (`mcp 2.3.0`) buffers stdio lines and `application/json` HTTP bodies before MCPBudget's byte limits run, post-decode size checks do not prevent pre-decode memory exhaustion in the MCPBudget client process. Run external MCP servers in restricted containers (`--network=none --read-only --user=65534:65534 --cap-drop=ALL --security-opt=no-new-privileges --memory=256m --cpus=1 --pids-limit=64` with read-only synthetic fixtures) **and** apply OS/container memory and runtime limits to the MCPBudget client process itself when evaluating unfamiliar servers. See [SECURITY.md](https://github.com/jaguar41k/mcpbudget/blob/main/SECURITY.md).

## Documentation

* [User Guide & Reference](https://github.com/jaguar41k/mcpbudget/blob/main/docs/guide.md) — installation, CLI, TOML schema, assertions, baselines, CI, troubleshooting
* [Filesystem Server Benchmark](https://github.com/jaguar41k/mcpbudget/blob/main/benchmarks/filesystem/README.md) & [Methodology](https://github.com/jaguar41k/mcpbudget/blob/main/benchmarks/filesystem/methodology.md)
* [Architecture Decisions](https://github.com/jaguar41k/mcpbudget/blob/main/docs/architecture.md) · [Security Policy](https://github.com/jaguar41k/mcpbudget/blob/main/SECURITY.md) · [Security Audit](https://github.com/jaguar41k/mcpbudget/blob/main/docs/security-audit.md) · [Contributing](https://github.com/jaguar41k/mcpbudget/blob/main/CONTRIBUTING.md) · [Roadmap](https://github.com/jaguar41k/mcpbudget/blob/main/ROADMAP.md) · [Changelog](https://github.com/jaguar41k/mcpbudget/blob/main/CHANGELOG.md) · [Project Status](https://github.com/jaguar41k/mcpbudget/blob/main/PROJECT_STATUS.md) · [MIT License](https://github.com/jaguar41k/mcpbudget/blob/main/LICENSE)
