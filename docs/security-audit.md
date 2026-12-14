# MCPBudget v0.1.0 — Independent Security Audit

Date: 2026-12-14  
Audited version: `0.1.0` (pre-release local workspace, `main` base `8a390fe` + security remediation)  
Scope: `src/mcpbudget/`, `tests/`, `examples/`, `benchmarks/filesystem/`, `.github/workflows/`, `pyproject.toml`, `uv.lock`, built wheel & sdist, and runtime behavior of direct dependencies (`mcp 2.3.0`, `httpx2 2.18.1`, `tiktoken 0.14.0`, `pydantic 2.14.4`).

## 1. Executive summary

An adversarial application security review was performed across all 14 required risk domains using automated scanners (`pip-audit` against OSV and PyPI, `bandit 1.9.4`, `gitleaks 8.30.1`), runtime network-egress interception, direct inspection of installed `mcp 2.3.0` SDK transport code, and manual source review.

* **Critical confirmed vulnerabilities:** `0`
* **High confirmed vulnerabilities:** `0` *(1 High-impact documented SDK trust boundary: pre-decode buffering in `mcp 2.3.0`; mitigating client-side OOM requires OS/cgroup memory and runtime bounds on the MCPBudget client process itself, not only on the external server container)*
* **Medium confirmed vulnerabilities:** `3` — **all 3 fixed and covered by regression tests** (`F-01` manifest path traversal/symlink escape, `F-02` terminal/CI log injection via crafted workload baselines, `F-03` unbounded TOML config read DoS)
* **Low confirmed vulnerabilities / hardening items:** `4` — **all 4 fixed** (`F-04` CSV formula injection, `F-05` unpinned Docker base image tag in benchmark harness, `F-06` config URL/size bounds & output collision guard, `F-07` Bandit `B406` false positive replaced with `html.escape`)
* **Dependency vulnerabilities (`pip-audit` OSV & PyPI across all 55 locked third-party packages):** `0` known vulnerabilities
* **Secret exposure (`gitleaks 8.30.1` across working tree, staged diff, and Git history):** `0` leaks found
* **Unexpected network egress / hidden telemetry:** No telemetry code found in `src/mcpbudget/`; an in-process Python interception check observed `0` calls through `socket.create_connection`, `requests`, and `urllib.request` during warm-cache local runs *(note: Python-level monkeypatching is not exhaustive OS-level isolation; see Section 5)*.

---

## 2. Automated scanner results

| Tool | Scope | Pre-fix result | Post-fix result |
| --- | --- | --- | --- |
| `pip-audit` (`--vulnerability-service osv --strict`) | All 55 locked packages exported from `uv.lock` | `No known vulnerabilities found` (exit `0`) | `No known vulnerabilities found` (exit `0`) |
| `pip-audit` (`--vulnerability-service pypi --strict`) | All 55 locked packages exported from `uv.lock` | `No known vulnerabilities found` (exit `0`) | `No known vulnerabilities found` (exit `0`) |
| `bandit 1.9.4` (`-r src benchmarks/filesystem/*.py examples`) | 17 Python files (3,320 LOC) | 0 High, 0 Medium, 1 Low (`B406` on `xml.sax.saxutils.escape` in `generate_chart.py`) | **0 High, 0 Medium, 0 Low** |
| `gitleaks 8.30.1` (`detect`, `dir`, `git --staged`) | Working tree, benchmark artifacts, examples, Git history | `0` leaks found | `0` leaks found |

---

## 3. Findings summary

### Confirmed vulnerabilities & code hardening (fixed)

| ID | Severity | Category | Location | Status |
| --- | --- | --- | --- | --- |
| **F-01** | **Medium** | Path traversal & symlink escape via `fixture_manifest` (arbitrary local JSON read / SHA-256 hash oracle) | `src/mcpbudget/suite.py` (`_load_manifest`) | **Fixed + tested** |
| **F-02** | **Medium** | Terminal escape / ANSI / OSC / CI log injection via crafted workload baseline JSON | `src/mcpbudget/suite.py` (`WorkloadBaseline`, `_ScenarioReport`, `_SizeResult`) | **Fixed + tested** |
| **F-03** | **Medium** | Unbounded TOML configuration file read (memory exhaustion DoS) | `src/mcpbudget/config.py`, `workload.py`, `suite.py` | **Fixed + tested** |
| **F-04** | **Low** | CSV formula (spreadsheet) injection via untrusted `server_version` or `tool` metadata | `src/mcpbudget/suite.py` (`render_suite_csv`) | **Fixed + tested** |
| **F-05** | **Low** | Supply chain: unpinned floating `node:22-alpine` base image tag in benchmark harness | `benchmarks/filesystem/Dockerfile.upstream`, `reproduce.sh` | **Fixed** |
| **F-06** | **Low** | Defense-in-depth bounds: unbounded `HttpServer.url` length, unbounded `sizes`/`expected_count`, `-o`/`--csv` path collision | `src/mcpbudget/config.py`, `suite.py`, `assertions.py`, `cli.py` | **Fixed + tested** |
| **F-07** | **Low (FP)** | Bandit `B406` warning on `xml.sax.saxutils.escape` | `benchmarks/filesystem/generate_chart.py` | **Fixed** |

