# Real-World Validation Plan

Date: 2026-12-14  
Status: Research and design stage only. **None of the projects below is an MCPBudget user, partner, or endorsement.** No third-party server code was executed, no upstream issues were opened, and no maintainers were contacted during this preparation stage. Execution of any third-party MCP server requires explicit project-owner approval and an isolated sandbox.

## Selection criteria

Following [docs/research.md](research.md) and [docs/landscape.md](landscape.md), candidates were selected to test whether MCPBudget's correctness-aware response scaling checks catch real context regressions that catalog-only or size-only tools miss:

1. Runs completely locally over stdio or loopback HTTP.
2. Requires no paid API access and no private credentials.
3. Supports deterministic, versioned local fixture data.
4. Actively maintained with public issue evidence of response-size, pagination, or completeness trade-offs.
5. Exposes search, listing, retrieval, or paginated variable-size responses where dropping records could superficially look like a token optimization.

Note: Public GitHub issues cited below are historical evidence of recurring developer pain points and may describe already-fixed or evolving behavior; re-verify against pinned upstream commits before running experiments.

---

## Candidate 1: MCP Reference Filesystem Server (`@modelcontextprotocol/server-filesystem`)

* **Repository URL**: `https://github.com/modelcontextprotocol/servers` (package under `src/filesystem`)
* **Relevant tool or operation**: `list_directory`, `list_directory_with_sizes`, `directory_tree`, and `search_files`
* **Evidence of a genuine developer problem**:
  * Recursive tree and directory listings frequently trigger context-window pressure on large workspaces; issue `#2219` discusses default filtering (e.g., dot-directories) to control listing noise, issue `#3110` documents response-representation changes (`directory_tree` returning structured content vs. plain string), and issue `#5968` documents unbounded payload expansion on large files.
  * When maintainers compact listing formatting or tighten exclusion rules, silent omission of expected files or changed entry formatting can slip past size-only token ceilings.
* **Proposed workload**:
  * Generate isolated temporary fixture trees with controlled cardinalities of **1, 10, 25, 50, and 100** entries (flat directory for `list_directory` / `list_directory_with_sizes`, and fixed-depth balanced tree for `directory_tree` with an explicit `excludePatterns` case).
  * Measure serialized MCP tool result tokens (`o200k_base` and `cl100k_base`), text vs. structured content bytes/tokens, adjacent scaling step tokens, and tokens per verified entry across two pinned server revisions (or before/after a formatting/exclusion patch).
* **Expected correctness properties**:
  * Exact expected entry count matching the generated fixture cardinality at each scale point.
  * Exact multiset (and deterministic order where sorted) of relative names and `[FILE]` / `[DIR]` (or JSON `type`) tags.
  * Zero duplicate entries and zero unintended omission of required fixture files (including nested entries when `directory_tree` is called without exclusions, and exact exclusion compliance when `excludePatterns` is specified).
  * Schema and representation parity between text and structured content where both are returned.
* **Fixture design**:
  * A small deterministic Python generator creates a clean temporary directory under an isolated root containing deterministic filenames (`doc-001.txt` .. `doc-100.txt`, plus fixed subdirectories `dir-01/` .. `dir-05/` and a dot-directory `.cache/` for exclusion tests) with fixed byte sizes (`1024` bytes) and fixed mtimes.
  * Pass only the temporary fixture root as the allowed directory argument to the server.
* **Setup requirements**:
  * Node.js (pinned LTS version) and pinned commit/tarball of `modelcontextprotocol/servers` (`src/filesystem`), built locally or run from a pinned offline lockfile.
  * Local sandbox/container with read-only bind mount of the generated fixture directory and no network egress.
* **Authentication requirements**:
  * None. Zero credentials, zero API keys, zero remote services.
* **Potential side effects**:
  * The filesystem server exposes write tools (`write_file`, `edit_file`, `create_directory`, `move_file`) alongside read tools.
  * Mitigation: explicit MCPBudget allowlist permitting only `list_directory`, `list_directory_with_sizes`, and `directory_tree`; mount the fixture directory read-only inside an unprivileged container so accidental writes are impossible at the OS boundary.
* **Relevant license**:
  * Transitional **MIT / Apache-2.0** (`modelcontextprotocol/servers` is transitioning from MIT to Apache-2.0; verify exact package `LICENSE` at the pinned commit).
* **Reproducibility limitations**:
  * Filesystem directory enumeration order (`readdir`) can vary by OS and filesystem (`APFS`, `ext4`, `NTFS`) unless the server sorts entries deterministically; `list_directory_with_sizes` formatting can vary if locale-dependent formatting changes.
  * Text-only responses require a response parser/adapter beyond the M3 prototype's `structuredContent.results` JSON contract.
