# MCPBudget

**Catch MCP token regressions before they reach production.**

MCPBudget is an open-source CLI and regression testing framework for Model Context Protocol (MCP) servers that measures tool catalog and response token growth using local `tiktoken` estimates—with no LLM calls or API keys. Unlike schema-only token counters, it pairs token budgets with declarative correctness assertions so cheaper responses that drop or corrupt records fail CI.

[![PyPI version](https://img.shields.io/pypi/v/mcpbudget-cli.svg)](https://pypi.org/project/mcpbudget-cli/)
[![CI](https://github.com/jaguar41k/mcpbudget/actions/workflows/ci.yml/badge.svg)](https://github.com/jaguar41k/mcpbudget/actions/workflows/ci.yml)
[![Python versions](https://img.shields.io/pypi/pyversions/mcpbudget-cli.svg)](https://pypi.org/project/mcpbudget-cli/)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](https://github.com/jaguar41k/mcpbudget/blob/main/LICENSE)

```sh
pip install "mcpbudget-cli>=0.1.1"
```

*(Installs the `mcpbudget` CLI and Python package; requires Python 3.11+. You can also try it without installing via `uvx --from mcpbudget-cli==0.1.1 mcpbudget --version`. Note: `mcpbudget-cli` is unrelated to the `mcp-budget` package on PyPI.)*

[Quickstart](https://github.com/jaguar41k/mcpbudget#quickstart) · [Why Correctness Matters](https://github.com/jaguar41k/mcpbudget#why-correctness-aware-testing-matters) · [Real Benchmark](https://github.com/jaguar41k/mcpbudget#real-benchmark-results) · [CI Integration](https://github.com/jaguar41k/mcpbudget#ci-integration) · [Security](https://github.com/jaguar41k/mcpbudget#security-boundaries--limitations) · [Migration (0.1.0 → 0.1.1)](https://github.com/jaguar41k/mcpbudget/blob/main/docs/workload-migration.md) · [User Guide](https://github.com/jaguar41k/mcpbudget/blob/main/docs/guide.md) · [Contributing](https://github.com/jaguar41k/mcpbudget/blob/main/CONTRIBUTING.md)

> **Workload correctness warning for `0.1.0`:** Authentic `0.1.0` workload artifacts (`benchmark_version = 1`) can contain false `PASS` flags even with unchanged inputs. Upgrade to `0.1.1`, regenerate both baseline and current measurements, and invalidate CI caches. See the [migration guide and negative control](https://github.com/jaguar41k/mcpbudget/blob/main/docs/workload-migration.md).

> **Benchmark highlight:** On the official MCP Reference Filesystem Server (`v2.4.3`, 500-file fixture), a **local experimental** compact-JSON edit to `directory_tree` reduced estimated serialized responses from **27,027 to 14,026 tokens (-48.10%; -45.44% raw text)** while upstream's official `--read-only` flag cut catalog tokens from **4,343 to 2,713 (-37.53%)** with zero change to read responses. *(MCPBudget measures and verifies regressions; it does not automatically rewrite server traffic.)*

## See it in action

All three synthetic revisions below expose **byte-identical 106-token tool catalogs**, yet behave completely differently at runtime (actual CLI output from `mcpbudget benchmark -c workload.toml --allow-calls`):

```text
Synthetic search | o200k_base estimated tokens | identical catalogs (106 tokens)
Limit Revision  Rows   Bytes  Tokens   Change  Per row  Check
   10 baseline    10    1241     433   +0.00%     43.3  pass
   10 inflated    10    5551    1103 +154.73%    110.3  FAIL growth
   10 missing      9    1129     394   -9.01%        -  FAIL count, ids_or_order
  100 baseline   100   11323    3943   +0.00%    39.43  pass
  100 inflated   100   54423   10643 +169.92%   106.43  FAIL growth
  100 missing     99   11209    3904   -0.99%        -  FAIL count, ids_or_order
```

* **`baseline`** — returns all expected records within budget: **PASS** (exit `0`).
* **`inflated`** — preserves all records, but grows `+169.92%` (`3,943 -> 10,643` tokens at limit 100): **FAIL — budget** (exit `1`).
* **`missing`** — uses *fewer* tokens (`3,904`, `-0.99%`), but silently drops records (`99/100`): **FAIL — correctness** (exit `1`).

**Less context is only better when the required information is preserved.**

## Quickstart

### 1. Run the standalone demo (no repository clone required)

`mcpbudget-cli` bundles the local synthetic search fixture, so you can reproduce the output above in an empty directory in under 60 seconds:

```sh
pip install "mcpbudget-cli>=0.1.1"

cat <<'EOF' > workload.toml
version = 1
fixture = "synthetic-search-v1"
allow_tools = ["search"]
limits = [10, 100]
max_growth_tokens = 0
EOF

mcpbudget benchmark -c workload.toml --allow-calls
```

Run a single revision to observe CI exit codes (`--revision baseline` exits `0`; `--revision inflated` and `--revision missing` exit `1`).

### 2. Audit your own MCP server in 3 commands (discovery-only)

`inspect`, `snapshot`, `diff`, and `check` only enumerate `tools/list` and **never invoke any MCP tool**:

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

To review an existing workload before any connection, start with [`mcpbudget workload plan`](docs/workload-planning.md). To test parameterized response scaling with declarative correctness assertions against your own server, use `mcpbudget workload run|diff|check` (see the [User Guide](https://github.com/jaguar41k/mcpbudget/blob/main/docs/guide.md#4-toml-configuration) and [Workload Format 2 Contract](https://github.com/jaguar41k/mcpbudget/blob/main/docs/workload-contract.md)).

## Why correctness-aware testing matters

Schema-only token counters and naive size limits miss two common MCP regressions:

1. **Silent response bloat behind identical schemas:** A formatting, serialization, or field-projection change can double or triple response tokens while `tools/list` stays unchanged.
2. **Cheaper-but-broken responses:** Truncating pagination, dropping fields, or omitting records reduces token counts and passes naive ceilings while breaking downstream agents.

MCPBudget enforces both **token budgets** and **non-executable declarative assertions** (exact counts, required fields, duplicate detection, ordered/unordered IDs, exact records, nested tree parent/depth checks, and cross-page completeness) with deterministic `0 / 1 / 2` exit codes.

## Real benchmark results

We measured pinned upstream releases of the official MCP Reference Filesystem Server (`@modelcontextprotocol/server-filesystem` `2026.8.31`, `2.4.3`, and `2.4.3 --read-only`) alongside a **clearly labeled local experimental modification** (`experimental-2.4.3-compact-tree`, `synthetic = true`) in hardened `--network=none`, `--read-only`, non-root Docker containers across deterministic synthetic fixtures (`1–500` files, short & 52-char names, and 3-level nested trees; 35 scenario-size cells × 5 measured repetitions = 175 measured trials per revision). The original `v0.1.0` runner reported 35/35 successful cells with stable byte/token metrics; those historical format 1 flags alone cannot establish format 2 correctness (historical `v0.1.0` artifacts recorded metric stability, whereas `v0.1.1+` additionally verifies canonical serialized response-content digest stability in memory and re-verified identical byte, token, and record metrics across all 140 cells / 700 measured trials).

![MCPBudget Filesystem Server Benchmark](https://raw.githubusercontent.com/jaguar41k/mcpbudget/main/benchmarks/filesystem/chart.svg)

| Comparison (`Baseline -> Candidate`, `o200k_base` estimated serialized tokens) | Baseline | Candidate | Delta | Configured checks |
| --- | ---: | ---: | ---: | --- |
| **Local experimental compact JSON (`synthetic = true`, NOT upstream)** — `directory_tree@500` full `CallToolResult` | 27,027 | **14,026** | **-48.10%** (-13,001) | 35/35 cells |
| **Local experimental compact JSON (`synthetic = true`)** — `directory_tree@500` `structuredContent` view | 13,506 | 7,005 | -48.13% (-6,501) | 35/35 cells |
| **Local experimental compact JSON (`synthetic = true`)** — `directory_tree@500` raw `content[].text` view | 11,002 | 6,003 | **-45.44%** (-4,999) | 35/35 cells |
| **Official upstream `--read-only` mode** (`2.4.3` default -> `2.4.3 --read-only`, 16 -> 10 tools; 0% read-response change) | 4,343 | **2,713** | **-37.53%** (-1,630) | 35/35 cells |
| **Official upstream cross-revision catalog** (`2026.8.31` -> `2.4.3`, 14 -> 16 tools; +0 raw text tokens on reads) | 2,841 | 4,343 | +52.87% (+1,502) | 35/35 cells |
| **Equivalent flat 500-file listing** (`directory_tree` -> `list_directory`, upstream `2.4.3` full `CallToolResult`) | 27,027 | 9,021 | -66.62% (`3.00×` smaller) | 35/35 cells |

**Required methodological distinctions:**
* **Local experiment vs. upstream:** `experimental-2.4.3-compact-tree` is a local 1-line edit to upstream `2.4.3` (`JSON.stringify(treeData, null, 2)` -> `JSON.stringify(treeData)`), labeled `synthetic = true`. It is **not** an upstream release and **not** an automatic optimization performed by MCPBudget.
* **Representation & assertion boundaries:** Distinguish four separate quantities:
  1. *Measured response representation:* canonical compact SDK `CallToolResult` without `_meta` (`response_tokens`), alongside separate `text_tokens` (`content[].text`) and `structured_tokens` (`structuredContent`).
  2. *Representation checked by assertions:* only the channel targeted by `[scenarios.extract]` (plus any explicit `[[scenarios.checks]]` or opt-in `require_text_structured_equivalence = true`).
  3. *Unchecked representations:* any field or channel not targeted by configured assertions (for example, `structuredContent` is unchecked when using `text_lines` or `text_json` unless explicitly checked).
  4. *Actual model input:* unknown without host-level evidence; hosts differ in whether they forward text, structured content, or custom wrappers.
* **Estimated serialized tokens != provider billing:** Counts are deterministic local `tiktoken` estimates over canonical JSON, not provider billing usage or guaranteed cost savings. Workload budgets evaluate the nearest-rank median (`response_tokens_median`), not worst-case trials, and evaluate `max_tokens_per_useful_result` on unrounded rational ratios.
* **Configured assertions != general semantic equivalence:** Passing assertions establishes only that the configured counts, identifiers, types, file sizes, and parent-child relationships held on the tested fixture.
* **Privacy of workload JSON artifacts:** Workload JSON artifacts store configured `canonical_arguments` for contract verification even though raw server responses are omitted; use synthetic, non-sensitive arguments only.

Full provenance, raw JSON/CSV artifacts, methodology, and one-command Docker reproduction (`./benchmarks/filesystem/reproduce.sh`) live in [benchmarks/filesystem/](https://github.com/jaguar41k/mcpbudget/blob/main/benchmarks/filesystem/README.md).

## CI integration

Drop MCPBudget into GitHub Actions (full working example in [.github/workflows/context-budget.yml](https://github.com/jaguar41k/mcpbudget/blob/main/.github/workflows/context-budget.yml)):

```yaml
- name: Gate MCP catalog budget
  run: |
    mcpbudget check -c mcpbudget.toml --baseline baseline.json --json > context-report.json

- name: Preserve JSON report even on failure
  if: always()
  uses: actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9 # v7.0.2
  with:
    name: context-report
    path: context-report.json
    if-no-files-found: error
```

Exit codes: **`0`** pass · **`1`** correctness or token budget regression · **`2`** config, baseline incompatibility, timeout, response-size, or transport error. `--json` emits a single compact JSON document with no ANSI codes or leaked SDK logs.

## Security boundaries & limitations

* **Configured stdio commands execute with OS permissions.** Discovery (`inspect`, `snapshot`, `diff`, `check`) never invokes MCP tools, and active calls (`benchmark`, `workload run`, live `workload check`) require both `--allow-calls` and an explicit `allowed_tools` allowlist—but launching a stdio server still runs the configured program.
* **Untrusted servers require external isolation.** Run unfamiliar external MCP servers inside hardened containers (`--network=none --read-only --user=65534:65534 --cap-drop=ALL --security-opt=no-new-privileges --memory=256m --cpus=1 --pids-limit=64` with read-only synthetic fixtures).
* **Official MCP SDK pre-decode buffering (`mcp 2.3.0`):** `stdio_client` and `streamable_http` (`application/json`) buffer single messages before MCPBudget's post-decode size caps run. Limiting only the server container does not protect the host client process; apply OS/cgroup memory and runtime limits to **the MCPBudget client process itself** when testing untrusted servers.
* **Estimated serialized tokens are not provider usage.** See [SECURITY.md](https://github.com/jaguar41k/mcpbudget/blob/main/SECURITY.md) and the [Independent Security Audit](https://github.com/jaguar41k/mcpbudget/blob/main/docs/security-audit.md) for full threat-model details.

## Documentation & contributing

* **[Workload Migration Guide (0.1.0 → 0.1.1)](https://github.com/jaguar41k/mcpbudget/blob/main/docs/workload-migration.md)** & **[Workload Format 2 Contract](https://github.com/jaguar41k/mcpbudget/blob/main/docs/workload-contract.md)** — mandatory regeneration, cache invalidation, and negative controls
* **[User Guide & CLI Reference](https://github.com/jaguar41k/mcpbudget/blob/main/docs/guide.md)** — installation, CLI flags, TOML schemas, declarative assertions, baselines, and troubleshooting
* **[Filesystem Benchmark](https://github.com/jaguar41k/mcpbudget/blob/main/benchmarks/filesystem/README.md)** & **[Methodology](https://github.com/jaguar41k/mcpbudget/blob/main/benchmarks/filesystem/methodology.md)** — full data and Docker reproduction
* **[Contributing Guide](https://github.com/jaguar41k/mcpbudget/blob/main/CONTRIBUTING.md)** — local setup, contribution standards, and good places to start
* **[Architecture](https://github.com/jaguar41k/mcpbudget/blob/main/docs/architecture.md)** · **[Security Policy](https://github.com/jaguar41k/mcpbudget/blob/main/SECURITY.md)** · **[Security Audit](https://github.com/jaguar41k/mcpbudget/blob/main/docs/security-audit.md)** · **[Roadmap](https://github.com/jaguar41k/mcpbudget/blob/main/ROADMAP.md)** · **[Changelog](https://github.com/jaguar41k/mcpbudget/blob/main/CHANGELOG.md)** · **[Project Status](https://github.com/jaguar41k/mcpbudget/blob/main/PROJECT_STATUS.md)** · **[MIT License](https://github.com/jaguar41k/mcpbudget/blob/main/LICENSE)**
