# Engineering Handoff Audit

Date: 2026-12-14  
Audited workspace: `<workspace>/mcp`

> Note on project location: The handoff brief referenced `<previous-path>/mcp`, which does not exist on disk. The project resides at `<workspace>/mcp`. Inspection of `.venv*/bin/*` shebangs (`#!<previous-path>/mcp/.venv/bin/python`) confirms the directory was relocated after virtual environments were created.

## 1. Executive summary

The previous agent completed M0 and M1, implemented the core M2 regression engine (`snapshots.py`, `regression.py`, `snapshot`/`diff`/`check` CLI commands, `[budgets]` TOML policy schema, and unit/integration tests), built a bounded M3 synthetic search prototype (`_search_server.py`, `workload.py`, `benchmark` CLI command, and tests), and added `.github/workflows/context-budget.yml`.

At takeover, **118 tests passed** on Python 3.12.16 (`python -m pytest -v`), `ruff check`, `ruff format --check`, and `python -m mypy` (22 source files) passed, and both the M2 snapshot baseline (`examples/baseline.json`) and M3 synthetic benchmark (`examples/workload-results.json`) reproduced byte-for-byte.

However, the previous agent stopped mid-verification during CI workflow testing and left several gaps:

- No `.git` metadata existed; `dist/` still contained the stale M1 wheel/sdist (missing `snapshots.py`, `regression.py`, `workload.py`, `_search_server.py`).
- Existing `.venv*` script shims carried stale shebangs from the old directory path, causing direct `uv run --locked mypy` to fail until virtual environments are refreshed.
- Top-level documentation (`PROJECT_STATUS.md`, `README.md`, `SECURITY.md`, `CHANGELOG.md`, `docs/architecture.md`) had not been updated beyond M1.
- The CI workflow had only been exercised locally for the passing demo (`context-report.json`), not for failing revisions or all exit-code paths.
- The M3 `benchmark` command could only run all three revisions together (always exiting 1), had no configurable response token budget or explicit distinction between correctness failures and budget violations in JSON, and did not produce CSV/passing-case outputs.
- Real-world validation candidates had not been fully documented in `docs/real-world-validation.md`.

## 2. Exact stopping point of the previous agent

Filesystem timestamps (`2026-12-14`) reconstruct the handoff boundary precisely:

1. `21:49–21:56`: M0/M1 code, tests, docs, `uv.lock`, and `dist/mcpbudget-0.1.0.dev0*` wheel/sdist built and verified across Python 3.11, 3.12, and 3.14 (54 tests).
2. `21:56–22:03`: M2 modules (`snapshots.py`, `regression.py`), M3 prototype (`_search_server.py`, `workload.py`), CLI updates (`cli.py`), budget config (`config.py`), examples (`baseline.json`, `demo.toml`, `workload.toml`, `search_server.py`, `workload-results.json`), and 64 additional tests implemented (total: 118 tests).
3. `22:06`: `.github/workflows/context-budget.yml` added, `.venv-ci` created, `.gitignore` updated (`context-report.json`, `.venv-ci/`), `pyproject.toml` `source-include` updated for `examples/*.json`, and `mcpbudget check -c examples/demo.toml --baseline examples/baseline.json --json > context-report.json` executed locally for the passing case.
4. Interrupted immediately before verifying a failing CI revision, rebuilding `dist/`, running cross-version tests on the expanded suite, and updating project documentation/status.

## 3. Baseline audit verification (pre-edit)

Commands executed before modifying any source file:

