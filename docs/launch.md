# Post-Launch Discoverability & Adoption Kit (`v0.1.0`)

Status: **Prepared locally only.** Nothing in this document has been posted, submitted, or emailed externally. Obtain explicit owner approval before publishing to any community or list.

---

## 1. Repository discoverability audit & recommendations

Current GitHub state (`https://github.com/jaguar41k/mcpbudget`, inspected 2026-12-15):
* **Visibility:** Public; CI (`ci.yml`, `context-budget.yml`, `publish-pypi.yml`) all green on `f9b51d9`.
* **Current description:** `Correctness-aware context regression testing and reproducible token benchmarks for MCP servers.`
* **Current homepage:** *(empty)*
* **Current topics (10):** `ai-agents`, `benchmarking`, `context-engineering`, `developer-tools`, `llm`, `mcp`, `model-context-protocol`, `python`, `regression-testing`, `tokenization`

### Recommended GitHub settings updates

* **SEO-friendly description (109 chars — action-oriented & searchable):**
  `Catch MCP token regressions in CI with local tiktoken budgets and declarative correctness assertions.`
* **Homepage URL:**
  `https://pypi.org/project/mcpbudget-cli/`
* **Recommended GitHub topics (12):**
  `mcp`, `model-context-protocol`, `mcp-server`, `context-engineering`, `token-budget`, `regression-testing`, `benchmarking`, `ci-cd`, `python`, `cli`, `developer-tools`, `ai-agents`
* **GitHub Discussions:** Consider enabling **Discussions** (`Settings -> General -> Features -> Discussions`) for benchmark proposals and Q&A once external traffic arrives.

### Recommended GitHub Social Preview (`1280 × 640` PNG)

Upload under `Settings -> General -> Social preview`:
* **Canvas:** Dark slate `#0d1117` with `#30363d` hairline border (readable on X, HN, Reddit, Slack, and Discord embeds).
* **Left 60%:**
  * Wordmark: `MCPBudget` (`v0.1.0` pill, `pip install mcpbudget-cli` monospace strip).
  * Headline: **Catch MCP token regressions before they reach production.**
  * Subline: *Less context is only better when the required information is preserved.*
* **Right 40%:** Compact terminal card showing the 3 synthetic outcomes at limit 100 (`baseline: 3,943 tok PASS`, `inflated: 10,643 tok FAIL budget`, `missing: 3,904 tok FAIL correctness`) plus a teal metric badge (`-48.10%` measured in local Filesystem Server compact-JSON experiment, `35/35 assertions passed`).

### Clear contribution entry points & beginner-friendly issue proposals

*Do not open artificial placeholder issues just to pad activity. Open these only as genuine tracked roadmap items you intend to accept PRs for:*

1. **`feat(cli): add zero-config mcpbudget demo command`** (`good first issue`, `dx`) — Implement [docs/demo-command-proposal.md](demo-command-proposal.md) so new users can run `mcpbudget demo` right after `pip install mcpbudget-cli` without creating a `workload.toml` file.
2. **`feat(cli): add mcpbudget init to scaffold discovery-only mcpbudget.toml`** (`good first issue`, `dx`) — Generate a commented starter `mcpbudget.toml` for stdio or Streamable HTTP servers with safe default budgets.
3. **`feat(reporting): add Markdown summary output for GitHub Actions job summaries`** (`good first issue`, `ci`) — Add a concise Markdown table renderer for `check`, `diff`, and `workload diff` suitable for `$GITHUB_STEP_SUMMARY` or PR comments while preserving compact `--json` stdout.
4. **`benchmarks: add isolated real-world workload for Candidate 2 (local stubbed GitHub MCP or Chrome DevTools MCP)`** (`help wanted`, `benchmarks`) — Follow the synthetic-fixture, `--network=none` container methodology in `benchmarks/filesystem/` and [docs/real-world-validation.md](real-world-validation.md).

---

## 2. Launch drafts

All drafts follow three rules:
1. Lead with concrete, reproducible engineering measurements—never "please star this repo."
2. Clearly disclose that **MCPBudget currently measures and detects regressions; it does not automatically optimize or rewrite MCP server traffic.**
3. Respect each community's verified submission guidelines.

### A. Show HN submission

*Verified HN Show HN rules: Title must start with `Show HN:`, plain and specific, no hype/exclamation marks; must be something people can immediately try (`pip install mcpbudget-cli` + 60-second standalone demo); author should write/edit in their own voice, stay present to answer questions, and never solicit upvotes.*

**URL:** `https://github.com/jaguar41k/mcpbudget`

**Title:**
`Show HN: MCPBudget – Correctness-aware token regression testing for MCP servers`

