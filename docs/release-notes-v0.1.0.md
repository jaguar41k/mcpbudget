# MCPBudget v0.1.0

MCPBudget is an open-source CLI and regression testing framework for measuring Model Context Protocol (MCP) tool definitions and parameterized tool responses alongside declarative correctness assertions — using local `tiktoken` estimates with no LLM calls or paid APIs.

**Core principle:** Reducing context consumption is only an improvement if the required information is preserved.

## Highlights

* **Discovery-only catalog inspection & regression gates (`inspect`, `snapshot`, `diff`, `check`):**
  * Connects via the official MCP Python SDK (`mcp 2.3.0`) over stdio or Streamable HTTP without invoking any discovered tool.
  * Deterministic v1 catalog snapshots with SHA-256 definition fingerprints (catching equal-token schema changes), privacy-preserving defaults (raw definitions omitted unless `--include-definitions` is passed to file output), atomic writes, and strict baseline compatibility checks.
  * Catalog and per-tool policies (`total_schema_tokens`, `tool_tokens`, `max_growth_tokens`, exact rational `max_growth_percent`, `allow_additions`, `allow_removals`, zero-baseline handling) with clean `0 / 1 / 2` exit codes and `--json` output.
* **Generalized correctness-aware workload engine (`workload run`, `workload diff`, `workload check`):**
  * Executes parameterized scenarios across explicitly allowlisted tools (`--allow-calls` + `workload.allowed_tools` required) with deterministic local manifests (`fixture_fingerprint`), repeated trials, warmups, separated monotonic timing (`startup_ms`, `discovery_ms`, `round_trip_ms`, `tokenization_ms`), nearest-rank percentiles, and JSON/CSV export.
  * Non-executable declarative extraction adapters (`structured_json`, `text_json` with iterative tree flattening, `text_lines`) and assertions (exact count, required fields, duplicate detection, ordered/unordered IDs, exact records, cross-page uniqueness & completeness).
  * Distinguishes `correctness` failures from `budget` violations so cheaper-but-incomplete responses fail CI.
* **First isolated real-world benchmark (`benchmarks/filesystem/`):**
  * Validated pinned upstream `@modelcontextprotocol/server-filesystem` (`2026.8.31`, `2.4.3`, and `2.4.3 --read-only`) in hardened `--network=none`, `--read-only`, non-root Docker containers across `1–500` files, 52-char filenames, and 3-level nested trees (35/35 assertions passed across 5 measured trials per cell).
  * Measured upstream catalog growth (`+52.87%` from `2026.8.31` -> `2.4.3`), `-37.53%` catalog reduction with upstream `--read-only`, dual `content` + `structuredContent` wire duplication (`2.46×` raw text on `directory_tree@500`), and a clearly labeled local experimental compact-tree variant (`synthetic = true`, **not** upstream) cutting `directory_tree@500` serialized `CallToolResult` tokens from `27,027` to `14,026` (`-48.10%`; raw text `-45.44%`) while passing all configured tree assertions.
* **Independent pre-release security audit & hardening ([docs/security-audit.md](https://github.com/jaguar41k/mcpbudget/blob/main/docs/security-audit.md)):**
  * Remediated 3 Medium and 4 Low/hardening findings (`fixture_manifest` path-traversal & symlink confinement, `WorkloadBaseline` `Identifier` enforcement blocking ANSI/OSC/CI log injection, `1 MiB` bounded TOML loading, CSV formula-injection neutralization, digest-pinned Docker base image in the benchmark harness, URL/size bounds + `-o`/`--csv` collision guard) with 9 dedicated security regression tests.
  * Local verification across Python `3.11`–`3.14`: `157` passing tests, Ruff lint/format clean, strict mypy clean, `bandit` (`0` High / `0` Medium / `0` Low), `pip-audit` against OSV & PyPI (`0` known vulnerabilities across 55 locked packages), and `gitleaks` (`0` leaks).

## Installation

Requires Python 3.11+. The PyPI distribution name is **`mcpbudget-cli`** (distinct from unrelated `mcp-budget`); it installs the **`mcpbudget`** CLI command and **`mcpbudget`** Python package.

```sh
# Install from PyPI (once published)
python -m pip install mcpbudget-cli
mcpbudget --version
```

Or install directly from the wheel (`mcpbudget_cli-0.1.0-py3-none-any.whl`) or source distribution (`mcpbudget_cli-0.1.0.tar.gz`) attached to this GitHub release into a fresh virtual environment:

```sh
python -m venv .venv
source .venv/bin/activate   # Windows PowerShell: .venv\Scripts\Activate.ps1
python -m pip install mcpbudget_cli-0.1.0-py3-none-any.whl
mcpbudget --version
```

Or run the bundled examples and benchmark suite from source with [uv](https://docs.astral.sh/uv/):

```sh
git clone https://github.com/jaguar41k/mcpbudget.git
cd mcpbudget
uv sync --locked
uv run --locked mcpbudget --version
```

## Important caveats & security boundaries

* **Estimated serialized tokens != provider billing:** Token counts are deterministic local `tiktoken` estimates (`o200k_base` / `cl100k_base`) over canonical compact JSON, not provider billing figures or guaranteed cost savings.
* **Client forwarding views differ:** Different MCP hosts forward different subsets (`content[].text`, `structuredContent`, or complete `CallToolResult`); MCPBudget reports all three views separately.
* **Configured assertions != general semantic equivalence:** Passing assertions verifies only the declared fixture contract.
* **Pre-decode SDK buffering (`mcp 2.3.0`):** `stdio_client` and `streamable_http` (`application/json`) buffer single messages before MCPBudget's post-decode byte limits run. For unfamiliar or untrusted MCP servers, isolate the external server inside a hardened `--network=none`, `--read-only`, non-root container **and** apply OS/cgroup memory and runtime limits to **the MCPBudget client process itself** (see [SECURITY.md](https://github.com/jaguar41k/mcpbudget/blob/main/SECURITY.md)).

## Full changelog & documentation

* [User Guide & Reference](https://github.com/jaguar41k/mcpbudget/blob/main/docs/guide.md)
* [Filesystem Server Benchmark & Reproduction](https://github.com/jaguar41k/mcpbudget/blob/main/benchmarks/filesystem/README.md)
* [Security Policy](https://github.com/jaguar41k/mcpbudget/blob/main/SECURITY.md) & [Security Audit](https://github.com/jaguar41k/mcpbudget/blob/main/docs/security-audit.md)
* [Changelog](https://github.com/jaguar41k/mcpbudget/blob/main/CHANGELOG.md)
