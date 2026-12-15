# MCPBudget project status

Updated 2026-12-15.

* **Published stable release (`main` = `07c8ae7862e983fce5b6c180e08667b0462592d1`, tag `v0.1.1`):** Publicly live on GitHub (`https://github.com/jaguar41k/mcpbudget/releases/tag/v0.1.1`) and PyPI (`https://pypi.org/project/mcpbudget-cli/0.1.1/`). `mcpbudget-cli==0.1.0` has been yanked on PyPI; public notice updated at [Issue #1](https://github.com/jaguar41k/mcpbudget/issues/1).
* **Active local experimental branch (`exp/post-release-validation`, unpushed, untagged, unmerged):** Post-release product validation based directly on stable `v0.1.1` `main` (`07c8ae7`). Core `src/mcpbudget/` and workload format 2 semantics are **100% unmodified** (`git diff main -- src/` is empty). The existing unaudited Advisor branch remains unmerged.

## Post-release validation work on `exp/post-release-validation`

1. **Public Issue #1 updated:** Preserved the historical `v0.1.0` correctness warning, documented `v0.1.1` publication and `v0.1.0` PyPI yank, and added direct GitHub Release / PyPI links, mandatory regeneration of both workload artifacts, CI cache invalidation, and negative-control instructions.
2. **Federal Regulations case study (`benchmarks/federal-regulations/`, read-only study of `cyanheads/federal-regulations-mcp-server#102`):**
   * Pinned unmodified upstream `@cyanheads/federal-regulations-mcp-server@0.7.0` (`166e6b7b60190746d984cfdc61cebc016d1e66be`, `per_page=100`) vs. clearly labeled local experimental patch (`per_page=1500`, `synthetic = true`, NOT upstream) inside hardened `--network=none --read-only` Docker containers replaying identical deterministic synthetic Federal Register API fixtures (`131` public-inspection filings; `1,051` open-comment documents).
   * Verified completeness, uniqueness, cross-page uniqueness, and exact record equality across both strategies with `MCPBudget 0.1.1` (`benchmark_version = 2`), measured total & peak single-call tokens/bytes/calls/latency across all three views, and verified 4 automated negative controls (`missing` & `duplicate` records failing closed with exit `1`).
   * Zero outreach sent to upstream maintainers.
3. **Client-aware pre-API capture prototype (`examples/client_aware_demo/`, `tests/integration/test_client_aware_demo.py`):**
   * Added `openai-agents==0.27.0` strictly under `[dependency-groups] client-demo` (core `[project.dependencies]` untouched).
   * Captures actual outbound HTTP `POST /v1/responses` payloads emitted by `openai-agents==0.27.0` before model API dispatch alongside MCP wire metrics, keeping full MCP result, text content, structured content, actual forwarded tool-output estimate, and provider-reported usage (`null` when unmeasured) strictly distinct.
   * Quantifies repeated conversation-history transmission across sequential model requests (`2.00×` cumulative amplification on 3 paginated turns vs. `1.00×` on 1 single call), preserves privacy by default (`store_raw_payloads = false`, SHA-256 digests only), and adds 8 positive and negative regression tests (including unobserved forwarding → `null`, sensitive canary non-leakage, `isError=True` overriding `use_structured_content=True`, and malformed usage rejection).

## Outstanding risks & boundaries

* **Experimental branch only:** `exp/post-release-validation` is local only — not pushed, not merged to `main`, and not part of any release.
* **Synthetic vs. live boundaries:** Both the Federal Regulations replay fixture and client-aware demo use deterministic synthetic data; loopback latency ≠ WAN latency, and local `tiktoken` estimates ≠ provider billing or prompt-cache discounts.
* **Format 2 and `SECURITY.md` boundaries unchanged:** Pre-decode SDK buffering (`mcp 2.3.0`) still requires OS/cgroup limits on both client and server processes for untrusted servers; offline workload validation does not cryptographically authenticate files.
