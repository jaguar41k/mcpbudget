# MCPBudget project status

Updated 2026-12-15. **MCPBudget `v0.1.0` (`mcpbudget-cli==0.1.0`) is publicly released on GitHub and PyPI.**

* **Product brand / GitHub repository / PyPI package / CLI & import namespace:** `MCPBudget` / `https://github.com/jaguar41k/mcpbudget` / `https://pypi.org/project/mcpbudget-cli/` / `mcpbudget`.
* **Verified live installation:** `uvx --from mcpbudget-cli==0.1.0 mcpbudget --version` -> `mcpbudget 0.1.0`; standalone 60-second synthetic demo verified in an empty directory without cloning the repository.
* **Verified remote CI (`f9b51d9`):** `CI` (Ubuntu/macOS/Windows, Python 3.11–3.14), `Context budget`, and manual OIDC `Publish to PyPI` all completed with `conclusion = success`.

## Current milestone

* **M0 (Research & positioning):** Complete.
* **M1 (Discovery-only inspection):** Complete and verified.
* **M2 (Versioned catalog snapshots, diff, and regression engine):** Complete and verified.
* **M3 (Generalized correctness-aware response scaling + first real-world Filesystem Server benchmark):** Complete and verified.
* **M4 (Release engineering & public `v0.1.0` release):** **Complete and live on GitHub & PyPI (`mcpbudget-cli==0.1.0`).**
* **Post-launch Developer Experience & Adoption Sprint:** **Complete locally (documentation, chart, upstream feasibility, and launch kit prepared; awaiting owner review & push).**

## Post-launch DX & adoption sprint work

* **Published package & onboarding audit:** Verified `mcpbudget-cli==0.1.0` on PyPI (`METADATA`, wheel/sdist artifacts, standalone execution without `git clone` using bundled `synthetic-search-v1` fixture) and audited public GitHub repo settings (`homepage` empty, description/topics improvable).
* **Redesigned `README.md`:**
  * Primary headline (`Catch MCP token regressions before they reach production.`), two-sentence pitch, 4 clean badges (dynamic PyPI version, GitHub Actions CI, Python versions, MIT), `pip install mcpbudget-cli`, and navigation bar.
  * Added verbatim CLI demonstration of all 3 synthetic outcomes (`baseline` PASS, `inflated` FAIL budget, `missing` FAIL correctness) behind identical 106-token catalogs, highlighting *"Less context is only better when the required information is preserved."*
  * Replaced clone-first quickstart with verified 60-second standalone demo (no clone required) plus a 3-command discovery-only example for users' own MCP servers.
  * Corrected benchmark table directions (`Baseline -> Candidate (Delta)` on every row) and explicitly distinguished local experimental compact JSON (`synthetic = true`) from unmodified upstream releases and clarified that MCPBudget measures/gates regressions rather than auto-optimizing traffic.
  * Preserved all 4 security warnings and kept all links absolute HTTPS for both GitHub and PyPI rendering.
* **Redesigned `benchmarks/filesystem/chart.svg` (`generate_chart.py`):** Compact self-contained bordered SVG card with CSS `@media (prefers-color-scheme: dark)` palette support, generated strictly from `benchmarks/filesystem/results*.json`, highlighting `27,027 -> 14,026` (`-48.10%`), raw text `-45.44%`, `35/35 assertions passed`, 1–500 file scaling, and official upstream `--read-only` (`4,343 -> 2,713`, `-37.53%`).
* **Documentation & adoption assets:**
  * Updated `docs/guide.md` and `CONTRIBUTING.md` (removed stale pre-publish wording; added standalone quickstart and clear contributor entry points).
  * Created `docs/demo-command-proposal.md` (small scoped proposal for a zero-config `mcpbudget demo` command in `v0.1.1`/`v0.2.0`; not yet implemented).
  * Created `docs/upstream-proposal.md` after auditing live `modelcontextprotocol/servers` `v2/main` (`server.ts:975`, `:1048`, characterization test `server-tools.test.ts:1458`, `0` duplicate issues/PRs, and `CONTRIBUTING.md`'s issues-only policy).
  * Upgraded `docs/launch.md` with repo discoverability recommendations, social preview spec, 4 real beginner-friendly issue proposals, and verified community launch drafts (Show HN, Reddit `r/mcp`/`r/LocalLLaMA`, GitHub intro, `punkpeye/awesome-mcp-devtools` under `## Testing Tools`, and short benchmark announcement).

## Verification results (post-launch DX sprint)

| Check | Result |
| --- | --- |
| Published PyPI `mcpbudget-cli==0.1.0` standalone demo (empty tmp dir) | Passed (`baseline` exit `0`, `inflated` exit `1`, `missing` exit `1`) |
| `benchmarks/filesystem/generate_chart.py` + XML/data check + visual PNG preview | Passed (`9,844` B SVG, light/dark CSS, all measured values verified) |
| `README.md` absolute links + `readme_renderer` GFM render | Passed (27/27 HTTPS links, 0 relative; 19,335 B clean GFM HTML) |
| All repository Markdown relative links | Passed (49 checked, 0 broken) |
| `uv lock --check`, `ruff check`, `ruff format --check`, `mypy`, `bandit` | Passed (56 locked pkgs, 0 lint errors, 52 formatted files, 30 strict mypy files, 0 Bandit issues) |
| `uv run --locked pytest -q` (Python `3.12.16`) | **157 passed** (32.70s) |
| `gitleaks` (working tree + staged + `main` history) | Passed (`0` leaks found) |

## Exact next action

1. Owner reviews the local DX/adoption commit and pushes `main` to `origin/main` (documentation-only update; no new PyPI upload required for `v0.1.0`).
2. Update GitHub repo description, topics, and `Homepage` (`https://pypi.org/project/mcpbudget-cli/`), upload a social preview image, and decide whether to file the upstream Feature Request issue (`docs/upstream-proposal.md`) and publish the launch posts (`docs/launch.md`).
3. For `v0.1.1` / `v0.2.0`, consider approving `mcpbudget demo` (`docs/demo-command-proposal.md`) to eliminate the remaining 5-line TOML step for new users.
