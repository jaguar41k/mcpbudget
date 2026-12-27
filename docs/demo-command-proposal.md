# Historical Implementation Proposal: `mcpbudget demo`

**Superseded by the Phase 5.3 candidate.** See [demo-command.md](demo-command.md)
for the implemented four-experiment self-check, which uses generalized workload
checks and has no `--revision` option. The older proposal below is retained for
historical context, not as the current contract.

Status: **Proposed for `v0.1.1` / `v0.2.0` (not yet implemented in `0.1.0`).**

## Problem

`mcpbudget-cli==0.1.0` already bundles the local synthetic search server (`mcpbudget._search_server`) inside the published wheel, so first-time users do **not** need to clone the repository. However, running the standalone demonstration still requires creating a 5-line `workload.toml` file and passing `--allow-calls`:

```sh
cat <<'EOF' > workload.toml
version = 1
fixture = "synthetic-search-v1"
allow_tools = ["search"]
limits = [10, 100]
max_growth_tokens = 0
EOF
mcpbudget benchmark -c workload.toml --allow-calls
```

Replacing that temporary file step with a single built-in command reduces time-to-first-result after `pip install mcpbudget-cli` from ~45 seconds to ~5 seconds.

## Proposed CLI interface

```sh
mcpbudget demo [--revision baseline|inflated|missing] [--json]
```

* Runs the existing bundled `mcpbudget._search_server` fixture (`synthetic-search-v1`) in memory with `limits = [10, 100]`, `max_growth_tokens = 0`, and `encoding = "o200k_base"`.
* Prints an explicit header noting that it runs a bundled local synthetic fixture (no external server, no network calls, no filesystem reads) and renders the exact same table and exit code contract (`0` for `--revision baseline`, `1` for `inflated`, `missing`, or all-revisions).
* Supports `--json` with the existing `workload.py` JSON schema.

## Security boundary preservation

* `inspect`, `snapshot`, `diff`, and `check` remain strictly discovery-only.
* `workload run`, live `workload check`, and `benchmark -c <file>` continue to require explicit `--allow-calls` and explicit allowlists.
* `demo` never accepts an arbitrary user command, URL, or external TOML file; it can only invoke the bundled, deterministic in-package `mcpbudget._search_server` over stdio using `sys.executable`. (If the maintainer prefers even stricter opt-in consistency, `demo` can print a 1-line hint or accept `--allow-calls` as well.)

## Estimated implementation scope (~40 LOC)

1. Extract `run_config(config: Workload, *, revision: str | None = None) -> dict[str, Any]` from `workload.run(...)` in `src/mcpbudget/workload.py` (no behavior change to `benchmark`).
2. Add `@app.command("demo")` in `src/mcpbudget/cli.py` constructing an in-memory `Workload(version=1, fixture="synthetic-search-v1", allow_tools=["search"], limits=[10, 100], max_growth_tokens=0)` and delegating to `run_config(...)` + `render_summary(...)`.
3. Add 4 integration tests in `tests/integration/test_workload.py`:
   * `mcpbudget demo` runs in an empty `tmp_path` without any config file and exits `1` (showing `baseline` pass, `inflated` growth fail, `missing` correctness fail).
   * `mcpbudget demo --revision baseline` exits `0`.
   * `mcpbudget demo --revision missing --json` emits clean single-line JSON with `passed == False` and `failure_reasons == ["correctness"]`.
   * Clean-environment wheel smoke test executes `mcpbudget demo --revision baseline`.
