# MCP Reference Filesystem Server — Correctness-Aware Response Scaling Benchmark

> **Historical measurements.** The committed JSON, CSV and chart were produced
> under format 1. Their old correctness flags cannot support a format 2 gate.
> [Regenerate both sides](../../docs/workload-migration.md) before reuse.
> The runner writes each new measurement into its own run-v2 directory.

Real-world validation of MCPBudget against pinned upstream releases of the official MCP Reference Filesystem Server (`@modelcontextprotocol/server-filesystem` from [`modelcontextprotocol/servers`](https://github.com/modelcontextprotocol/servers), `src/filesystem`), executed inside hardened non-root Docker containers with network disabled and read-only synthetic fixtures.

![MCPBudget Filesystem Server Benchmark](chart.svg)

> **Upstream vs. experimental separation:** Results for `2026.8.31`, `2.4.3`, and `2.4.3 --read-only` measure unmodified upstream npm releases (`synthetic = false`). `experimental-2.4.3-compact-tree` is a clearly labeled local experimental modification (`synthetic = true`) and is **not** an upstream release or defect attribution.

## Provenance & pinned versions

| Component | Version / Digest |
| --- | --- |
| Upstream repository | `https://github.com/modelcontextprotocol/servers` (`src/filesystem`) |
| Upstream release A (baseline) | `@modelcontextprotocol/server-filesystem@2026.8.31` (git `a40bc270fb5ece62673f8a1196f57116d885c5eb`, `@modelcontextprotocol/sdk@1.32.2`, protocol `2025-11-25`, npm integrity `sha512-kKaFkyAh6oipvc9+EAbJ552JafnMnOq5nzmzWkp1jJdBhTAAGpmIpWihUG1+rfNhmEFM98gUZDdCHCDD4v6a7Q==`) |
| Upstream release B (current) | `@modelcontextprotocol/server-filesystem@2.4.3` (`@modelcontextprotocol/server@2.5.0`, protocol `2026-07-28`, npm integrity `sha512-g+5xMPY87CCmzLOiWkv5bL9P7cNLGrO51NErCtEGge7R4tsTqOlIWYUcYXV1SxfDdYpTLtqL2+SiWdrZXHlkVQ==`, SLSA v1 provenance) |
| Local experimental variant | `mcpbudget-fs-experimental:2.4.3-compact-tree` (local patch to `2.4.3`: `JSON.stringify(treeData, null, 2)` -> `JSON.stringify(treeData)`) |
| Container base image | `node:22-alpine` (`node@sha256:2dcba0c1231f6aeb65339ab6c76a46f4c1e5f697de5a48243abdcbf50edbc498`, Node.js `v22.24.0`, Alpine `linux/aarch64`) |
| Upstream license | Transitional MIT / Apache-2.0 (`LICENSE` in package tarball) |
| Fixture manifest | `filesystem-v1`, SHA-256 `f859adf095be9cfe46b17a4dc77117262e30814bc1d706b6affbd355e8cf21f1` |
| Tokenizer | `tiktoken/0.14.0` (`o200k_base`, ordinary encoding) |
| MCPBudget client | `0.1.0` (`mcp 2.3.0`, Python `3.12.16`, macOS arm64 + Docker `29.8.2` via OrbStack) |

## Isolation controls

Every server run executes inside an ephemeral Docker container with:

* `--rm -i` (stdio transport only)
* `--network=none` (all network access disabled at runtime)
* `--read-only` (immutable root filesystem)
* `--user=65534:65534` (unprivileged `nobody` user)
* `--cap-drop=ALL --security-opt=no-new-privileges`
* `--memory=256m --memory-swap=256m --cpus=1 --pids-limit=64`
* `--mount type=volume,src=mcpbudget-fs-fixtures,dst=/fixtures,readonly` (only generated synthetic ASCII files; zero host filesystem bind mounts, no home directory, no SSH keys, no credentials, no Docker socket)
* Build uses `npm install --no-save --ignore-scripts --no-audit --no-fund` so no lifecycle scripts execute.
* MCPBudget allowlist permits only `list_directory`, `list_directory_with_sizes`, and `directory_tree`.

## Summary of measured results (`o200k_base` estimated serialized tokens)

All 35 scenario-size cells (`5` measured repetitions after `1` warmup run = `175` measured trials per revision) passed **all configured correctness assertions** on the extracted text channel with identical byte/token metrics across repeated trials (historical `v0.1.0` artifacts recorded metric stability; `v0.1.1+` additionally verifies canonical serialized content-digest stability in memory). Note that `structuredContent` was measured separately (`structured_tokens`) and was not independently asserted in this `v0.1.0` fixture contract.

### 1. Scaling & representation views on upstream `2.4.3`

Because upstream populates both `content[0].text` and `structuredContent: { content }`, all three client views are reported separately. Not every AI client forwards the complete serialized `CallToolResult` to an LLM.

| Scenario | Size (valid records) | Complete `CallToolResult` (`response_tokens`) | Raw `content[].text` (`text_tokens`) | `structuredContent` (`structured_tokens`) | Wire bytes | Wire tok / record |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `list_directory_flat` | 1 (1) | 39 | 7 | 11 | 136 | 39.00 |
| `list_directory_flat` | 10 (10) | 201 | 89 | 93 | 514 | 20.10 |
| `list_directory_flat` | 100 (100) | 1,821 | 899 | 903 | 4,294 | 18.21 |
| `list_directory_flat` | 500 (500) | **9,021** | **4,499** | **4,503** | 21,094 | **18.04** |
| `list_dir_sizes_flat` | 100 (100) | 2,961 | 1,468 | 1,473 | 10,216 | 29.61 |
| `list_dir_sizes_flat` | 500 (500) | **14,561** | **7,268** | **7,273** | 50,216 | **29.12** |
| `directory_tree_flat` | 100 (100) | 5,427 | 2,202 | 2,706 | 13,704 | 54.27 |
| `directory_tree_flat` | 500 (500) | **27,027** | **11,002** | **13,506** | 68,104 | **54.05** |
| `list_directory_long` (52-char names) | 100 (100) | **3,421** | 1,699 | 1,703 | 12,094 | **34.21** |
| `list_dir_sizes_long` (52-char names) | 100 (100) | **4,561** | 2,268 | 2,273 | 14,416 | **45.61** |
| `directory_tree_nested` (15 dirs + 100 files) | 100 (115 nodes) | **6,477** | 2,607 | 3,231 | 23,654 | **56.32** |

### 2. Cross-revision & configuration comparisons

| Comparison | Catalog tokens (delta) | Response behavior across all 35 cells | Assertions |
| --- | --- | --- | --- |
| Upstream `2026.8.31` -> Upstream `2.4.3` | `2,841` -> `4,343` (**+1,502 / +52.87%**, 14 -> 16 tools) | Exact **+0** raw `text_tokens`; constant **+24 B (+5 tokens)** wire envelope from protocol `2026-07-28` `"resultType":"complete"` | 35/35 pass |
| Upstream `2.4.3` -> Upstream `2.4.3 --read-only` | `4,343` -> `2,713` (**-1,630 / -37.53%**, 16 -> 10 tools) | **0** delta (`+0.00%`) on every response cell | 35/35 pass |
| Upstream `2.4.3` -> Local experimental `compact-tree` (`synthetic=true`) | `4,343` -> `4,343` (`+0`) | `directory_tree_flat@500`: `27,027` -> **`14,026`** (**-48.10%** full, **-48.13%** structured, **-45.44%** text); `nested@100`: `6,477` -> **`3,285`** (**-49.28%** full); `list_directory*`: `0.00%` | 35/35 pass |

## Key engineering insights

1. **Dual-representation overhead depends on client forwarding:** Both `2026.8.31` and `2.4.3` return full output inside `content[0].text` and repeat it inside `structuredContent: { content }`. For `directory_tree@500`, raw text is `11,002` tokens, JSON-escaped `structuredContent` is `13,506` tokens (`+22.8%`), and the complete serialized `CallToolResult` is `27,027` tokens (`2.46×` raw text).
2. **Equivalent flat listing efficiency:** On `flat-500` where `list_directory` and `directory_tree` expose the same filenames and file/directory classification, `directory_tree` consumes **3.00×** more serialized `CallToolResult` tokens (`27,027` vs `9,021`) and **2.45×** more raw text tokens (`11,002` vs `4,499`).
3. **Metadata & filename-length scaling:** `list_directory_with_sizes` adds `+11.08` serialized wire tokens/file (`+61.4%`) on 12-char names (`flat-500`) and `+11.40` wire tokens/file (`+33.3%`) on 52-char names (`long-100`). Lengthening filenames from 12 to 52 chars raises `list_directory` cost by `+87.9%` (`18.21` -> `34.21` wire tokens/file).
4. **Upstream `2026.8.31` -> `2.4.3` is response-stable & `--read-only` cuts catalog overhead:** Upstream per-record output text did not regress (`+0` `text_tokens`), while catalog size grew `+52.87%` (`14 -> 16` tools) and enabling `--read-only` cuts catalog tokens by **-37.53%** (`-1,630` tokens) with identical read results.
5. **Pretty-printing cost in `directory_tree` (local experimental variant):** Compacting `JSON.stringify(treeData, null, 2)` to `JSON.stringify(treeData)` cuts `directory_tree` local serialized token estimates by **45.4%–52.7%** across all tested client views and tree shapes while passing all configured tree assertions on the extracted JSON text. Actual model billing impact depends on which view the MCP host forwards and is not measured here.

## Reproduce from scratch

Requires Python 3.11+, `uv`, and a running Docker daemon. Put the Python
environment intended for subprocesses on `PATH`. The current runner creates
separate v2 outputs; the historic v1 results below the same repository are
not acceptance evidence for these checks:

```sh
./benchmarks/filesystem/reproduce.sh
```

See [methodology.md](methodology.md) for measurement definitions, assertion boundaries, percentile formulas, and limitations.