* **Why MCPBudget would provide useful information**:
  * Tests a fixture-driven scaling axis (directory cardinality rather than a `limit` argument) and verifies whether formatting changes or dual text+structured responses inflate per-entry token cost while ensuring compaction patches never silently drop real files.

---

## Candidate 2: GitHub MCP Server (`github/github-mcp-server`)

* **Repository URL**: `https://github.com/github/github-mcp-server`
* **Relevant tool or operation**: `list_issues` (and optionally `pull_request_read` / project item listing tools) with explicit `perPage` pagination and field/mode options
* **Evidence of a genuine developer problem**:
  * Issue `#2383` documented nested full issue bodies inflating project item listings; issue `#1297` documented oversized review-comment pages forcing expensive retries with smaller pages; issue `#425` reported large pull-request comment payloads; discussion `#2567` explored compact/CSV representations to cut token usage.
  * These regressions happen without changing the tool catalog schema: a server revision that accidentally serializes extra nested fields (e.g., full markdown bodies, raw URLs, or duplicate metadata) can multiply response tokens per issue by 2–5× while keeping the exact same `tools/list` definition.
* **Proposed workload**:
  * Run `github-mcp-server` in `--read-only` mode (with restricted `--toolsets=issues`) against a local loopback fake GitHub REST/GraphQL HTTP server (`127.0.0.1`).
  * Invoke `list_issues` across `perPage` values of **1, 10, 25, 50, and 100** with fixed `owner`, `repo`, `state="open"`, and sort order.
  * Compare two pinned revisions (or a baseline vs. compact-projection revision) on identical synthetic issues containing realistic 1–2 KiB markdown bodies, labels, and assignees.
* **Expected correctness properties**:
  * Returned issue count equals `perPage` at every tested size.
  * Exact expected sequence of issue `number` values (`1..N`) with zero duplicates and zero gaps.
  * Required fields present and exact on every item (`number`, `title`, `state`, and any configured projection fields).
  * Valid pagination cursor/next-page behavior when advancing across pages (no skipped or repeated issue numbers across page boundaries).
* **Fixture design**:
  * A deterministic local Python HTTP server (loopback `127.0.0.1` on an ephemeral port) serving 100 synthetic GitHub Issue JSON objects (`number: 1..100`, deterministic titles, fixed timestamps, deterministic 1.5 KiB markdown bodies, labels, and synthetic author objects).
  * Point `github-mcp-server` to the local fake using `GITHUB_HOST=http://127.0.0.1:<port>` (or local loopback TLS if HTTPS is enforced by the pinned revision) and a dummy local token (`GITHUB_PERSONAL_ACCESS_TOKEN=local-fixture-token`) validated only by the local stub.
* **Setup requirements**:
  * Go toolchain (pinned version from `go.mod`) to compile two pinned commits of `github/github-mcp-server` offline/locally, plus the local Python stub server.
  * Isolated execution environment with outbound network disabled so traffic can never reach `api.github.com`.
* **Authentication requirements**:
  * No real GitHub credentials, no PAT with GitHub scopes, and no paid GitHub/Copilot subscription required when pointed at a local loopback stub; only a syntactically valid dummy token string for the local stub.
* **Potential side effects**:
  * None against real GitHub when running with `--read-only`, `--toolsets=issues`, `GITHUB_HOST` pointed strictly to `127.0.0.1`, and network egress blocked.
  * Risk if misconfigured: omitting `GITHUB_HOST` or passing a real ambient token could contact live GitHub APIs; mitigate via clean environment (no ambient `GITHUB_*` variables) and network-isolated sandbox.
* **Relevant license**:
  * **MIT License**.
* **Reproducibility limitations**:
  * Depends on matching the exact GitHub REST/GraphQL endpoint paths and JSON shapes expected by the pinned `github-mcp-server` revision (endpoint migrations between server versions can require updating the local stub, which must be versioned via `fixture_id`).
  * Some revisions enforce HTTPS on `GITHUB_HOST`, which would require a temporary local self-signed loopback certificate in the test harness.
* **Why MCPBudget would provide useful information**:
  * Directly measures tokens per useful issue across `perPage = 1, 10, 25, 50, 100` on identical data, proving whether a payload-reduction PR actually reduces serialized tokens without dropping issues or required identifiers, and providing a repeatable CI regression gate against accidental re-inclusion of verbose nested fields.