### Documented trust boundaries & architectural risks (non-code / operational)

| ID | Severity | Category | Location / Boundary | Status |
| --- | --- | --- | --- | --- |
| **F-08** | **High (Trust Boundary)** | Pre-decode unbounded message buffering in official MCP SDK | `mcp 2.3.0` (`stdio_client`, `streamable_http._handle_json_response`) | **Documented; requires OS/cgroup limits on the MCPBudget client process itself** |
| **F-09** | **Informational (Trust Boundary)** | Arbitrary command execution & inherited `HOME`/`PATH` in stdio configs | `src/mcpbudget/transports.py`, `suite.py`, `mcp.client.stdio` | **Documented** |
| **F-10** | **Informational (Egress)** | Cold-cache `tiktoken` public vocabulary download | `src/mcpbudget/tokenizers.py` (`tiktoken 0.14.0`) | **Verified & documented** |

---

## 4. Detailed findings, evidence, and fixes

### F-01 — Medium: Path Traversal & Symlink Escape in `workload.fixture_manifest`
* **File:** `src/mcpbudget/suite.py` (`_load_manifest`)
* **Evidence:** Previously, `manifest_path = Path(settings.fixture_manifest)` accepted arbitrary absolute paths (e.g., `/etc/app/config.json`) as well as relative `../` traversal and symlinks pointing outside the configuration directory. Because `_load_manifest` parses JSON and returns `fixture_fingerprint = sha256(canonical_json(parsed))`, a crafted workload TOML could probe arbitrary local JSON files and leak their existence/canonical hash.
* **Fix:** Rejected non-printable/NUL characters and absolute paths in `fixture_manifest`, resolved both `config_path.resolve().parent` and `(config_dir / manifest_rel).resolve()`, and enforced `manifest_path.is_relative_to(config_dir)`.
* **Regression test:** `tests/unit/test_suite.py::test_fixture_manifest_blocks_absolute_traversal_and_symlink_escape`.

### F-02 — Medium: Terminal Escape & CI Log Injection in `WorkloadBaseline`
* **File:** `src/mcpbudget/suite.py` (`WorkloadBaseline`, `_ScenarioReport`, `_SizeResult`, `render_suite_comparison`)
* **Evidence:** Unlike `Snapshot` (`snapshots.py`), which validates metadata and tool identifiers with `Identifier` (`safe_identifier`), `WorkloadBaseline` typed `server_name`, `server_version`, `encoding`, `tool`, `errors`, `budget_violations`, `failure_reasons`, and `allowed_tools` as plain `str`. Because `render_suite_comparison()` prints `baseline_revision`/`current_revision` (falling back to `server_version`), `encoding`, `errors`, and `budget_violations` directly via `typer.echo`, a tampered baseline JSON file could inject ANSI/OSC terminal escapes (`\x1b[31m`, `\x1b]52;...`), Unicode bidi overrides (`\u202e`), or newline-prefixed CI workflow commands (`\n::error::...`).
* **Fix:** Applied `Identifier` (`safe_identifier`, enforcing `0 < len <= 256`, `isprintable()`, and no `##[`) across all string metadata, tool, and error fields in `WorkloadBaseline`, `_ScenarioReport`, and `_SizeResult`.
* **Regression test:** `tests/unit/test_suite.py::test_workload_baseline_rejects_terminal_escapes_and_ci_markers`.

