# Changelog

## 0.1.0 — Release preparation (untagged locally)

### M4 release engineering, security hardening & documentation
* Prepared `0.1.0` package metadata under PyPI distribution name `mcpbudget-cli` (keeping the `mcpbudget` import namespace and `mcpbudget` CLI entry point unchanged; PEP 621 keywords/classifiers, final GitHub `[project.urls]`, PEP 639 MIT license metadata, absolute GitHub URLs in `README.md` for PyPI rendering, expanded sdist `source-include`) and added `mcpbudget --version` / `-V`.
* Added manual-only OIDC PyPI Trusted Publishing workflow ([.github/workflows/publish-pypi.yml](.github/workflows/publish-pypi.yml)) scoped to a dedicated `pypi` environment with separated `build`/`publish` jobs, minimal permissions, SHA-pinned actions, strict version and artifact checks, and `twine check --strict`.
* Completed an independent pre-release security audit ([docs/security-audit.md](docs/security-audit.md)): confined `fixture_manifest` inside the config directory (blocking path traversal and symlink escapes), enforced `Identifier` validation on `WorkloadBaseline` metadata/errors (blocking ANSI/OSC/CI log injection), added `1 MiB` bounded TOML loading (`read_toml_file`), neutralized CSV formula prefixes, digest-pinned `node:22-alpine` in the benchmark harness, added URL/size bounds and `-o`/`--csv` collision checks, switched `generate_chart.py` to `html.escape`, and added 9 targeted security regression tests (`157` tests total).
* Clarified in [SECURITY.md](SECURITY.md) and [docs/security-audit.md](docs/security-audit.md) that mitigating `mcp 2.3.0` pre-decode buffering requires OS/cgroup memory bounds on the MCPBudget client process itself (not only on the external server container), and documented the non-exhaustive scope of in-process Python network-interception tests.
* Expanded cross-platform GitHub Actions CI ([.github/workflows/ci.yml](.github/workflows/ci.yml)) across Ubuntu, macOS, and Windows (Python 3.11–3.14), adding clean-environment wheel & sdist installation smoke tests and SHA-256-pinned Gitleaks secret scanning.
* Added GitHub issue templates, PR template, updated [SECURITY.md](SECURITY.md) with GitHub Private Vulnerability Reporting links, complete [docs/guide.md](docs/guide.md), [docs/launch.md](docs/launch.md), [docs/release-notes-v0.1.0.md](docs/release-notes-v0.1.0.md), and data-generated SVG benchmark chart ([benchmarks/filesystem/chart.svg](benchmarks/filesystem/chart.svg)).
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
