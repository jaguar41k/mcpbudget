# Launch Strategy & Draft Materials (v0.1.0)

Status: **Prepared locally only.** Nothing in this document has been published, submitted, or sent to any external maintainer or community. Obtain explicit owner approval and verify remote CI passes before publishing anything.

---

## 1. GitHub repository metadata

### Short description (116 chars)
`Correctness-aware context token regression testing and reproducible response-scaling benchmarks for MCP servers.`

### Recommended GitHub topics
`mcp`, `model-context-protocol`, `token-budget`, `context-engineering`, `regression-testing`, `benchmarking`, `ci-cd`, `python`, `llm-tools`, `developer-tools`

---

## 2. GitHub v0.1.0 release notes draft

```markdown
## MCPBudget v0.1.0

MCPBudget is an open-source CLI and regression testing framework for measuring Model Context Protocol (MCP) tool definitions and parameterized tool responses alongside declarative correctness assertions — without requiring an LLM or paid API.

**Core principle:** Reducing context consumption is only an improvement if the required information is preserved.

### Highlights

* **Discovery-only catalog inspection & regression gates (`inspect`, `snapshot`, `diff`, `check`):**
  * Connects via official MCP Python SDK (`mcp 2.3.0`) over stdio or Streamable HTTP without invoking any discovered tool.
  * Deterministic v1 snapshots with SHA-256 definition fingerprints (catching equal-token schema changes), privacy-preserving defaults (raw definitions omitted unless `--include-definitions`), atomic writes, and strict baseline compatibility checks.
  * Catalog and per-tool policies (`total_schema_tokens`, `tool_tokens`, `max_growth_tokens`, exact rational `max_growth_percent`, `allow_additions`, `allow_removals`, zero-baseline handling) with clean `0 / 1 / 2` exit codes and `--json` output.
* **Generalized correctness-aware workload engine (`workload run`, `workload diff`, `workload check`):**
  * Runs parameterized scenarios across explicitly allowlisted tools (`--allow-calls` required) with deterministic local manifests (`fixture_fingerprint`), repeated trials, warmups, separated monotonic timing (`startup_ms`, `discovery_ms`, `round_trip_ms`, `tokenization_ms`), nearest-rank percentiles, and CSV/JSON export.
  * Non-executable declarative extraction adapters (`structured_json`, `text_json` with recursive tree flattening, `text_lines`) and assertions (exact count, required fields, duplicate detection, ordered/unordered IDs, exact records, cross-page uniqueness & completeness).
  * Distinguishes `correctness` failures from `budget` violations so cheaper-but-incomplete responses fail CI.
* **First isolated real-world benchmark (`benchmarks/filesystem/`):**
  * Validated pinned upstream `@modelcontextprotocol/server-filesystem` (`2026.8.31`, `2.4.3`, and `2.4.3 --read-only`) in hardened `--network=none`, `--read-only`, non-root Docker containers across `1–500` files, 52-char filenames, and 3-level nested trees (35/35 assertions passed across 5 trials).
  * Measured exact catalog growth (`+52.87%` from `2026.8.31` -> `2.4.3`), `-37.53%` catalog reduction with upstream `--read-only`, dual `content` + `structuredContent` wire duplication (`2.46×` raw text on `directory_tree@500`), and a local experimental compact-tree variant (`synthetic=true`) cutting `directory_tree@500` serialized response tokens from `27,027` to `14,026` (`-48.10%`; raw text `-45.44%`) while passing all tree correctness assertions.

### Important caveats

* Token counts are deterministic local `tiktoken` serialization estimates (`o200k_base` / `cl100k_base`), not provider billing figures.
* Different MCP clients forward different views (`content[].text`, `structuredContent`, or complete `CallToolResult`).
* `mcp 2.3.0` buffers stdio lines and `application/json` HTTP responses before post-decode byte checks run; isolate unfamiliar external MCP servers inside containers with memory, CPU, PID, and network limits (see `SECURITY.md`).
```

---

## 3. Show HN submission draft

**Title:**
`Show HN: MCPBudget – Correctness-aware context token regression testing for MCP servers`

