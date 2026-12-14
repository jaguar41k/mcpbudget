# MCPBudget project status

Updated 2026-12-15. The active milestone is the **MCPBudget `v0.1.1` corrective release** integrated into `main` from the independently approved hotfix candidate `hotfix/correctness-v0.1.1-final` (`663a8b32100c4f2b2d937610eeeb75d2ae928039`), preserving the post-`v0.1.0` documentation and onboarding improvements (`9b9ed9d`) and excluding unrelated feature-branch work.

* **Product brand / GitHub repository / PyPI package / CLI & import namespace:** `MCPBudget` / `https://github.com/jaguar41k/mcpbudget` / `https://pypi.org/project/mcpbudget-cli/` / `mcpbudget`.
* **Public known-issue notice for `v0.1.0`:** Published at [Issue #1](https://github.com/jaguar41k/mcpbudget/issues/1).
* **Remote CI on approved candidate (`663a8b32100c4f2b2d937610eeeb75d2ae928039`):** Passed across full `CI` matrix (Ubuntu 3.11–3.14, macOS 3.12 & 3.14, Windows 3.11/3.12/3.14, lint/typecheck, secret scan) and `Context budget` (`catalog`, `workload`).

## Correctness boundary (`v0.1.1`)

The independent acceptance review confirmed workload [Format 2](docs/workload-contract.md), which jointly versions the assertion, extraction, composition, and aggregation engines:

* **Mandatory regeneration:** **All format 1 (`benchmark_version = 1`) baselines and candidates must be regenerated**, even with matching fingerprints. Invalidate old CI caches. See the [migration guide](docs/workload-migration.md) for the operator procedure and negative controls.
* **Key guarantees:** Rejects format 1 / unknown versions with exit `2`; validates both sides against the deterministic execution plan; enforces recursive type-aware JSON comparison (`true != 1`, `false != 0`, `1 != 1.0`, `-0.0 != 0.0`) with finite binary64 decoding semantics; checks per-trial invariants, required identifiers, unconditional `expected_total_ids`, and conflicting shared projections before server startup; and conservatively reserves case- and Unicode-normalization-equivalent output paths while protecting directories and input files.
* **Scope boundary:** Experimental feature-branch work (`demo`, Context Advisor, Markdown summaries, Memory benchmark) remains excluded from `v0.1.1`. Historical `v0.1.0` Git tag, GitHub Release, and Filesystem benchmark archives remain intact.

## Release & verification status

* **Hotfix branch remote CI (`663a8b3`):** `CI` (`49422518984`) and `Context budget` (`49422519007`) both succeeded across Linux, macOS, and Windows.
* **Main branch integration:** Merging `hotfix/correctness-v0.1.1-final` into `main` preserves `9b9ed9d` onboarding/launch docs with zero code or test diff against `663a8b3`, followed by remote CI verification on `main`, `v0.1.1` release publication, post-release clean-environment verification, and `v0.1.0` yanking on PyPI.

## Remaining operational limitations

* **Offline verification trust boundary:** Structural validation cannot cryptographically authenticate externally supplied workload JSON files or replay assertions on omitted response bodies; only reuse format 2 measurements from trusted, immutable producers.
* **Configured arguments in workload JSON:** Workload JSON artifacts persist configured `canonical_arguments` for contract verification. Use synthetic, non-sensitive arguments only. A digest-only argument format is deferred.
* **Pre-decode SDK buffering (`mcp 2.3.0`):** Post-decode size checks do not protect against pre-decode memory exhaustion in the MCPBudget client process; enforce OS/cgroup memory and runtime bounds on both the MCPBudget client process and external server containers when evaluating unfamiliar servers (see [SECURITY.md](SECURITY.md)).
