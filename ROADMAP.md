# Roadmap

## v0.2.0 — Stable Release

Strict workload planning, format 2 evidence checks and reproducible release verification.

## Tentative directions after 0.2.0

These are proposals, subject to validation and scheduling.

- **v0.2.1 — Developer Experience.** Review configuration reuse, empty server
  versions, onboarding, empty-result guidance and a reusable GitHub Action.
- **v0.3.0 — Multi-tokenizer and Context Analysis.** Evaluate text_json_blocks,
  TextContent fragmentation, versioned measurement profiles and explicit
  serialization semantics on one observed response.
- **v0.4.0 — Verified A/B Experiments.** Define semantic equivalence and
  explicit variant comparisons while preserving strict baseline checks.
- **v0.5.0 — Client-aware Delivery.** Validate client-aware measurement against
  observed SDK forwarding. Keep provider usage separate.
- **v0.6.0 — Session Analysis.** Explore fixed sequences and history costs.
- **Future — Context Advisor.** Investigate evidence-based diagnostics.
  Evaluate resources/read and prompts/get separately with explicit permissions.

## Correctness backlog

Investigate bounded detection of repeated ordered partial values against
an unordered full collection without fixed positions. The two-row example
in [semantic validation](docs/semantic-validation.md) passes planning and
fails at runtime. Also track joins of partial relations across several IDs.
Neither case justifies assuming general satisfiability in 0.2.0.