### F-03 — Medium: Unbounded TOML File Read (Memory Exhaustion DoS)
* **Files:** `src/mcpbudget/config.py`, `src/mcpbudget/workload.py`, `src/mcpbudget/suite.py`
* **Evidence:** While `read_snapshot`, `read_workload_baseline`, and `_load_manifest` enforced a `32 MiB` read cap, all three TOML loaders called `tomllib.load(stream)` directly without a byte limit. Passing an oversized file or non-terminating device stream (e.g., `/dev/zero`) via `--config` would allocate unbounded memory.
* **Fix:** Introduced shared `read_toml_file()` in `src/mcpbudget/config.py` enforcing `MAX_CONFIG_BYTES = 1 MiB` (`stream.read(MAX_CONFIG_BYTES + 1)`) before `tomllib.loads(...)`, and switched `load_config`, `workload.run`, and `load_suite_config` to use it.
* **Regression tests:** `tests/unit/test_config.py::test_oversized_config_and_oversized_url_are_rejected`, `tests/unit/test_suite.py::test_oversized_suite_toml_and_unsafe_sizes_rejected`, `tests/integration/test_workload.py::test_oversized_workload_toml_is_rejected`.

### F-04 — Low: CSV Formula Injection via Untrusted Server Metadata
* **File:** `src/mcpbudget/suite.py` (`render_suite_csv`)
* **Evidence:** Untrusted `server_version` or `tool` strings such as `=cmd|' /C calc'!A0` or `@SUM(1+1)` pass `safe_identifier()` (printable ASCII) and were written unescaped to CSV cells, creating spreadsheet formula injection risk when users open exported CSV reports.
* **Fix:** Added `_safe_csv_text()` prefixing a leading `'` to text cells starting with `=`, `+`, `-`, `@`, `\t`, or `\r` while leaving genuine numeric columns intact.
* **Regression test:** `tests/unit/test_suite.py::test_suite_csv_neutralizes_spreadsheet_formula_prefixes`.

### F-05 — Low: Floating Docker Base Image Tag in Benchmark Harness
* **Files:** `benchmarks/filesystem/Dockerfile.upstream`, `benchmarks/filesystem/reproduce.sh`
* **Evidence:** Referenced floating `node:22-alpine` instead of a digest-pinned image.
* **Fix:** Pinned `node:22-alpine@sha256:2dcba0c1231f6aeb65339ab6c76a46f4c1e5f697de5a48243abdcbf50edbc498`.

### F-06 — Low: Config Bounds & Output Path Collision Hardening
* **Files:** `src/mcpbudget/config.py`, `src/mcpbudget/suite.py`, `src/mcpbudget/assertions.py`, `src/mcpbudget/cli.py`
* **Fix:** Bounded `HttpServer.url` to `<= 2048` characters with explicit `parts.password is not None` rejection; bounded `ScenarioConfig.sizes` and `AssertionSpec.expected_count` to `<= 2**53 - 1`; prevented `-o` and `--csv` from targeting the same path in `workload run` and `workload check`.
* **Regression tests:** Covered in `test_config.py`, `test_suite.py`, and `test_suite_cli.py`.

### F-07 — Low (False Positive): Bandit `B406` in `generate_chart.py`
* **File:** `benchmarks/filesystem/generate_chart.py`
* **Evidence:** `from xml.sax.saxutils import escape` triggered Bandit `B406` even though no XML parsing occurs.
* **Fix:** Replaced with `from html import escape`; Bandit now reports **0 issues** across the entire repository.

### F-08 — High (Documented SDK Trust Boundary): Pre-Decode Buffering in `mcp 2.3.0`
* **Component:** Official MCP Python SDK (`mcp 2.3.0`)
* **Verified behavior:**
  * `mcp.client.stdio.stdio_client` accumulates stdout chunks in an unbounded Python `str` buffer until `\n` and validates each message before returning control to MCPBudget.
  * `mcp.client.streamable_http._handle_json_response` calls `await response.aread()` without a byte cap before JSON/Pydantic parsing (`text/event-stream` enforces `DEFAULT_MAX_SSE_EVENT_SIZE = 1 MiB` pre-decode).
* **Impact & mitigation:** MCPBudget's `4 MiB` catalog limit and `max_response_bytes` limit execute **after** single-message SDK decoding and cannot prevent pre-decode memory exhaustion inside the **MCPBudget client process**. Crucially, container memory limits on the external MCP server (e.g., `docker run --memory=256m ...`) constrain only the server's RSS—they do **not** protect the host MCPBudget client process, because a low-memory server can still stream an arbitrarily large single JSON line over stdout or HTTP. For unfamiliar or untrusted servers, enforce OS/cgroup memory and runtime limits on **the MCPBudget client process itself** (for example, running MCPBudget inside a memory-bounded container or cgroup-limited CI job) in addition to isolating the external server (`--network=none --read-only --user=65534:65534 --cap-drop=ALL --security-opt=no-new-privileges --memory=256m --memory-swap=256m --cpus=1 --pids-limit=64`), as documented in [SECURITY.md](../SECURITY.md).

