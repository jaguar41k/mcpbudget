# Changelog

## 0.4.0 — Explain Verified A/B measurements

* Record optional cost evidence with `workload ab run --explain-out cost.json`.
  Inspect serialized responses with and without top-level metadata, separate
  and joined text, structured data, catalog and arguments. These views overlap.
* Compare `o200k_base` and `cl100k_base` on the same calls using
  `--compare-encoding`. A second encoding adds local work without changing
  the decision or calling the server again.
* Use `workload ab explain --input cost.json` offline to render Markdown or
  JSON. Supply the saved pair and both configs to cross-check the evidence.
  The report distinguishes absent limits, failed checks and unmet reduction goals.
* On upgrade, regenerate strict A/B pairs with the new producer version.
  Ordinary Format 2 compatibility rules and dependencies are unchanged.
  Keep evidence private. Estimates cover local SDK serialization only.
  [Usage and limitations](docs/explain-cost.md).

## 0.3.0 — Verified A/B and catalog stability

* Compare two reviewed stdio workloads against a common full-record manifest
  with `workload ab plan`, `run` and `check`. Save private paired evidence
  for offline comparisons and export a Markdown report.
* Detect missing or changed records even when the candidate uses fewer tokens.
  The strict A/B profile includes the producer version. Regenerate both sides
  after upgrading. Existing Format 2 baseline rules are unchanged.
* Check catalog membership, order, definitions and metadata across fresh
  processes and repeated discovery with `stability`. Choose blocking changes
  explicitly with `--fail-on`.
* Run four local self-checks with `mcpbudget demo`. Inspect workload coverage
  with `--explain` and generate `workload check --markdown` summaries for CI.
* Token estimates measure local SDK serialization. They exclude provider
  billing and client-specific delivery to the model.

## 0.2.0 — Strict workload planning

* Strict Workload Planning resolves arguments, manifest entries and shared
  projections before connection. Per-page validation checks ordered page
  sizes as well as total counts. Runtime assertions remain authoritative.
* Semantic validation now includes 41,472 pairs, multi-rule witnesses and
  generated cases. Unassigned partial positions and cyclic partial joins
  can still pass planning. See [limits](docs/semantic-validation.md).
* Compare full collections using one shared index where applicable. In the
  local Phase 3.3 two-set test at 100,000 rows, median validation fell from
  737.50 to 117.04 ms versus Phase 3.2. This excludes setup and network time.
* Verify trial evidence and derived values on replay. A shared duration
  limit includes startup and cleanup. Timeouts protect existing outputs.
* The optional client demo includes SOCKS support for SDK initialization.
  Existing CLI codes, TOML version 1 and workload format 2 remain in use.

* Preview a local workload with `mcpbudget workload plan -c PATH`. Use
  `--strict` on plan, run or check to block warnings before any server
  contact. Preview shows call counts, check roles and diagnostics.
* Enforce optional total call and duration limits. Check per-page counts,
  preserve line whitespace or require full record equality when requested.
* Reject contradictory full rows even when checks on the same extracted
  list use different identifiers. Resolve manifest and inline rules together.
  Literal template keys in `size_arg` now get the same warning as other keys.
* Tree projection rejects metadata collisions. [Read the migration guide](docs/workload-migration.md)
  before reusing format 2 measurements. Both sides of affected comparisons
  must be measured again. Total call or duration limits and budget changes alone do not
  invalidate evidence.
* Harden release checks for source and artifact contents, duplicate members,
  test selection and exact receipt bytes. No new runtime dependencies.

## 0.1.1 — Urgent correctness recovery hotfix

**Breaking change for workload evidence.** [Regenerate both sides and invalidate CI caches](docs/workload-migration.md).
Format 2 versions assertion and extraction semantics together. It validates
per-trial aggregates, absolute run policy, required counts and sampling settings.
Ambiguous prefixes, contradictory manifests and unsupported arguments fail
preflight. Undefined cost fails a configured per-record limit. Informational
diffs return null verdicts. New output names reserve equivalent case and
Unicode spellings conservatively.

Corrective release branched from published `v0.1.0` (`f9b51d9`) addressing correctness, artifact integrity, file-safety, CSV, and documentation defects identified in an independent audit (C1–C4, C6, C10–C15):

* **Stale offline contract detection (C1):** Added a single deterministic `WorkloadExecutionPlan` (`build_workload_plan` / `ensure_artifact_matches_plan`) shared by live `workload run` and offline/live `workload check`. Offline checks validate both `--baseline` and `--current` against the current TOML configuration (scenario names, tools, sizes, call arguments, pagination overlays, extraction/assertion fingerprints, fixture fingerprint, encoding, serialization, and measurement), returning exit `2` (`incompatible`) on stale contracts while continuing to allow intentional budget-only policy changes. Live `workload check` validates `--baseline` against the plan before spawning any server.
* **Recursive type-aware assertions & keyed ID safety (C2):** Replaced Python `==` with explicit recursive, type-aware JSON comparison (`True != 1`, `False != 0`, `1 != 1.0`, `-0.0 != 0.0`, nested arrays and objects). Rejected unordered `exact_records` missing valid unique identifiers instead of silently discarding them, failed `unique_ids = true` when records lack valid IDs (`missing_ids`), documented exact numeric/Unicode/integer-ID normalization semantics, and added support for nested JSON expected values consistently across TOML and manifests.
* **Strict manifest validation & unconditional union completeness (C3):** Added `ManifestEntry` strict Pydantic validation before execution and in direct API calls (rejecting mistyped fields or unknown keys instead of ignoring them), and enforced `expected_total_ids` unconditionally including on single-call workloads without `cross_page_unique`.
* **Workload artifact integrity (C4):** Added strict invariants on `WorkloadBaseline`, `_ScenarioReport`, `_SizeResult`, and `_TimingMetadata` rejecting empty results, missing/extra/duplicate sizes, duplicate scenario names, invalid numeric/bool types, malformed timing values, and inconsistent `correct`/`budget_passed`/`failure_reasons`/`passed` flags with exit `2` and structured JSON errors (never uncaught exceptions). Documented the artifact structural-validation trust boundary.
* **Input path protection, CSV safety, privacy & precision (C6, C10, C11, C12, C13):**
  * Centralized atomic writes and path-collision guards (`_io.py`) protecting all inputs—including resolved `fixture_manifest`, relative/absolute paths, symlinks, and hard links—from every output writer before execution or writing.
  * Validated timing metrics as finite nonnegative numbers and neutralized leading-whitespace spreadsheet formula prefixes in CSV exports.
  * Distinguished metric stability (`size_stable_across_trials`) from in-memory canonical serialized response-content digest stability (`content_stable_across_trials`); `deterministic_across_trials` now requires both.
  * Evaluated `max_tokens_per_useful_result` budgets on exact unrounded rational ratios (`Fraction`) and fixed `valid_record_count` for ordered `exact_records` failures.
  * Clearly documented that workload JSON artifacts persist configured `canonical_arguments` and distinguished measured, checked, unchecked, and unknown host model-input representations across docs.
* **Optional multi-check & opt-in channel parity:** Added optional `[[scenarios.checks]]` secondary extract+assert blocks and opt-in `require_text_structured_equivalence = true` (default `false`) without altering `v0.1.0` fingerprints for existing configs.
* **Harness & cleanup (C14, C15):** Updated `benchmarks/filesystem/reproduce.sh` to use unique per-run ephemeral Docker volumes with scoped cleanup, and removed dead code branches and duplicated atomic writers.

## 0.1.0 — Published release (`v0.1.0`, `f9b51d9`)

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
