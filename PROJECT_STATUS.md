# MCPBudget project status

Updated 2026-12-14. Version `0.1.0` prepared locally (untagged). No GitHub push, no public repository creation, no PyPI upload, no external outreach, and no claim of production adoption.

## Current milestone

* **M0 (Research & positioning):** Complete.
* **M1 (Discovery-only inspection):** Complete and verified.
* **M2 (Versioned catalog snapshots, diff, and regression engine):** Complete and verified.
* **M3 (Generalized correctness-aware response scaling + first real-world Filesystem Server benchmark):** Complete and verified.
* **M4 (Release engineering & open-source launch preparation):** **Local preparation complete; awaiting owner GitHub push, remote Linux/Windows/macOS CI verification, private vulnerability reporting enablement, and PyPI naming decision before tagging/publishing `v0.1.0`.**

## Verified M4 release engineering work

* **Packaging (`0.1.0`):** Updated `pyproject.toml` to `0.1.0` with PEP 621 keywords/classifiers, PEP 639 `license = "MIT"` + `license-files = ["LICENSE"]` (zero build warnings), expanded sdist `source-include` (examples, tests, docs, filesystem benchmark harness/chart, `uv.lock`), refreshed `uv.lock` for the `mcpbudget` version bump only (zero third-party dependency changes), and added `mcpbudget --version` (`-V`).
* **Clean-environment install verification:** Built `dist/mcpbudget-0.1.0-py3-none-any.whl` and `dist/mcpbudget-0.1.0.tar.gz`, verified wheel `METADATA` and sdist contents, verified missing-dependency failure behavior (`--no-deps`), and smoke-tested fresh venv installs from both wheel and sdist (`--version`, `--help`, `workload --help`, `inspect`, `check`, `benchmark`, `workload diff`).
* **Independent security audit (`docs/security-audit.md`):**
  * Ran `pip-audit` (OSV & PyPI: `0` vulnerabilities across 55 locked packages), `bandit 1.9.4` (post-fix: `0` High / `0` Medium / `0` Low), `gitleaks 8.30.1` (`0` leaks), and an in-process Python network-interception check (explicitly noting its non-exhaustive scope vs. OS-level `--network=none` isolation).
  * Fixed 3 confirmed Medium vulnerabilities and 4 Low/hardening items (`fixture_manifest` path traversal & symlink confinement, `WorkloadBaseline` `Identifier` enforcement blocking ANSI/OSC/CI log injection, `1 MiB` bounded TOML loading in `config.py`/`workload.py`/`suite.py`, CSV formula-injection neutralization, digest-pinned `node:22-alpine` in benchmark harness, URL/size bounds + `-o`/`--csv` collision guard, and `html.escape` in `generate_chart.py`), adding 9 targeted security regression tests (`148 -> 157` tests). Clarified that mitigating `mcp 2.3.0` pre-decode buffering requires OS/cgroup memory limits on the MCPBudget client process itself, not only on the external server container.
* **Security & privacy audit:**
  * Ran `gitleaks 8.30.1` across Git history, working tree, and staged changes (`0` leaks found).
  * Removed local personal filesystem paths from tracked files (`docs/handoff-audit.md`, `PROJECT_STATUS.md`).
  * Documented the `mcp 2.3.0` pre-decode buffering limitation and container isolation boundary accurately in `SECURITY.md` and `README.md`.
  * **History note for owner:** Initial local commit `c613b24` contains earlier local paths in `docs/handoff-audit.md` / `PROJECT_STATUS.md` and the owner's configured Git author email; review before pushing publicly if you prefer squashing or using a GitHub noreply email.
* **Cross-platform CI workflows:** Updated `.github/workflows/ci.yml` to cover `ubuntu-latest` (`3.11`, `3.12`, `3.13`, `3.14`), `macos-latest` (`3.12`, `3.14`), and `windows-latest` (`3.11`, `3.12`, `3.14`), including lint/format/strict mypy, pytest, `uv build --no-sources`, cross-platform wheel & sdist clean-install smoke tests, and SHA-256-pinned Gitleaks `v8.30.1` secret scanning with minimal `contents: read` permissions and `persist-credentials: false`. Remote GitHub Actions have **not** run yet.
* **Benchmark methodology audit & visual chart:**
  * Regenerated `examples/baseline.json`, `examples/workload-results.{json,csv}`, and all `benchmarks/filesystem/` artifacts on `0.1.0` via `./benchmarks/filesystem/reproduce.sh` (exit `0`, 17s).
  * Created `benchmarks/filesystem/generate_chart.py` and data-generated `benchmarks/filesystem/chart.svg` strictly from actual measured JSON artifacts.
  * Clarified dual-representation client forwarding views (`response_tokens`, `text_tokens`, `structured_tokens`), explicit assertion boundaries (`list_directory_with_sizes` ignores `Total:`/`Combined size:` summary lines), and the protocol `2025-11-25` -> `2026-07-28` constant `+5`-token envelope field.
