# MCPBudget project status

Updated 2026-12-14. Version `0.1.0` prepared for GitHub release (untagged; no PyPI upload, no external outreach, and no claim of production adoption).

* **GitHub repository:** `https://github.com/jaguar41k/mcpbudget` (`origin/main` synced at `c7fc59a` prior to this local release-metadata commit).
* **Public Git history on `main`:** Clean two-commit history authored with GitHub noreply email (`8a390fe` initial public preparation -> `c7fc59a` security hardening), plus this local release-metadata commit. Prior local history is preserved on local-only branch `backup/pre-public-history` (`1387c7a`).

## Current milestone

* **M0 (Research & positioning):** Complete.
* **M1 (Discovery-only inspection):** Complete and verified.
* **M2 (Versioned catalog snapshots, diff, and regression engine):** Complete and verified.
* **M3 (Generalized correctness-aware response scaling + first real-world Filesystem Server benchmark):** Complete and verified.
* **M4 (Release engineering & open-source launch preparation):** **Local release metadata, security audit, and distribution build complete; awaiting owner push, remote Linux/macOS/Windows CI verification, GitHub Private Vulnerability Reporting confirmation, `v0.1.0` GitHub Release tagging, and PyPI distribution naming decision before any PyPI publish.**

## Verified M4 release engineering & security audit work

* **Packaging (`0.1.0`):** Updated `pyproject.toml` to `0.1.0` with PEP 621 keywords/classifiers, final GitHub `[project.urls]` (`Homepage`, `Repository`, `Documentation`, `Issues`, `Changelog`), PEP 639 `license = "MIT"` + `license-files = ["LICENSE"]` (zero build warnings), expanded sdist `source-include` (examples, tests, docs, filesystem benchmark harness/chart, `uv.lock`), and `mcpbudget --version` (`-V`).
* **Clean-environment install verification:** Built `dist/mcpbudget-0.1.0-py3-none-any.whl` and `dist/mcpbudget-0.1.0.tar.gz`, verified wheel `METADATA` (`Project-URL` headers, `License-Expression: MIT`, `Requires-Python: >=3.11`, README long description) and sdist contents, verified missing-dependency failure behavior (`--no-deps`), and smoke-tested fresh venv installs from both wheel and sdist (`--version`, `--help`, `workload --help`, `inspect`, `check`, `benchmark`, `workload diff`).
* **Independent security audit (`docs/security-audit.md`, committed in `c7fc59a`):**
  * Ran `pip-audit` against OSV and PyPI (`0` known vulnerabilities across all 55 locked third-party packages), `bandit 1.9.4` (post-fix: `0` High / `0` Medium / `0` Low), `gitleaks 8.30.1` (`0` leaks across working tree and public `main` history), and an in-process Python network-interception check (explicitly noting its non-exhaustive scope vs. OS-level `--network=none` isolation).
  * Fixed 3 confirmed Medium vulnerabilities and 4 Low/hardening items (`fixture_manifest` path traversal & symlink confinement, `WorkloadBaseline` `Identifier` enforcement blocking ANSI/OSC/CI log injection, `1 MiB` bounded TOML loading in `config.py`/`workload.py`/`suite.py`, CSV formula-injection neutralization, digest-pinned `node:22-alpine` in the benchmark harness, URL/size bounds + `-o`/`--csv` collision guard, and `html.escape` in `generate_chart.py`), adding 9 targeted security regression tests (`148 -> 157` tests).
  * Documented in `SECURITY.md`, `docs/security-audit.md`, `README.md`, `docs/guide.md`, and `benchmarks/filesystem/methodology.md` that mitigating `mcp 2.3.0` pre-decode buffering requires OS/cgroup memory and runtime limits on **the MCPBudget client process itself**, not only on the external server container.
* **Cross-platform CI workflows:** `.github/workflows/ci.yml` covers `ubuntu-latest` (`3.11`, `3.12`, `3.13`, `3.14`), `macos-latest` (`3.12`, `3.14`), and `windows-latest` (`3.11`, `3.12`, `3.14`), including lint/format/strict mypy, pytest, `uv build --no-sources`, cross-platform wheel & sdist clean-install smoke tests, and SHA-256-pinned Gitleaks `v8.30.1` secret scanning with minimal `contents: read` permissions and `persist-credentials: false`. Remote GitHub Actions have **not** been confirmed green yet from this local environment.
* **Benchmark methodology audit & visual chart:**
  * Regenerated `examples/baseline.json`, `examples/workload-results.{json,csv}`, and all `benchmarks/filesystem/` artifacts on `0.1.0` via `./benchmarks/filesystem/reproduce.sh` (exit `0`, 17s).
  * Built `benchmarks/filesystem/generate_chart.py` and data-generated `benchmarks/filesystem/chart.svg` strictly from actual measured JSON artifacts.
  * Clarified dual-representation client forwarding views (`response_tokens`, `text_tokens`, `structured_tokens`), explicit assertion boundaries, and the protocol `2025-11-25` -> `2026-07-28` constant `+5`-token envelope field.
* **Public docs, governance & release notes:**
  * Updated `README.md` and `docs/guide.md` with runnable `git clone https://github.com/jaguar41k/mcpbudget.git` quickstart/install instructions and verified all relative Markdown links (`0` broken).
  * Updated `SECURITY.md` and `.github/ISSUE_TEMPLATE/config.yml` with final GitHub security reporting URLs.
  * Prepared final copy-paste / `gh release create --notes-file` release notes in `docs/release-notes-v0.1.0.md` and updated `docs/launch.md` and `CHANGELOG.md`.

