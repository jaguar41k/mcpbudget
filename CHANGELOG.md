# Changelog

## 0.1.0 — Release preparation (untagged locally)

### M4 release engineering & documentation
* Prepared `0.1.0` package metadata (PEP 621 keywords/classifiers, PEP 639 MIT license metadata, expanded sdist `source-include`) and added `mcpbudget --version` / `-V`.
* Expanded cross-platform GitHub Actions CI ([.github/workflows/ci.yml](.github/workflows/ci.yml)) across Ubuntu, macOS, and Windows (Python 3.11–3.14), adding clean-environment wheel & sdist installation smoke tests and SHA-256-pinned Gitleaks secret scanning.
* Added GitHub issue templates, PR template, updated [SECURITY.md](SECURITY.md) with GitHub Private Vulnerability Reporting process, complete [docs/guide.md](docs/guide.md), [docs/launch.md](docs/launch.md), and data-generated SVG benchmark chart ([benchmarks/filesystem/chart.svg](benchmarks/filesystem/chart.svg)).
* Sanitized local personal paths from tracked documentation and clarified dual-representation client forwarding caveats in [benchmarks/filesystem/methodology.md](benchmarks/filesystem/methodology.md).

### M3 generalized workload engine & first real-world validation
* Added declarative response extraction and correctness assertion engine (`src/mcpbudget/assertions.py`) supporting `structured_json`, `text_json` (with recursive tree flattening), and `text_lines` (with prefix tags and trailing size parsing), ordered/unordered exact record checks, duplicate detection, and cross-page uniqueness/completeness without code execution.
* Added generalized workload configuration, execution, repeated-trial statistics, separated monotonic timing (`startup_ms`, `discovery_ms`, `round_trip_ms`, `tokenization_ms`), nearest-rank percentiles, versioned workload baselines (`benchmark_version = 1`), strict cross-revision compatibility checks, and CSV export (`src/mcpbudget/suite.py`).
* Added `mcpbudget workload run`, `mcpbudget workload diff`, and `mcpbudget workload check` CLI commands preserving `0 / 1 / 2` exit codes and explicit `--allow-calls` + `allowed_tools` gating.
* Added isolated real-world benchmark harness and verified results for pinned upstream `@modelcontextprotocol/server-filesystem` (`2026.8.31`, `2.4.3`, and `2.4.3 --read-only`) plus a clearly labeled local experimental compact-tree variant in `benchmarks/filesystem/`.

### M2 & M3 synthetic prototype
* Added deterministic v1 catalog snapshots (`mcpbudget snapshot`) with SHA-256 definition digests, atomic writes, strict integrity validation, and privacy-preserving defaults (`--include-definitions` opt-in).
* Added offline catalog diff (`mcpbudget diff`) and budget enforcement (`mcpbudget check`) supporting catalog ceilings, per-tool overrides, exact rational percentage thresholds, zero-baseline handling, tool addition/removal rules, equal-token schema change detection, and `0 / 1 / 2` exit codes.
* Added a bounded synthetic search scaling prototype (`mcpbudget benchmark --allow-calls`) demonstrating identical-catalog response bloat (`inflated`) vs. cheaper incomplete responses (`missing`), duplicate-record detection, configurable response token budgets, distinct correctness vs. budget failure reporting, `--revision` filtering, and CSV export.
* Added multi-exception `ExceptionGroup` unwrapping, direct `measure()` duplicate-tool defense, and strict RFC 8259 snapshot JSON constant rejection.
* Added `.github/workflows/context-budget.yml`, `docs/handoff-audit.md`, and `docs/real-world-validation.md`.

### M1
* Added explicit TOML configuration and discovery-only inspection over stdio and Streamable HTTP.
* Added local tiktoken estimates for full catalogs, tools and selected fields, with terminal and JSON output.
* Added a deterministic demo, wire-level fixtures, integration tests and a locked development environment.