* **Public docs, governance & launch materials:**
  * Rewrote `README.md` with embedded benchmark chart and clear upstream vs. experimental and estimated-token vs. provider-usage distinctions.
  * Created comprehensive `docs/guide.md`, `docs/launch.md`, `.github/ISSUE_TEMPLATE/{bug_report.yml,benchmark_proposal.yml,config.yml}`, and `.github/PULL_REQUEST_TEMPLATE.md`.
  * Updated `SECURITY.md` (GitHub Private Vulnerability Reporting process without fabricated contact info), `CONTRIBUTING.md`, and `CHANGELOG.md`.

## Actual test results (`v0.1.0`)

Host: macOS arm64, `uv 0.13.7`, Docker `29.8.2` (OrbStack `linux/aarch64`), Gitleaks `8.30.1`, Bandit `1.9.4`, `pip-audit`, locked `uv.lock`. Suite: **157 tests** (114 unit + 43 integration; all previous tests preserved + 9 security regression tests).

| Check / Environment | Result |
| --- | --- |
| `uv lock --check` | Passed (56 packages) |
| `uv run --locked ruff check .` | Passed (0 errors) |
| `uv run --locked ruff format --check .` | Passed (48 files) |
| `uv run --locked mypy` + benchmark scripts | Passed (strict mode, 30 files) |
| `bandit 1.9.4` (`src/`, `examples/`, `benchmarks/filesystem/*.py`) | Passed (**0 High, 0 Medium, 0 Low**) |
| `pip-audit` (OSV & PyPI across 55 locked packages) | Passed (**0 known vulnerabilities**) |
| Python `3.11.15` (`pytest -q`, `.venv-3.11`) | **157 passed** (30.36s) |
| Python `3.12.16` (`pytest -q`, `.venv`) | **157 passed** (32.62s) |
| Python `3.13.12` (`pytest -q`, `.venv-3.13`) | **157 passed** (36.30s) |
| Python `3.14.6` (`pytest -q`, `.venv-3.14`) | **157 passed** (35.38s) |
| `uv build --no-sources` | Passed (zero warnings; `.whl` + `.tar.gz`) |
| Clean wheel & sdist install smoke tests | Passed (`mcpbudget 0.1.0`, `inspect`, `check`, `benchmark`, `workload diff`) |
| Missing-dependency check (`--no-deps`) | Passed (raises clear `ModuleNotFoundError`) |
| `./benchmarks/filesystem/reproduce.sh` | Passed (exit `0`, 17s; 35/35 assertions on all 4 runs) |
| `gitleaks` (working tree + history) | Passed (`0` leaks found) |

**Not executed locally:** Remote GitHub Actions on Ubuntu, macOS, and Windows runners.

## Remaining release blockers (owner actions required before public v0.1.0 release)

1. **PyPI package name similarity check (CRITICAL):** `https://pypi.org/pypi/mcpbudget/json` returns HTTP `404`, **but** `https://pypi.org/pypi/mcp-budget/json` returns HTTP `200` (`mcp-budget 0.1.0`, an unrelated spending guard) and `mcp-context-budget` returns HTTP `200`. PyPI Warehouse's separator-stripped similarity check may reject `mcpbudget` at upload time, and `mcpbudget` vs `mcp-budget` risks user confusion. Test on TestPyPI or decide whether to keep `mcpbudget` or choose a distinct PyPI distribution name before uploading.
2. **Remote cross-platform CI verification:** Create the owner-controlled GitHub repository, push `main`, and verify `.github/workflows/ci.yml` (Ubuntu/macOS/Windows, Python 3.11–3.14) and `.github/workflows/context-budget.yml` pass remotely.
3. **Private security reporting:** Enable **GitHub Private Vulnerability Reporting** (`Settings -> Code security -> Private vulnerability reporting`) immediately after creating the repository (or add a real security contact in `SECURITY.md`).
4. **Git history privacy review:** Decide whether to keep `c613b24` as-is or squash into a clean single initial commit with sanitized paths and preferred GitHub author/noreply email before pushing publicly.
5. **Project URLs in `pyproject.toml`:** Once the GitHub repository URL is final, add `[project.urls]` (`Homepage`, `Repository`, `Issues`, `Changelog`) before PyPI upload.

## Exact next action

1. Owner reviews local commits and Git history privacy preference (keep vs. squash), creates the GitHub repository, pushes `main`, and verifies all Ubuntu/macOS/Windows CI workflows pass remotely.
2. Enable GitHub Private Vulnerability Reporting, add `[project.urls]`, validate PyPI naming on TestPyPI, and only then tag `v0.1.0` and publish with explicit owner approval.
