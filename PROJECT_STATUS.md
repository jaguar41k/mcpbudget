# MCPBudget project status

## Phase 4 · 0.2.0

Independent review of the release candidate on Linux x86_64 found no blocking
defects. The optional client demo passed all nine tests with SOCKS support.
Runtime requirements and workload format 2 are unchanged. See ROADMAP.md for
known limits of planning. Release checks include hosted CI on the final commit,
exact tag verification and matching distribution hashes before publication.
See [GitHub Releases](https://github.com/jaguar41k/mcpbudget/releases) for published versions.

[Tentative roadmap](ROADMAP.md) after 0.2.0 covers Developer Experience
(0.2.1), Multi-tokenizer and Context Analysis (0.3.0), Verified A/B Experiments
(0.4.0), Client-aware Delivery (0.5.0), Session Analysis (0.6.0) and possible
future Context Advisor work. Sections below are historical snapshots.

## Strict Workload Planning Phase 3.3 (local validation)

* Phase 3.2 input on f72cf5f preserved. The bounded model reproduced 731
  false accepts in 3,045 combinations with a complete collection. A partial
  constraint on another key or two incompatible ID sequences could slip
  through preflight. The corrected planner matched every case in this corpus
  and all 41,472 original pairs. See [validation limits](docs/semantic-validation.md).
* CI, source release checks and sdist tests require execution of the oracle
  and seeded properties. Hypothesis is a development dependency only.
  The first 450 generated unit cases and four local live/replay cases passed.
  Full environment logs are kept with the review snapshot outside the package.
* No version or evidence identity change. Independent acceptance, Windows,
  Linux x86_64, hosted workflows and any Phase 4 decision are outstanding.

## Strict Workload Planning Phase 3.2 (local review candidate)

* Preserved Phase 3.1 on f72cf5f. Reproduced the crossed-ID plan and tool
  call. Full lists now agree on row associations across identifier choices.
  A finite oracle found 4,888 false accepts before the change and zero
  discrepancies afterwards across 41,472 generated pairs.
* Local focused checks passed for all 18 new planning cases and 28 release
  tests. Release verification binds canonical proof bytes and checks the
  contents of both distributions against the source. Full validation logs
  and exact patches are kept outside the package for review.
* 0.2.0 is unreleased. Package and lock remain 0.1.1 pending Phase 4.
  Independent acceptance, final version, hosted CI on the final revision,
  release approvals and publication are outstanding. See the migration guide
  before using 0.1.1 tree measurements.

## Strict Workload Planning Phase 3.1 (local corrective work)

* Base `f72cf5f` on `feature/strict-workload-planning`. The review reproduced
  14 discrepancies across 23 cases. The additional name collision was
  visible in the preview when a secondary check was named `primary`.
* Shared full records now account for required ID columns, including
  unordered records. Template-key diagnostics cover `size_arg`. Plan JSON
  and text distinguish check roles. Measurement format 2 is unchanged.
* The first 16 targeted tests failed before the fixes and passed afterwards.
  Three more tests cover invalid, duplicated and unexpected identifiers
  in an unordered list keyed by another field. The independent verification
  record is kept separately from the distribution.
* No version bump, hosted CI or release. Windows and Linux x86_64 remain
  outstanding. Before upgrading from 0.1.1, regenerate both measurements
  for workloads using the changed tree projection described in the contract.

## Strict Workload Planning Phase 3 (ready for independent review)

* Separate local worktree/branch `feature/strict-workload-planning` from accepted Phase 2.1 HEAD `9ce7a4475e5e59a75cc3dd2068a602f13818c2e6`; tested SHA `a4661b0def1c9549b7f54c77f0bd644f3775babc`.
* Added offline workload plan and strict diagnostics, one immutable execution plan, call and time limits, explicit matching/normalization and optional per-page evidence. Historical fingerprints, baseline, summary, packaging and release binding remain intact.
* 401 tests passed on macOS ARM64/Python 3.11–3.14, Linux ARM64/Python 3.12, and from clean unpacked sdist. Both installed artifacts passed 21 earlier CLI cases, 8 Phase 3 cases, and the 0/1/1/2 gate. See the [Phase 3 report](PHASE-3-REPORT.md).
* Independent review is pending. No remote push, merge, tag, release, or publication. Windows, Linux x86_64, and hosted CI were not tested.

## Reliability Phase 2.1 (ready for independent re-acceptance)

* Separate local worktree/branch `fix/reliability-phase-2-corrective` from Phase 2 HEAD `0c57682834da5e6b1ced53b933e568cc8e9761d7`; tested implementation SHA `54477481aec213ac3bd18ee6bfdf02e442520a01`.
* Corrected JSON-only missing subcommands and prevalidated all Federal Regulations positive plans and both inspection catalogs. Negative benchmark reasons, historical summary bytes, Phase 1 baseline/fingerprints, packaging and release binding are unchanged.
* 377 tests passed on macOS ARM64/Python 3.11–3.14, Linux ARM64/Python 3.12, and from clean unpacked sdist. The wheel and sdist separately passed 21 installed JSON/text CLI contract cases and the live/offline 0/1/1/2 gate. See the [corrective report](PHASE-2-CORRECTIVE-REPORT.md).
* Independent Phase 2 input files were unavailable; the three failure scenarios were reconstructed and replayed on the exact Phase 2 HEAD. Independent re-acceptance remains pending; no Phase 3, remote push, merge, tag, or release.

## Reliability Phase 2 (ready for independent review)

* Separate local branch `fix/reliability-phase-2` starts at independently reviewed `25e69b5de675229df54ad0ff52a9046055805b90`; tested implementation SHA `2531afd99e138acc905dd3a308e634b2b6209d9e`.
* CLI JSON usage, self-contained sdist tests, SHA/tag-bound release verification and cause-aware historical benchmark checks are complete. No new runtime dependencies, Phase 1 baseline/fingerprints unchanged.
* 326 tests passed on macOS/Python 3.11–3.14 and Linux arm64/Python 3.12. All 326 also passed from an unpacked sdist. Both installed artifacts passed live/offline CLI and negative controls. See [the Phase 2 report](PHASE-2-REPORT.md).
* Windows, hosted CI and remote release protections were not tested. No push, tags, publication, release, or release workflow execution.

## Reliability Phase 1 (independently verified with non-blocking findings)

* **Active local review branch:** `fix/reliability-phase-1` from audited `6537b72cb5203eb65c9e5e16829c78dcc72d72cb`; implementation and tests at `586c3cdeede9dc598f712ea934817ebb1faf75ef`. Original branches and remotes were not changed.
* Fixed scalar channel validation, workload argument preflight, non-overwriting tree projection, and a live CI workload comparison against its own reviewed reference. Local negative controls returned 0/1/1/2 as designed.
* Full suite: 266 passing on each of macOS Python 3.11–3.14. Lock, Ruff, Mypy, staged secret scan, wheel/sdist builds, and clean installed CLI smoke tests passed. See [the Phase 1 report](PHASE-1-REPORT.md).
* **Phase 1 release considerations:** hosted CI and regeneration of both format 2 artifacts for any workload that flattens trees. Nothing was pushed, merged, tagged, or published.

## Previous stable release and experiment

* **Published stable release (`main` = `07c8ae7862e983fce5b6c180e08667b0462592d1`, tag `v0.1.1`):** Publicly live on GitHub (`https://github.com/jaguar41k/mcpbudget/releases/tag/v0.1.1`) and PyPI (`https://pypi.org/project/mcpbudget-cli/0.1.1/`). `mcpbudget-cli==0.1.0` has been yanked on PyPI; public notice updated at [Issue #1](https://github.com/jaguar41k/mcpbudget/issues/1).
* **Previous local experimental branch (`exp/post-release-validation`, unpushed, untagged, unmerged):** Post-release product validation based directly on stable `v0.1.1` `main` (`07c8ae7`). Core `src/mcpbudget/` and workload format 2 semantics are **100% unmodified** (`git diff main -- src/` is empty). The existing unaudited Advisor branch remains unmerged.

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