**Body:**
> I built MCPBudget (`v0.1.0`, MIT, Python 3.11+) to test MCP servers for response-size regressions without letting dropped or truncated records pass as "token savings."
>
> Most existing MCP token tools only audit `tools/list` schema definitions. That misses two real failure modes in production MCP servers:
> 1. **Silent response bloat with an identical schema:** a projection or formatting change adds fields to every returned record while `tools/list` stays byte-identical.
> 2. **Cheaper-but-incomplete responses:** dropping rows or truncating pagination lowers token counts and passes naive size ceilings while losing required records.
>
> MCPBudget separates discovery-only catalog budgets (`inspect`, `snapshot`, `diff`, `check`) from explicitly opt-in, allowlisted workload runs (`workload run`, `workload diff`, `workload check`) that validate declarative record assertions (exact counts, required fields, duplicate IDs, ordered/unordered IDs, nested tree paths, cross-page uniqueness) alongside local `tiktoken` serialization estimates (`o200k_base` / `cl100k_base`) and `0 / 1 / 2` CI exit codes.
>
> To test it on a real server, we ran pinned upstream `@modelcontextprotocol/server-filesystem` (`2026.8.31` and `2.4.3`) inside `--network=none --read-only` non-root Docker containers on deterministic fixtures (`1–500` files, short & 52-char filenames, nested 3-level trees):
> - Across `2026.8.31 -> 2.4.3`, per-record response text tokens stayed completely flat (`+0`), while the catalog grew `+52.87%` (`2,841 -> 4,343` tokens, `14 -> 16` tools) and protocol `2026-07-28` added a fixed `+5`-token `"resultType":"complete"` envelope field. Upstream's `--read-only` mode cuts the `2.4.3` catalog by `-37.53%` (`4,343 -> 2,713` tokens) with identical read outputs.
> - Upstream returns the full listing in both `content[0].text` and `structuredContent.content`. For `directory_tree` on 500 flat files, raw text is `11,002` tokens, escaped `structuredContent` is `13,506`, and the serialized `CallToolResult` is `27,027` (`3.00×` more than `list_directory`'s `9,021` for the same 500 filenames).
> - A clearly labeled local experimental 1-line patch removing 2-space indentation in `directory_tree` (`JSON.stringify(treeData, null, 2)` -> `JSON.stringify(treeData)`) cut serialized `CallToolResult` tokens from `27,027` to `14,026` (`-48.10%`; raw text `-45.44%`, `11,002 -> 6,003`) while passing 100% of tree correctness assertions.
>
> Caveats: these are local serialized token estimates (not provider billing), different AI clients forward different response views, and MCPBudget requires container isolation for untrusted servers because the official MCP SDK buffers single messages prior to post-decode byte limits.
>
> Repo + one-command Docker reproduction script (`./benchmarks/filesystem/reproduce.sh`): `<GITHUB_REPO_URL>`
>
> Would love critical feedback on the assertion model, measurement boundary, and which real MCP server workloads would actually earn a place in your CI.

---

## 4. Technical Reddit post draft (`r/mcp` / `r/LocalLLaMA`)

**Title:**
`Measuring MCP tool response scaling without rewarding dropped records (open-source CLI + Filesystem Server benchmark)`

**Body:**
> While building CI checks for MCP servers, we kept running into a gap: schema-only token counters catch `tools/list` bloat, but two servers with byte-identical catalogs can differ by 2–5× in response tokens — and a response-size ceiling alone will happily celebrate a bug that silently drops records.
>
> We built **MCPBudget** (`v0.1.0`, MIT, Python 3.11+, local `tiktoken`, no LLM/API keys needed):
> - Discovery-only catalog snapshots, diffs, and budget checks (`mcpbudget inspect|snapshot|diff|check`)
> - Opt-in, allowlisted workload runner (`mcpbudget workload run|diff|check --allow-calls`) pairing parameterized scaling sizes with declarative assertions (exact counts, required fields, duplicate detection, ordered/unordered IDs, nested trees, cross-page completeness)
> - Deterministic JSON/CSV reports and `0 / 1 / 2` exit codes for GitHub Actions
>
> We benchmarked pinned upstream `@modelcontextprotocol/server-filesystem` (`2026.8.31`, `2.4.3`, and `2.4.3 --read-only`) in isolated `--network=none --read-only` Docker containers across `1–500` synthetic files (`o200k_base` estimated serialized tokens, 35/35 assertions passed):
>
> - **Upstream stability:** `2026.8.31 -> 2.4.3` had `0` raw text-token regression across all 35 cells; the catalog grew `2,841 -> 4,343` tokens (`+52.87%`), and passing `--read-only` reduces it to `2,713` (`-37.53%`).
> - **Operation & representation cost (`500` flat files):** `list_directory` = `9,021` wire tokens (`4,499` text), `list_directory_with_sizes` = `14,561` wire tokens (`7,268` text), `directory_tree` = `27,027` wire tokens (`11,002` text, `13,506` `structuredContent`). Because upstream duplicates output in both `content[0].text` and `structuredContent.content`, client projection choice matters significantly.
> - **Local experimental check (clearly separate from upstream):** Changing `JSON.stringify(treeData, null, 2)` to compact `JSON.stringify(treeData)` reduced `directory_tree@500` from `27,027` to `14,026` wire tokens (`-48.10%`) and `11,002` to `6,003` raw text tokens (`-45.44%`) while preserving every path, type, parent, and depth assertion.
>
> Everything is reproducible locally via `./benchmarks/filesystem/reproduce.sh` (synthetic fixtures only, never touches host files). Honest limitations (estimated serialized tokens vs. provider billing, client projection differences, post-decode SDK buffering) are documented in `SECURITY.md` and `benchmarks/filesystem/methodology.md`.
>
> Link: `<GITHUB_REPO_URL>`

---

## 5. Constructive upstream issue / PR proposal draft for `modelcontextprotocol/servers` (`src/filesystem`)

*Do not submit without checking current open issues/PRs on `modelcontextprotocol/servers` and obtaining owner approval. Any upstream contribution must stand on its own without requiring MCPBudget.*

**Title:**
`filesystem: optional or compact JSON formatting for directory_tree reduces response tokens ~45–48%`

**Body:**
> ### Context
> In `src/filesystem/server.ts` (`@modelcontextprotocol/server-filesystem@2.4.3`), `directory_tree` formats its output with 2-space pretty-printing (`JSON.stringify(treeData, null, 2)`). When returned over MCP, the string is sent in `content[0].text` and repeated in `structuredContent.content`.
>
> ### Reproducible local measurement
> Using synthetic deterministic directory fixtures (`1` to `500` flat files, and 3-level nested trees of `10–100` files + `15` directories) measured with `tiktoken` `o200k_base` (`encode_ordinary`) on `v2.4.3`:
>
> | Fixture | View | Current (`null, 2`) | Compact (`JSON.stringify(treeData)`) | Delta |
> | --- | --- | ---: | ---: | ---: |
> | Flat 500 files | Raw `content[0].text` | 11,002 | 6,003 | **-45.44%** |
> | Flat 500 files | `structuredContent` | 13,506 | 7,005 | **-48.13%** |
> | Flat 500 files | Full serialized `CallToolResult` | 27,027 | 14,026 | **-48.10%** |
> | Nested 100 files (115 nodes) | Raw `content[0].text` | 2,607 | 1,422 | **-45.45%** |
> | Nested 100 files (115 nodes) | Full serialized `CallToolResult` | 6,477 | 3,285 | **-49.28%** |
>
> (These are local `o200k_base` estimates; actual client/model token counts depend on which content view the host forwards.)
>
> ### Proposal
> Would maintainers be open to either:
> 1. Compacting `directory_tree` JSON output (`JSON.stringify(treeData)`) by default (updating the tool description to remove `"formatted with 2-space indentation"`), or
> 2. Adding an opt-in parameter / CLI flag if human readability in raw text logs is relied upon by existing tests/users?
>
> Happy to open a minimal PR with unit tests in `src/filesystem` (no external tools or dependencies required) if maintainers confirm the preferred backward-compatibility behavior.

---

## 6. Relevant awesome lists & directories

Check each repository's contribution guidelines and category eligibility before submitting (only after `v0.1.0` is publicly released and remote CI is green):

1. `punkpeye/awesome-mcp-servers` — check whether a Testing / Developer Tools / Benchmarking section exists; skip if strictly server-only.
2. `punkpeye/awesome-mcp-clients` / MCP ecosystem tooling lists — check developer/testing utility categories.
3. `modelcontextprotocol` community newsletters (`Glama MCP Newsletter`, `MCP Newsletter`) — pitch the reproducible Filesystem Server measurement methodology rather than promotional product copy.

---

## 7. Prioritized early-adopter outreach plan

Principle: **Lead with reproducible fixes and open technical value, never cold promotional spam.**

1. **Stage 1 — Public release & self-verification (Week 1):**
   * Push to GitHub, verify Ubuntu/macOS/Windows CI green, publish `v0.1.0` GitHub Release (and PyPI once package naming is resolved), and enable GitHub Private Vulnerability Reporting.
2. **Stage 2 — Single technical write-up (Week 1–2):**
   * Publish one Show HN post and one technical `r/mcp` thread linking directly to `benchmarks/filesystem/README.md` and `reproduce.sh`. Ask specifically for independent reproductions and feedback on false positives/negatives.
3. **Stage 3 — One upstream contribution (Week 2–3, with owner approval):**
   * Check open issues/PRs on `modelcontextprotocol/servers` and, if relevant, open the constructive `directory_tree` formatting discussion above (ensuring any patch needs zero dependency on MCPBudget).
4. **Stage 4 — Follow-on real-world validations (Week 3–4, with owner approval):**
   * Validate Candidates 2 (`github/github-mcp-server` against local loopback stub) and 3 (`ChromeDevTools/chrome-devtools-mcp` against local HTML fixture) from [docs/real-world-validation.md](real-world-validation.md), incorporating early community feedback on assertion ergonomics.