---

## Candidate 3: Chrome DevTools MCP (`ChromeDevTools/chrome-devtools-mcp`)

* **Repository URL**: `https://github.com/ChromeDevTools/chrome-devtools-mcp`
* **Relevant tool or operation**: `list_console_messages` (and `list_network_requests`) parameterized by `pageSize` and `pageIdx`
* **Evidence of a genuine developer problem**:
  * Issue `#171` (*"list_console_message TOO VERBOSE TOO MUCH TOKENS"*) reported ~40k tokens for console listings compared with ~8k raw text; issue `#340` tracked tool-schema token efficiency.
  * Equally important, real completeness and pagination bugs have occurred alongside verbosity work: issue `#2996` documented `pageIdx` without `pageSize` unexpectedly capping output to 20 items instead of returning all items, and issue `#2382` documented silently missed console messages logged before attach.
  * This makes Chrome DevTools MCP an ideal validation target for **both** sides of MCPBudget: catching response bloat *and* catching silent truncation or pagination off-by-one defects.
* **Proposed workload**:
  * Launch an isolated headless Chromium instance connected to a local loopback static HTML page (`http://127.0.0.1:<port>/fixture.html`) that deterministically emits **100** numbered `console.log("msg-001: ...")` messages after page navigation.
  * Sweep `list_console_messages` across `pageSize` values of **1, 10, 25, 50, and 100** (starting at `pageIdx = 0`), and additionally paginate all pages at `pageSize = 25` (`pageIdx = 0, 1, 2, 3`) to measure both single-page scaling and total tokens required to retrieve all 100 messages.
* **Expected correctness properties**:
  * Each page returns the exact expected slice count (`pageSize`) and exact expected message identifiers (`msg-001` .. `msg-100`).
  * Across a full paginated sweep (`pageSize = 25`, `pageIdx = 0..3`), the union of retrieved messages contains all 100 expected messages with **zero missing messages** and **zero duplicates across page boundaries**.
  * Required attributes (message level `log` and deterministic message body/identifier) are preserved on every record.
* **Fixture design**:
  * A single self-contained local HTML file served over `127.0.0.1` containing an inline `<script>` that logs 100 numbered console messages on a triggered event (or post-attach navigation) so attachment timing does not drop early messages.
  * Fixed viewport, `--headless`, fresh temporary user-data-dir, and disabled network access outside loopback.
* **Setup requirements**:
  * Node.js (pinned LTS) + pinned commit/version of `chrome-devtools-mcp` + pinned headless Chromium binary.
  * Local loopback HTTP server serving the static fixture HTML page.
* **Authentication requirements**:
  * None. Zero credentials, zero API keys, zero external accounts.
* **Potential side effects**:
  * Spawns a local headless Chromium process and creates a temporary browser profile directory; exposes browser interaction tools (`navigate_page`, `evaluate_script`, etc.).
  * Mitigation: run inside an unprivileged container/sandbox with an ephemeral temp profile, network restricted to `127.0.0.1`, and an explicit allowlist limited to `navigate_page` (setup only) and `list_console_messages` (measured).
* **Relevant license**:
  * **Apache-2.0 License**.
* **Reproducibility limitations**:
  * Browser console metadata (such as internal message IDs, stack trace line numbers, or Chromium version strings) can change across Chromium releases, so both the Chromium binary version and `chrome-devtools-mcp` commit must be pinned.
  * Headless browser startup latency makes per-trial wall-clock timing noisy compared with pure in-process servers; MCPBudget's primary token/byte measurements remain deterministic once the 100 messages are emitted, provided timing is reported separately from token counts.
* **Why MCPBudget would provide useful information**:
  * Evaluates a multi-page cursor/index retrieval workflow where token cost per page, total token cost across pages, and cross-page completeness (no dropped or duplicated messages) must all hold simultaneously across server revisions.

---

## Validation readiness & next engineering prerequisites

Before running any of the three candidates in **M3 completion / M4**:

1. **Generalize the workload runner (`workload.py`)** from the single bundled `synthetic-search-v1` fixture to an explicitly configured, allowlisted local server + declarative assertion contract (supporting both `structuredContent` JSON paths and parsed text listings, plus cross-page completeness assertions).
2. **Add repeated trials & latency/measurement separation** (as designed in [docs/architecture.md](architecture.md)) so nondeterministic fields or flaky browser runs are flagged rather than averaged silently.
3. **Obtain explicit owner approval** before cloning, building, or running any third-party MCP server code, and verify each candidate inside a network-isolated container first.
