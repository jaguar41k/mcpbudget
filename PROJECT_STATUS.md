# MCPBudget project status

Updated 2026-12-15. **Correctness recovery hotfix `0.1.1` prepared and locally verified on branch `hotfix/correctness-v0.1.1`** (branched from published tag `v0.1.0` / `f9b51d9`; untagged, unmerged, unpushed, unpublished).

* **Published `v0.1.0` (`mcpbudget-cli==0.1.0`) confirmed affected** by C1–C4, C6 (JSON/CSV overwrite of resolved `fixture_manifest`), C10, C11, C12, C13, C14 (filesystem `reproduce.sh`), and C15.
* **Preserved unreleased work:** `release/v0.1.1` (`c1a8b28`) remains untouched; feature-branch fixes (C5, C7, C8, C9, Markdown, Memory v2) are isolated on separate branch `fix/v0.1.1-hardened`.

## Current milestone

* **Urgent Correctness Recovery Sprint (`hotfix/correctness-v0.1.1`):** Core correctness fixes (C1–C4, C6, C10–C15), regression suite (`184` tests, up from `157`), documentation honesty updates, and `0.1.1` packaging metadata verified locally across Python 3.11–3.14. **Awaiting owner review, remote cross-platform CI verification, public known-issue notice approval, tagging, and manual PyPI dispatch.**

## Verified corrective work on `hotfix/correctness-v0.1.1`

* **C1 (stale offline correctness contracts):** Introduced single deterministic `WorkloadExecutionPlan` (`build_workload_plan`, `ensure_artifact_matches_plan`) shared by live `workload run` and offline/live `workload check`. Validates scenario names, tools, sizes, call arguments, pagination overlays, extraction/assertion fingerprints, fixture fingerprint, encoding, serialization, and measurement against both `--baseline` and `--current` (exit `2` `incompatible` on drift), while permitting intentional budget-only policy changes. Live `workload check` validates `--baseline` against the plan before spawning any server.
* **C2 (recursive type-aware assertions & keyed IDs):** Replaced Python `==` with iterative recursive type-aware JSON comparison (`True != 1`, `False != 0`, `1 != 1.0`, `-0.0 != 0.0`, nested arrays/objects). Rejected unordered `exact_records` lacking valid unique identifiers instead of silently discarding/overwriting them, failed `unique_ids = true` on missing IDs (`missing_ids`), documented numeric/Unicode/integer-ID normalization semantics, and enabled nested expected JSON values consistently across TOML and manifests.
* **C3 (manifest validation & completeness):** Added strict `ManifestEntry` validation before execution and in direct API calls, and enforced `expected_total_ids` unconditionally including on single-call workloads without `cross_page_unique`.
* **C4 (artifact integrity):** Enforced strict schema, 1:1 size-to-result invariants, unique scenario names, strict numeric ranges, finite nonnegative timing models (`_TimingMetadata`), and consistent `correct`/`budget_passed`/`failure_reasons`/`passed` flags on `WorkloadBaseline`, returning exit `2` with structured JSON errors instead of false `PASS` or uncaught exceptions. Explicitly documented that structural validation does not cryptographically authenticate untrusted artifacts.
* **C6, C10, C11, C12, C13, C14, C15:** Centralized atomic writes and path-collision guards (`_io.py`) protecting all inputs including resolved `fixture_manifest`, symlinks, and hard links before writing; documented `canonical_arguments` persistence in workload JSON artifacts and evaluated digest-based v2 design without premature format break; hardened CSV formula neutralization (including leading-whitespace prefixes) and strict timing validation; distinguished `size_stable_across_trials` from in-memory SHA-256 `content_stable_across_trials`; evaluated `max_tokens_per_useful_result` on unrounded `Fraction` ratios and fixed ordered `exact_records` `valid_record_count`; added optional `[[scenarios.checks]]` and opt-in `require_text_structured_equivalence`; switched `benchmarks/filesystem/reproduce.sh` to unique per-run ephemeral Docker volumes; removed dead branches.

## Actual verification gates (`hotfix/correctness-v0.1.1`)

Host: macOS arm64, `uv 0.13.7`, Bandit `1.9.4`, `pip-audit`, Gitleaks `8.30.1`. Suite: **184 tests** (`157` existing + `27` new regression tests; `17` demonstrably failed in red stage before fixes).

| Gate | Result |
| --- | --- |
| `uv lock --check` | Passed (56 packages; single-line `0.1.0 -> 0.1.1` bump, zero third-party dep changes) |
| `uv run --locked ruff check .` / `ruff format --check .` | Passed (0 errors / 53 files formatted) |
| Strict `mypy` (`src`, `tests`, `examples`, `benchmarks/filesystem/generate_*.py`) | Passed (31 + 2 files, 0 issues) |
| `bandit 1.9.4` (`src/`, `examples/`, `benchmarks/filesystem/generate_*.py`) | Passed (**0 High, 0 Medium, 0 Low**) |
| `pip-audit` (OSV & PyPI across locked packages) | Passed (**0 known vulnerabilities**) |
| Python `3.11.15` (`pytest -q`) | **184 passed** (56.59s) |
| Python `3.12.16` (`pytest -q`) | **184 passed** (54.13s) |
| Python `3.13.12` (`pytest -q`) | **184 passed** (53.11s) |
| Python `3.14.7` (`pytest -q`) | **184 passed** (58.69s) |
| `uv build --no-sources` + `twine check --strict dist/*` | Passed (`mcpbudget_cli-0.1.1` `.whl` + `.tar.gz`) |
| Clean wheel & sdist install smoke tests + audit reproducer rerun | Passed (`mcpbudget 0.1.1`; C1–C4, C6, C11–C13 verified fixed) |
| `gitleaks` (working tree + repo) & `/Users/` privacy grep | Passed (`0` leaks found) |

## Outstanding risks & blockers before publishing `v0.1.1`

* **Remote cross-platform CI not yet executed:** Push `hotfix/correctness-v0.1.1` for PR review and verify `.github/workflows/ci.yml` on Ubuntu, macOS, and Windows before tagging/publishing.
* **Public known-issue notice for `v0.1.0`:** Drafted for owner approval; do not publish or yank `v0.1.0` without explicit owner authorization.
* **Existing `v0.1.0` baseline artifacts:** Valid `v0.1.0` workload artifacts with consistent invariants and matching contracts remain compatible; malformed artifacts or stale contracts now fail closed with exit `2` and require regeneration. Legacy `v0.1.0` artifacts do not include `content_stable_across_trials` (they recorded metric stability only).
* **Pre-decode SDK buffering (`mcp 2.3.0`):** Remains a documented trust boundary requiring OS/container memory and runtime bounds on both the MCPBudget client process and external server containers (`SECURITY.md`).
* **Configured arguments in `benchmark_version = 1`:** Workload JSON artifacts continue storing `canonical_arguments` for compatibility; migrating to digest-only default requires a planned `benchmark_version = 2` format change.