**First comment (post immediately after submitting, adapted in your own voice):**
> Hi HN — I built MCPBudget (`pip install mcpbudget-cli`, MIT, Python 3.11+) after noticing a gap when testing MCP servers in CI: schema-only token counters only check `tools/list`, and naive response-size caps can pass when a bug silently drops records.
>
> MCPBudget separates discovery-only catalog checks (`inspect`, `snapshot`, `diff`, `check`) from explicitly opted-in, allowlisted workload runs (`workload run|diff|check --allow-calls`) that validate declarative record assertions (exact counts, required fields, duplicates, ordered/unordered IDs, nested trees, cross-page completeness) alongside local `tiktoken` serialization estimates—no LLM calls or API keys needed.
>
> To test it on a real upstream server, I ran pinned releases of the official `@modelcontextprotocol/server-filesystem` (`2026.8.31`, `2.4.3`, and `2.4.3 --read-only`) inside `--network=none --read-only` non-root Docker containers across deterministic fixtures (`1–500` files, 52-char names, 3-level nested trees):
> - Across `2026.8.31 -> 2.4.3`, read response text tokens stayed completely flat (`+0`), while the tool catalog grew `+52.87%` (`2,841 -> 4,343` tokens, `14 -> 16` tools). Upstream's `--read-only` mode cuts the `2.4.3` catalog by `-37.53%` (`4,343 -> 2,713` tokens) with identical read responses.
> - Upstream populates both `content[0].text` and `structuredContent.content`. On 500 flat files, `directory_tree` is `27,027` estimated serialized `CallToolResult` tokens (`11,002` raw text, `13,506` escaped `structuredContent`)—`3.00×` more than `list_directory` (`9,021`).
> - In a clearly labeled local experimental modification to `2.4.3` changing `JSON.stringify(treeData, null, 2)` to `JSON.stringify(treeData)`, `directory_tree@500` dropped from `27,027` to `14,026` tokens (`-48.10%`; raw text `-45.44%`, `11,002 -> 6,003`) while passing all 35/35 configured tree assertions.
>
> Important disclosures: MCPBudget currently measures and gates regressions—it does not automatically optimize MCP traffic. Token counts are local `tiktoken` estimates over canonical JSON (not provider billing), different MCP clients forward different views of `CallToolResult`, and evaluating untrusted servers still requires OS/container memory and network limits on both the server and the MCPBudget client process because the official MCP SDK buffers single messages prior to post-decode size checks.
>
> You can try the 3-case synthetic demo in ~60 seconds without cloning (`pip install mcpbudget-cli`, write a 5-line `workload.toml`, run `mcpbudget benchmark -c workload.toml --allow-calls`), or reproduce the full Docker Filesystem Server benchmark with `./benchmarks/filesystem/reproduce.sh`.
>
> I'd really appreciate critical feedback on the declarative assertion model, what response formats trip you up in real MCP servers, and whether a zero-config `mcpbudget demo` command would help onboarding.

---

### B. Reddit technical discussion post (`r/mcp` / `r/LocalLLaMA`)

*Community check: `r/mcp` welcomes technical benchmarks and open-source MCP tooling posts with concrete measurements and honest caveats; avoid cross-posting rapidly or promotional language.*

**Title:**
`Measured the official Filesystem MCP Server across 1–500 files: 2-space JSON indentation accounts for ~45–48% of directory_tree tokens`

**Body:**
> While building CI regression tests for MCP servers, I ran into two problems that schema-only token counters miss:
> 1. Two server revisions with byte-identical `tools/list` schemas can differ by 2–3× in runtime response tokens.
> 2. A naive token ceiling passes when a bug silently truncates pagination or drops rows—looking like a "token savings" win while breaking callers.
>
> I built an open-source CLI called **MCPBudget** (`pip install mcpbudget-cli`, MIT, Python 3.11+, local `tiktoken`, no LLM/API keys) to pair token budgets with declarative correctness assertions (`count`, `required_fields`, duplicate detection, ordered/unordered IDs, nested trees, cross-page uniqueness) and `0 / 1 / 2` CI exit codes. To be clear upfront: it **measures and catches regressions**—it does not automatically optimize or proxy MCP traffic.
>
> Here is what it measured on pinned releases of the official `@modelcontextprotocol/server-filesystem` (`2026.8.31`, `2.4.3`, and `2.4.3 --read-only`) inside `--network=none --read-only` Docker containers across deterministic synthetic fixtures (`1–500` files, 35/35 assertions passed across 5 trials):
>
> * **Official `--read-only` flag (`2.4.3`):** Cuts tool catalog tokens from `4,343` to `2,713` (**-37.53%**, 16 -> 10 tools) with **0%** change in read responses.
> * **Upstream `2026.8.31 -> 2.4.3`:** Per-record read text tokens were completely flat (`+0`); catalog grew `2,841 -> 4,343` (`+52.87%`, 14 -> 16 tools).
> * **Operation & representation cost (`500` flat files, `o200k_base`):** Upstream sends full output in both `content[0].text` and `structuredContent.content`. `directory_tree` costs `27,027` full `CallToolResult` tokens (`11,002` raw text, `13,506` `structuredContent`) vs. `9,021` (`4,499` raw text) for `list_directory`.
> * **Local experimental check (NOT upstream):** Replacing `JSON.stringify(treeData, null, 2)` with `JSON.stringify(treeData)` on `2.4.3` cut `directory_tree@500` from `27,027` to `14,026` serialized tokens (**-48.10%**) and raw text from `11,002` to `6,003` (**-45.44%**) while passing all configured tree assertions.
>
> Caveats: these are local serialized `tiktoken` estimates (not provider billing), different MCP hosts forward different subsets of `CallToolResult`, and untrusted servers require container + client memory isolation due to official MCP SDK pre-decode buffering.
>
> Repo + full raw JSON/CSV artifacts + one-command Docker reproduction (`./benchmarks/filesystem/reproduce.sh`): https://github.com/jaguar41k/mcpbudget
>
> Curious what MCP servers people are seeing the worst runtime response bloat on—happy to prioritize the next isolated benchmark harness around real pain points.