---

## 5. Data egress, telemetry, and domain-by-domain checklist

### Does any user data leave the local machine?
Static inspection of `src/mcpbudget/` found no telemetry, analytics, update checks, or hard-coded remote endpoints. As a targeted in-process Python check, monkeypatching `socket.create_connection`, `requests.get`, `requests.Session.request`, and `urllib.request.urlopen` to raise on any call during warm-cache `inspect`, `snapshot`, `diff`, `check`, `benchmark`, and `workload diff` triggered zero errors.

**Limitations of that test:** Monkeypatching selected Python functions is a **best-effort in-process check only** and does **not** constitute proof of exhaustive OS-level network isolation. It does not intercept:
* Direct `socket.socket.connect(...)` or `asyncio` event-loop `create_connection(...)` calls that bypass `socket.create_connection` (for example in async HTTP libraries),
* Native C/Rust extension network calls (if any dependency made them outside Python's `socket` module), or
* Network traffic initiated by child stdio subprocesses, which execute in separate OS processes.

For strict assurance that no process can transmit data off-host, enforce OS/container-level egress blocking (such as `--network=none`, a network namespace, or host firewall rules) around both MCPBudget and the target MCP server.

Based on source review of MCPBudget and its dependencies, outbound traffic occurs under these explicit conditions:
1. **Cold `tiktoken` vocabulary cache:** On first run without cached BPE files, `tiktoken 0.14.0` performs a static HTTPS GET to `https://openaipublic.blob.core.windows.net/encodings/o200k_base.tiktoken` (SHA-256 `446a9538...`) or `cl100k_base.tiktoken` (SHA-256 `223921b7...`). No user, server, or tool data is transmitted. Prefetching with `TIKTOKEN_CACHE_DIR` eliminates even this request.
2. **Explicit remote `streamable_http` URL:** Only if the user configures `[server] transport = "streamable_http"` with a remote `https://` URL (ambient proxy env vars are disabled via `trust_env=False`; same-origin redirects only; no HTTPS downgrade; `terminate_on_close=False`).
3. **External stdio server behavior:** Any stdio command configured by the user executes with OS permissions and could itself make network calls unless run inside `--network=none` container isolation.

### Checklist coverage

* **Hidden telemetry:** None in `src/mcpbudget/`. Transitive `opentelemetry-api 1.46.1` (required by `mcp`) is an API-only no-op stub; neither `opentelemetry-sdk` nor any exporter is installed in `uv.lock`.
* **Command injection & subprocesses:** No `shell=True`, no `os.system`, no `eval`/`exec`. `StdioServerParameters` passes `command` and `args` as an argument vector; NUL bytes and blank commands are rejected. `mcp.client.stdio.get_default_environment()` filters environment variables to `['HOME', 'LOGNAME', 'PATH', 'SHELL', 'TERM', 'USER']` (omitting `AWS_*`, `GITHUB_TOKEN`, etc., and stripping shellshock `()` functions), though `$HOME` remains accessible without container isolation.
* **Prompt injection handling:** MCPBudget never forwards tool descriptions, schemas, or responses to an LLM, never executes text from server responses, suppresses child stderr and SDK logs, omits raw definitions from snapshots by default, and never echoes raw response text or arbitrary record fields in reports.
* **JSON & TOML safety:** `tomllib` rejects duplicate keys; bounded to `1 MiB` (`read_toml_file`). Snapshot, baseline, manifest, and `text_json` parsers reject duplicate JSON keys (`object_pairs_hook`), reject `NaN`/`Infinity` (`parse_constant`), cap files at `32 MiB`, and handle `RecursionError` cleanly; `_flatten_tree` is iterative (stack-based).
* **GitHub Actions security:** Both workflows (`ci.yml`, `context-budget.yml`) use `on: [push, pull_request, workflow_dispatch]` (never `pull_request_target`), minimal `permissions: contents: read`, `persist-credentials: false`, explicit timeouts, commit-SHA-pinned actions, SHA-256-verified Gitleaks `v8.30.1`, and zero untrusted `${{ ... }}` interpolation in `run:` scripts.
* **Package installation behavior:** Uses PEP 517 `uv_build` (no `setup.py` install-time code execution); wheel contains only `src/mcpbudget/` Python modules, `py.typed`, `LICENSE`, and `dist-info` metadata.
* **Benchmark artifacts:** Verified zero secrets and zero personal paths across `examples/` and `benchmarks/filesystem/` via Gitleaks and pattern scans.