- `uv lock --check`: passed (`uv.lock` v1 rev 5, 56 locked packages: `mcp 2.3.0`, `httpx2 2.18.1`, `tiktoken 0.14.0`, `pydantic 2.14.4`, `typer 0.29.3`, `rich 15.0.0`, `anyio 4.16.0`, `pytest 9.2.0`, `mypy 2.4.1`, `ruff 0.17.7`).
- `uv run --locked ruff check .`: passed.
- `uv run --locked ruff format --check .`: passed (33 files).
- `uv run --locked mypy`: failed with 12 import errors because `.venv/bin/mypy` had a stale shebang pointing to `<previous-path>/mcp/.venv/bin/python`.
- `uv run --locked python -m mypy`: passed (`Success: no issues found in 22 source files`).
- `uv run --locked python -m pytest -v`: **118 passed in 17.24s** on Python 3.12.16.
- `uv run --locked mcpbudget inspect -c examples/demo.toml --json`: exit 0; `search` = 108, `status` = 61, total = 171 tokens / 758 bytes (`o200k_base`, protocol `2026-07-28`).
- `uv run --locked mcpbudget snapshot -c examples/demo.toml -o /tmp/... --json`: exit 0; output matched `examples/baseline.json` byte-for-byte.
- `uv run --locked mcpbudget diff examples/baseline.json /tmp/... --json`: exit 0; 0 delta, both tools `unchanged`.
- `uv run --locked mcpbudget check -c examples/demo.toml --baseline examples/baseline.json --json`: exit 0; `passed: true`, `violations: []`.
- `uv run --locked mcpbudget benchmark -c examples/workload.toml --allow-calls --json`: exit 1; output matched `examples/workload-results.json` byte-for-byte.

### Independently reproduced M3 benchmark numbers (pre-edit, synthetic `o200k_base`)

All three revisions exposed identical catalogs: **106 estimated tokens**, SHA-256 `86f02b0b49854d13a9989b63153bb46079bda8477d4d3d1062c1dd42cb9bc671`.

| Limit | Baseline tokens (rows) | Inflated tokens (rows) | Missing tokens (rows) |
|---:|---:|---:|---:|
| 1 | 82 (1) | 149 (1) | 38 (0) |
| 10 | 433 (10) | 1103 (10) | 394 (9) |
| 25 | 1018 (25) | 2693 (25) | 979 (24) |
| 50 | 1993 (50) | 5343 (50) | 1954 (49) |
| 100 | 3943 (100) | 10643 (100) | 3904 (99) |

All previously reported numbers at limit 100 (`106`, `3943/100`, `10643/100`, `3904/99`) matched independent execution exactly.

## 4. Feature audit matrix

