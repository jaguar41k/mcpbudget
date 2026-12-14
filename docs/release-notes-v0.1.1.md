# MCPBudget v0.1.1

**Corrective release replacing `v0.1.0`.** MCPBudget `0.1.1` fixes correctness, artifact integrity, file-safety, CSV, and documentation defects in generalized workload verification (`mcpbudget workload run | diff | check`).

> **Breaking change for generalized workloads (`benchmark_version = 2`):** All `v0.1.0` format 1 workload baselines and current reports **must be regenerated** and CI caches invalidated. Format 1 artifacts are rejected with exit `2` (`incompatible`), even when fingerprints match. Never relabel or manually patch format 1 JSON files.
>
> See the [Workload Migration Guide & Negative Control](https://github.com/jaguar41k/mcpbudget/blob/main/docs/workload-migration.md), the [Workload Format 2 Contract](https://github.com/jaguar41k/mcpbudget/blob/main/docs/workload-contract.md), and the public `v0.1.0` known-issue notice ([Issue #1](https://github.com/jaguar41k/mcpbudget/issues/1)).
>
> *Scope note:* These breaking changes apply to generalized workloads (`mcpbudget workload *`). Catalog snapshots (`snapshot_version = 1`) have their own version and validation.

## What changed

* **Workload format 2 & strict execution-plan binding:**
  * Bumped workload artifacts to `benchmark_version = 2` to jointly version extraction, assertion, composition, and aggregation semantics; rejects format 1, missing, or unknown versions on either side with exit `2`.
  * Unified live `workload run` and live/offline `workload check` around a single deterministic `WorkloadExecutionPlan` binding server/fixture identity, fixture digest, transport, allowed tools, repetitions, warmups, tokenizer version/encoding, measurement method, expanded call arguments, pagination overlays, extraction/assertion fingerprints, secondary checks, and parity policy. Intentional budget-only policy changes remain compatible with trusted format 2 files.
* **Recursive type-aware assertions & preflight validation:**
  * Replaced Python `==` with explicit recursive, type-aware JSON comparison (`true != 1`, `false != 0`, `1 != 1.0`, `-0.0 != 0.0`, nested arrays and objects) on decoded finite binary64 / exact integer JSON values.
  * Rejected missing identifiers under `unique_ids = true` (`missing_ids`), rejected missing or duplicate expected identifiers in unordered `exact_records`, enforced `expected_total_ids` unconditionally (including single-call workloads), and validated manifest entries strictly before execution.
  * Added preflight rejection of null assertion slots, ambiguous `text_lines` prefixes, unsupported call arguments, and provably conflicting shared projections across primary and `[[scenarios.checks]]` contracts before server startup.
  * Added optional `[[scenarios.checks]]` secondary extract+assert blocks and opt-in `require_text_structured_equivalence = true` (default `false`).
* **Per-trial artifact integrity & decision semantics:**
  * Re-verifies per-trial metrics, record counts, nearest-rank medians, extrema, call counts, and pass/correctness/budget flags when loading workload artifacts, failing closed with exit `2` on inconsistent or malformed files.
  * Distinguished `size_stable_across_trials` from in-memory canonical serialized response-content digest stability (`content_stable_across_trials`), requiring both for `deterministic_across_trials`.
  * Evaluated `max_tokens_per_useful_result` on exact unrounded rational ratios (`Fraction`), failing the budget when useful-result cost is undefined under a configured cap; distinguished `baseline_correctness`, `correctness`, and `budget` failure reasons; returned `null` verdicts on informational `workload diff`.
* **Path safety, CSV neutralization, harness & documentation:**
  * Centralized atomic writes and output collision guards across inputs, resolved `fixture_manifest`, symlinks, hard links, directories, and case-/Unicode-normalization-equivalent destination paths before execution or writing.
  * Validated timing fields as finite nonnegative numbers and neutralized leading-whitespace spreadsheet formula prefixes in CSV exports.
  * Hardened `benchmarks/filesystem/reproduce.sh` with unique per-run ephemeral Docker volumes and scoped cleanup, clarified measured vs. checked vs. unchecked vs. actual model-input representations, and preserved post-`v0.1.0` README/onboarding/chart documentation improvements.

## Installation

Requires Python 3.11+. The PyPI distribution name is **`mcpbudget-cli`** (unrelated to `mcp-budget`); it provides the **`mcpbudget`** CLI command and **`mcpbudget`** Python package.

```sh
python -m pip install "mcpbudget-cli==0.1.1"
mcpbudget --version
```

Or run in an isolated environment with [uv](https://docs.astral.sh/uv/):

```sh
uvx --from mcpbudget-cli==0.1.1 mcpbudget --version
```

Or install directly from the wheel (`mcpbudget_cli-0.1.1-py3-none-any.whl`) or source distribution (`mcpbudget_cli-0.1.1.tar.gz`) attached to this GitHub release and verify against `SHA256SUMS`.

## Important operational boundaries

* **Offline trust boundary:** Structural validation cannot cryptographically authenticate externally supplied files or replay assertions on omitted response bodies; only reuse format 2 measurements from trusted, immutable producers.
* **Configured arguments in workload JSON:** Workload JSON artifacts store configured `canonical_arguments` for contract verification; use synthetic, non-sensitive arguments only.
* **Pre-decode SDK buffering (`mcp 2.3.0`):** Apply OS/cgroup memory and runtime bounds to **both** the MCPBudget client process and external server containers when evaluating unfamiliar or untrusted MCP servers (see [SECURITY.md](https://github.com/jaguar41k/mcpbudget/blob/main/SECURITY.md)).
* **Historical `v0.1.0` retention:** Once `mcpbudget-cli==0.1.1` is verified on PyPI, `mcpbudget-cli==0.1.0` will be yanked on PyPI for correctness reasons. The historical `v0.1.0` Git tag and GitHub Release remain preserved for auditability.

## Documentation

* [Workload Migration Guide (0.1.0 → 0.1.1)](https://github.com/jaguar41k/mcpbudget/blob/main/docs/workload-migration.md)
* [Workload Format 2 Design & Contract](https://github.com/jaguar41k/mcpbudget/blob/main/docs/workload-contract.md)
* [User Guide & CLI Reference](https://github.com/jaguar41k/mcpbudget/blob/main/docs/guide.md)
* [Security Policy](https://github.com/jaguar41k/mcpbudget/blob/main/SECURITY.md) & [Changelog](https://github.com/jaguar41k/mcpbudget/blob/main/CHANGELOG.md)