## Actual test results (`v0.1.0`)

Host: macOS arm64, `uv 0.13.7`, Docker `29.8.2` (OrbStack `linux/aarch64`), Gitleaks `8.30.1`, Bandit `1.9.4`, `pip-audit`, locked `uv.lock`. Suite: **157 tests** (114 unit + 43 integration).

| Check / Environment | Result |
| --- | --- |
| `uv lock --check` | Passed (56 packages) |
| `uv run --locked ruff check .` | Passed (0 errors) |
| `uv run --locked ruff format --check .` | Passed (50 files) |
| `uv run --locked mypy` + benchmark scripts | Passed (strict mode, 30 files) |
| `bandit 1.9.4` (`src/`, `examples/`, `benchmarks/filesystem/*.py`) | Passed (**0 High, 0 Medium, 0 Low**) |
| `pip-audit` (OSV & PyPI across 55 locked packages) | Passed (**0 known vulnerabilities**) |
| Python `3.11.15` (`pytest -q`, `.venv-3.11`) | **157 passed** (30.36s) |
| Python `3.12.16` (`pytest -q`, `.venv`) | **157 passed** (41.63s) |
| Python `3.13.12` (`pytest -q`, `.venv-3.13`) | **157 passed** (36.30s) |
| Python `3.14.6` (`pytest -q`, `.venv-3.14`) | **157 passed** (35.38s) |
| `uv build --no-sources` + `twine check dist/*` | Passed (zero warnings; `.whl` + `.tar.gz`) |
| Clean wheel & sdist install smoke tests | Passed (`mcpbudget 0.1.0`, `inspect`, `check`, `benchmark`, `workload diff`) |
| Missing-dependency check (`--no-deps`) | Passed (raises clear `ModuleNotFoundError`) |
| `./benchmarks/filesystem/reproduce.sh` | Passed (exit `0`, 17s; 35/35 assertions on all 4 runs) |
| `gitleaks` (working tree + `main` history) | Passed (`0` leaks found) |

**Not executed locally:** Remote GitHub Actions on Ubuntu, macOS, and Windows runners.

## PyPI package naming check (verified 2026-12-14)

* **`mcpbudget`:** `GET https://pypi.org/pypi/mcpbudget/json` returns HTTP `404`, **but** `mcp-budget` (`0.1.0`, *"Spending guard for AI agents — wraps any MCP server with budget limits and loop detection"*) already exists on PyPI (HTTP `200`; `mcp_budget` and `mcp.budget` map to `mcp-budget` under PEP 503).
* **Warehouse ultranormalization blocker:** PyPI's `ultranormalize_name` strips all `-`, `_`, and `.` characters (`ultranormalize_name("mcp-budget") == "mcpbudget"`), so uploading `mcpbudget` to production PyPI is expected to fail with `400 The name 'mcpbudget' is too similar to an existing project`, **even though TestPyPI returns HTTP `404` for both `mcpbudget` and `mcp-budget`**. Even without a hard block, `mcpbudget` vs. `mcp-budget` poses a serious user confusion risk.
* **Other occupied related names on PyPI:** `mcp-context-budget` (`0.4.0`, HTTP `200`, also collides with `mcpcontextbudget`), `mcp-token-budget` (`1.0.0`, HTTP `200`).
* **Unoccupied candidate distribution names verified HTTP `404` on PyPI:** `mcpbudget-cli`, `mcp-budget-check`, `mcpctxbudget`, `mcp-context-regression`.
* **PyPI README rendering note:** `README.md` uses relative links (`benchmarks/filesystem/chart.svg`, `docs/guide.md`, etc.) which render natively on GitHub and local checkouts, but will need absolute GitHub raw/blob URLs before any PyPI upload if PyPI renders `README.md` directly.

## Remaining publication steps (owner actions required)

1. **Push local release-metadata commit** to `origin/main` after reviewing the diff.
2. **Verify remote cross-platform CI** passes on `https://github.com/jaguar41k/mcpbudget` (`.github/workflows/ci.yml` on Ubuntu/macOS/Windows + `.github/workflows/context-budget.yml`).
3. **Confirm GitHub Private Vulnerability Reporting** is enabled (`Settings -> Code security -> Private vulnerability reporting`), and configure repository description + topics from `docs/launch.md`.
4. **Publish `v0.1.0` GitHub Release** (create annotated tag `v0.1.0` on the verified CI-green commit, attach `dist/mcpbudget-0.1.0-py3-none-any.whl`, `dist/mcpbudget-0.1.0.tar.gz`, and `SHA256SUMS`, using `docs/release-notes-v0.1.0.md`).
5. **Decide PyPI distribution naming before any PyPI publish:** Choose a distinct non-colliding PyPI distribution name (e.g., `mcpbudget-cli` while optionally keeping the `mcpbudget` CLI command, or another chosen name), convert relative links/images in the PyPI long description to absolute GitHub URLs, validate via `twine check` + TestPyPI, and only then publish with explicit owner approval.

## Exact next action

Owner reviews the local release-metadata commit, pushes `main` to `origin/main`, confirms remote GitHub Actions CI passes across Ubuntu/macOS/Windows, enables Private Vulnerability Reporting, and publishes the `v0.1.0` GitHub Release using `docs/release-notes-v0.1.0.md`.