| Feature | Classification | Evidence and Notes |
|---|---|---|
| M0 research, landscape, adoption docs | **VERIFIED** | `docs/research.md`, `docs/landscape.md`, `docs/adoption.md` complete with cited public sources. |
| Official MCP Python SDK (`2.3.0`) stdio + Streamable HTTP discovery | **VERIFIED** | `transports.py`, `tests/integration/test_cli.py` verify wire transcripts, legacy HTTP fallback, no tool execution during discovery. |
| Paginated tool enumeration incl. empty-string cursor | **VERIFIED** | `transports.py` `_list_tools`, `wire_server.py`, `test_follows_empty_cursor_and_never_calls_tools`. |
| Model-specific local tokenization (`tiktoken` ordinary encoding) | **VERIFIED** | `tokenizers.py` supports `o200k_base`, `cl100k_base`, and model resolution without special-token parsing or silent fallback. |
| Input & output schema measurement and canonical serialization | **VERIFIED** | `inspection.py` measures compact UTF-8 sorted-key JSON; array + per-tool + independent field metrics. |
| Strict TOML configuration without secret echo | **VERIFIED** | `config.py` uses `extra="forbid"`, `strict=True`, `allow_inf_nan=False`, sanitized `InspectionError` messages. |
| `mcpbudget inspect` CLI (preserved M1 interface) | **VERIFIED** | Exit 0/2 contract, table and JSON output, suppressed child stderr and SDK logs. |
| M2 deterministic versioned snapshots & SHA-256 fingerprints | **VERIFIED** | `snapshots.py` v1 format, order-independent canonical JSON, atomic temp+fsync+replace writes, opt-in `--include-definitions`. |
| M2 server identity, version metadata & compatibility checks | **VERIFIED** | Captures `server_name`, `server_version`, `revision`, `fixture_id`, `protocol_version`, `sdk_version`, `tokenizer`, `encoding`, `serialization`, `measurement`; fails incompatible comparisons with code `incompatible` (exit 2). |
| M2 catalog & per-tool budget policies, zero-baseline & exact percent math | **VERIFIED** | `regression.py` uses `Fraction(str(percent))`, handles added/removed/changed/unchanged, zero-baseline growth, per-tool overrides, unknown override rejection. |
| M2 CLI commands (`snapshot`, `diff`, `check`) & exit codes (0/1/2) | **VERIFIED** | Subprocess tests in `test_regression_cli.py` pass for live and offline modes. |
| Multi-exception `ExceptionGroup` unwrapping in transport/workload | **PARTIALLY IMPLEMENTED** | `transports.py:76` and `workload.py:171` only unwrap single-element `ExceptionGroup`; multi-exception groups containing `InspectionError` or `TimeoutError` degrade to generic `transport`/`workload` error. |
| Direct `measure()` duplicate-tool defense & RFC 8259 JSON parsing | **PARTIALLY IMPLEMENTED** | Duplicate check exists in `_list_tools` but not in `measure()`; `read_snapshot` does not reject `NaN`/`Infinity` constants at `json.loads` level (`parse_constant`), and returns `incompatible` instead of `snapshot` when required header keys are missing from arbitrary JSON objects. |
| M3 synthetic search prototype & scaling measurement | **PARTIALLY IMPLEMENTED** | Reproduces `1, 10, 25, 50, 100` scaling and catches inflated vs missing revisions, but: (1) cannot select a single candidate revision to demonstrate an exit-0 passing workload run; (2) hardcodes `tokens <= base` with no configurable response budget threshold; (3) JSON output lacks explicit fields distinguishing correctness failures from budget violations (`render()` hides growth if correctness also fails); (4) no explicit duplicate-ID error label or CSV export. |
| CI workflow (`.github/workflows/context-budget.yml`) | **IMPLEMENTED BUT UNVERIFIED** | Workflow YAML exists and passing demo ran locally (`context-report.json`), but failing revision, correctness regression, operational failure, and GitHub artifact preservation flow were not yet verified end-to-end; workflow has not run on GitHub Actions. |
| Built wheel/sdist in `dist/` and wheel-install test | **BROKEN** | `dist/mcpbudget-0.1.0.dev0-py3-none-any.whl` is stale from M1 (21:56) and lacks `snapshots.py`, `regression.py`, `workload.py`, and `_search_server.py`. |
| Local virtual environments (`.venv*`) | **BROKEN** | Relocated project path left stale `<previous-path>/mcp/...` shebangs in `.venv*/bin/*`. |
| Git repository & local checkpoint | **MISSING** | No `.git` directory; Git identity (`user.name`, `user.email`) is not configured on this host. |
| Updated M2/M3 documentation (`README.md`, `PROJECT_STATUS.md`, `SECURITY.md`, `CHANGELOG.md`, `docs/architecture.md`) | **MISSING** | Still describe M1 (`inspect` only). |
| Real-world validation plan (`docs/real-world-validation.md`) | **MISSING** | Three candidate ideas appear briefly in `docs/research.md`, but detailed candidate dossier `docs/real-world-validation.md` does not exist. |

## 5. Security & SDK boundary findings (pre-edit review)

Verified directly against installed `mcp 2.3.0` source:

1. **Response-size limits are post-decode**:
   - In `mcp.client.stdio.stdio_client`, `stdout_reader` accumulates incoming chunks into an unbounded string `buffer` until `\n` and parses each JSON-RPC line via `_parse_line(line)` before returning to MCPBudget.
   - In `mcp.client.streamable_http`, `application/json` responses call `await response.aread()` without a byte cap before Pydantic validation. SSE responses enforce `DEFAULT_MAX_SSE_EVENT_SIZE = 1 MiB` pre-decode (which also caps a single SSE message below MCPBudget's 4 MiB catalog limit).
   - Consequently, both `MAX_CATALOG_BYTES` (4 MiB) and `Workload.max_response_bytes` bound cumulative/measured payloads **after** single-message SDK decoding; a single oversized message must be constrained externally via OS/container memory and runtime limits.
2. **Subprocess lifecycle & cancellation**:
   - `mcp.client.stdio.stdio_client` runs `shutdown()` inside `anyio.CancelScope(shield=True)` and terminates process trees via `SIGTERM` then `SIGKILL` on POSIX (Job Object on Windows). Cleanup is bounded by SDK shutdown timeouts and can briefly outlast `fail_after(timeout_seconds)`.
3. **Secret leakage & untrusted data**:
   - Discovery never calls tools; active calls are restricted to `mcpbudget benchmark --allow-calls` against bundled local fixtures only.
   - Snapshots omit raw definitions by default and never persist commands, arguments, or URLs.
   - No credentials or secrets were found in the repository.
