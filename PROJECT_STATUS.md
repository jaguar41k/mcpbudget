# MCPBudget project status

Updated 2026-12-14. Version `0.1.0` prepared for GitHub release and PyPI Trusted Publishing under distribution name **`mcpbudget-cli`** (untagged; not pushed, not published to PyPI or TestPyPI, no external outreach, and no claim of production adoption).

* **Product brand / GitHub repository / Python import namespace / CLI entry point:** `MCPBudget` / `https://github.com/jaguar41k/mcpbudget` / `mcpbudget` / `mcpbudget` (all unchanged).
* **PyPI distribution name:** `mcpbudget-cli` (avoids Warehouse `ultranormalize_name` collision with existing unrelated `mcp-budget`).
* **Public Git history on `main`:** Clean history authored with GitHub noreply email (`8a390fe` initial public preparation -> `c7fc59a` security hardening -> `5e68247` GitHub metadata -> this `mcpbudget-cli` PyPI publication preparation commit). Prior local history is preserved on local-only branch `backup/pre-public-history` (`1387c7a`).

## Current milestone

* **M0 (Research & positioning):** Complete.
* **M1 (Discovery-only inspection):** Complete and verified.
* **M2 (Versioned catalog snapshots, diff, and regression engine):** Complete and verified.
* **M3 (Generalized correctness-aware response scaling + first real-world Filesystem Server benchmark):** Complete and verified.
* **M4 (Release engineering & open-source launch preparation):** **Complete locally; awaiting owner push, remote Linux/macOS/Windows CI verification, GitHub Private Vulnerability Reporting confirmation, `v0.1.0` GitHub Release tagging, and pending PyPI Trusted Publisher configuration + manual `publish-pypi.yml` dispatch.**

## Verified M4 release engineering & security audit work

* **Packaging (`mcpbudget-cli==0.1.0`):**
  * Set `[project] name = "mcpbudget-cli"` and `[tool.uv.build-backend] module-name = "mcpbudget"` in `pyproject.toml`, keeping the `mcpbudget` import namespace and `mcpbudget` CLI entry point (`mcpbudget.cli:app`) unchanged.
  * Centralized distribution metadata lookup in `mcpbudget.DISTRIBUTION_NAME = "mcpbudget-cli"` and `mcpbudget.package_version()` across `cli.py`, `inspection.py`, `suite.py`, and `workload.py`.
  * Updated `uv.lock` (single-line root package rename `mcpbudget` -> `mcpbudget-cli`; zero third-party dependency changes).
  * Converted all image and document links in `README.md` to absolute GitHub URLs (`raw.githubusercontent.com` / `github.com/jaguar41k/mcpbudget/blob/main/...`) and verified PyPI long-description rendering with `twine check --strict` and `readme_renderer`.
  * Built clean `dist/mcpbudget_cli-0.1.0-py3-none-any.whl` and `dist/mcpbudget_cli-0.1.0.tar.gz` (excluding stale `mcpbudget-*` files) and verified clean-venv installation, `import mcpbudget`, `mcpbudget --version`, `inspect`, `check`, `benchmark`, and `workload diff`.
* **Manual OIDC Trusted Publishing workflow (`.github/workflows/publish-pypi.yml`):**
  * Triggered **only** by manual `workflow_dispatch` with required `expected_version` input (cannot run automatically on ordinary pushes, PRs, or tags).
  * Top-level `permissions: {}`; separated `build` job (`permissions: { contents: read }`) and `publish` job (`environment: pypi`, `permissions: { id-token: write }`) using commit-SHA-pinned actions (`actions/checkout`, `astral-sh/setup-uv`, `actions/upload-artifact`, `actions/download-artifact`, `pypa/gh-action-pypi-publish@7245906fb61fa33a13554f9d5fb856fe61758086 # v1.14.3`).
* **Independent security audit (`docs/security-audit.md`, committed in `c7fc59a`):**
  * `pip-audit` (OSV & PyPI): `0` vulnerabilities across 55 locked packages; `bandit 1.9.4`: `0` High / `0` Medium / `0` Low; `gitleaks 8.30.1`: `0` leaks.
  * Fixed 3 Medium and 4 Low/hardening findings with 9 regression tests (`157` total tests), and clarified that `mcp 2.3.0` pre-decode buffering requires OS/cgroup memory bounds on **both** the MCPBudget client process and external server containers.