---

### C. GitHub Discussions / Release introduction

**Title:** `Introducing MCPBudget v0.1.0 — Correctness-aware token regression testing for MCP servers`

**Body:**
> MCPBudget `v0.1.0` is now published on PyPI (`pip install mcpbudget-cli`) and GitHub Releases.
>
> **Why this exists:** Less context is only better when the required information is preserved. MCPBudget pairs local `tiktoken` token budgets with non-executable declarative correctness assertions so CI catches both response bloat behind unchanged schemas and cheaper responses that drop or duplicate records.
>
> **What `v0.1.0` does (and doesn't do):**
> * **Does:** Discovery-only catalog snapshots/diffs/checks (`inspect`, `snapshot`, `diff`, `check`), opt-in allowlisted workload runs with declarative assertions and repeated-trial timing (`workload run|diff|check`), clean `0 / 1 / 2` CI exit codes, and reproducible JSON/CSV reports.
> * **Does not (yet):** Automatically optimize or rewrite MCP responses at runtime, or replace OS/container isolation when running untrusted MCP servers (see `SECURITY.md`).
>
> **Reproducible Filesystem Server findings (`benchmarks/filesystem/`):**
> * Official `--read-only` flag on `@modelcontextprotocol/server-filesystem@2.4.3`: **-37.53%** catalog tokens (`4,343 -> 2,713`) with identical read outputs.
> * Local experimental compact JSON edit to `directory_tree` (`synthetic=true`): **-48.10%** full serialized tokens (`27,027 -> 14,026`) and **-45.44%** raw text tokens (`11,002 -> 6,003`) on 500 files with 35/35 assertions passing.
>
> Feedback welcome on:
> 1. Additional declarative response-extraction adapters you need for your servers.
> 2. Candidate MCP servers for the next reproducible benchmark harness.
> 3. Onboarding friction (we're tracking a zero-config `mcpbudget demo` command in `docs/demo-command-proposal.md`).

---

### D. Verified awesome-list submission draft

*Community eligibility check (verified 2026-12-15):*
* **`punkpeye/awesome-mcp-devtools` — ELIGIBLE (`## Testing Tools` section):** Dedicated to MCP SDKs, devtools, and testing utilities. Matches exact bullet format (`- [Name](url) 🐍 - Description`).
* **`punkpeye/awesome-mcp-servers` — DO NOT SUBMIT:** Strictly for installable MCP servers (requires a Glama MCP server listing backlink). MCPBudget is a CLI regression-testing tool for MCP servers, not an MCP server itself.

**Draft PR entry for `punkpeye/awesome-mcp-devtools` (under `## Testing Tools`, alphabetical order):**
```markdown
- [MCPBudget](https://github.com/jaguar41k/mcpbudget) 🐍 - Correctness-aware context token regression testing and reproducible response-scaling benchmarks for MCP servers in CI (local `tiktoken`, declarative assertions, `0/1/2` exit codes).
```

---

### E. Short benchmark-focused announcement (X / Bluesky / LinkedIn / MCP newsletters)

> Benchmarked the official MCP Reference Filesystem Server (`v2.4.3`) across 1–500 synthetic files in isolated `--network=none` Docker containers using MCPBudget (`pip install mcpbudget-cli`):
>
> • Official `--read-only` cuts tool catalog tokens **-37.53%** (`4,343 -> 2,713` `o200k_base`) with 0% change to read responses.
> • A local experimental 1-line compact-JSON edit to `directory_tree` (`JSON.stringify(treeData)`) cut 500-file serialized responses **-48.10%** (`27,027 -> 14,026`; raw text **-45.44%**) while passing all 35/35 tree correctness assertions.
>
> MCPBudget measures & gates MCP context regressions in CI (no auto-optimization, no LLM calls—local `tiktoken` estimates + declarative record assertions so dropped rows fail instead of looking like "token savings").
>
> Full data & Docker reproducer: https://github.com/jaguar41k/mcpbudget/blob/main/benchmarks/filesystem/README.md