* **Cross-platform CI workflows:** `.github/workflows/ci.yml` covers `ubuntu-latest` (`3.11`–`3.14`), `macos-latest` (`3.12`, `3.14`), and `windows-latest` (`3.11`, `3.12`, `3.14`) including `mcpbudget_cli-*` wheel/sdist clean-install smoke tests and SHA-256-pinned Gitleaks scanning. Remote GitHub Actions have **not** been confirmed green yet from this local environment.

## PyPI naming verification (`mcpbudget-cli`, verified 2026-12-14)

* **PyPI (`pypi.org`):** `mcpbudget-cli`, `mcpbudget_cli`, `mcpbudget.cli`, `mcpbudgetcli`, `mcp-budget-cli`, `mcp_budget_cli`, `mcp.budget.cli`, `mcpbudget-c1i`, `mcpbudgetc1i`, `mcp-budget-c1i`, `mcp-budgetcli` all return **HTTP `404`** (zero PEP 503 or Warehouse `ultranormalize_name` collisions).
* **TestPyPI (`test.pypi.org`):** `mcpbudget-cli` and all separator/collapsed variants return **HTTP `404`**.

## Actual test results (`mcpbudget-cli==0.1.0`)

Host: macOS arm64, `uv 0.13.7`, Gitleaks `8.30.1`, Bandit `1.9.4`, `pip-audit`, locked `uv.lock`. Suite: **157 tests** (114 unit + 43 integration).

| Check / Environment | Result |
| --- | --- |
| `uv lock --check` | Passed (56 packages) |
| `uv run --locked ruff check .` | Passed (0 errors) |
| `uv run --locked ruff format --check .` | Passed (50 files) |
| `uv run --locked mypy` + benchmark scripts | Passed (strict mode, 30 files) |
| `bandit 1.9.4` (`src/`, `examples/`, `benchmarks/filesystem/*.py`) | Passed (**0 High, 0 Medium, 0 Low**) |
| `pip-audit` (OSV & PyPI across 55 locked packages) | Passed (**0 known vulnerabilities**) |
| Python `3.11.15` (`pytest -q`, `.venv-3.11`) | **157 passed** (31.48s) |
| Python `3.12.16` (`pytest -q`, `.venv`) | **157 passed** (32.39s) |
| Python `3.13.12` (`pytest -q`, `.venv-3.13`) | **157 passed** (34.49s) |
| Python `3.14.6` (`pytest -q`, `.venv-3.14`) | **157 passed** (34.20s) |
| `uv build --no-sources` + `twine check --strict dist/*` + `readme_renderer` | Passed (`mcpbudget_cli-0.1.0` `.whl` + `.tar.gz`; 17,906 B clean GFM HTML) |
| Clean wheel & sdist install smoke tests (`mcpbudget_cli-0.1.0`) | Passed (`import mcpbudget`, `mcpbudget 0.1.0`, `inspect`, `check`, `benchmark`, `workload diff`) |
| `gitleaks` (working tree + staged + `main` history) | Passed (`0` leaks found) |

**Not executed locally:** Remote GitHub Actions on Ubuntu, macOS, and Windows runners, and remote PyPI Trusted Publishing.

## Exact remaining publication steps (owner actions)

1. Review local commits (`5e68247` + this commit) and push `main` to `origin/main`.
2. Confirm `.github/workflows/ci.yml` and `.github/workflows/context-budget.yml` pass remotely across Ubuntu, macOS, and Windows.
3. Enable GitHub Private Vulnerability Reporting, configure repository description/topics (`docs/launch.md`), and create the GitHub `pypi` deployment environment (with required reviewer approval and branch/tag restriction).
4. Configure a **Pending Trusted Publisher** on PyPI (`https://pypi.org/manage/account/publishing/`) for project `mcpbudget-cli`, owner `jaguar41k`, repo `mcpbudget`, workflow `publish-pypi.yml`, environment `pypi`.
5. Set repository visibility to Public (when ready), tag `v0.1.0`, publish the GitHub Release using `docs/release-notes-v0.1.0.md` with `dist/mcpbudget_cli-0.1.0-py3-none-any.whl`, `dist/mcpbudget_cli-0.1.0.tar.gz`, and `SHA256SUMS`, and manually trigger `.github/workflows/publish-pypi.yml` with `expected_version = 0.1.0`.
