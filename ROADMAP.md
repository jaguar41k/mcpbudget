# Roadmap

## v0.3.0

Verified A/B, standalone demo, workload verification summaries and catalog
stability are included in 0.3.0. See the [changelog](CHANGELOG.md).

## v0.2.0 — released

[0.2.0](https://github.com/jaguar41k/mcpbudget/releases/tag/v0.2.0) ships strict workload
planning, format 2 evidence checks and reproducible release verification.

## Product direction

Help reviewers decide whether a server change reduces estimated context
while preserving the records and values their application requires. Show
whether the measurements are comparable, which properties were tested and
how the current budget affected the decision.

The [Inspector comparison](docs/inspector-comparison.md) and
[four additional CLI trials](docs/competitors-ru.md) inform this plan.
Catalog budgets, schema diffs, field assertions and load baselines already
exist. Our first hypothesis to test is whether a single report combining
these specific response checks with comparable costs saves a maintainer
work over replay plus a custom token counter.

## Phase 5 · Workload verification

See the [technical specification and acceptance matrix](docs/phase-5-spec-ru.md).
The 0.3.0 CLI includes the work through 5.3. External user trials remain open.

| Priority | Deliverable | Evidence required |
|---|---|---|
| P0 · 5.0 | Pin the 0.2.0 behavior and document the shortest locked checks | Two contracts, initial CLI snapshots, same-size substitution and typed JSON controls |
| P0 · 5.1 | Explain configured, observed and unchecked properties for each size and projection | A count-only pass explicitly leaves values unverified. Missing evidence cannot imply success |
| P0 · 5.2 | Render one check decision as a Markdown PR summary and provide a CI recipe | Correct and invalid reductions, bad reference, budget-only replay at a boundary, live/offline agreement |
| P1 · 5.3 | Demonstrate a complete regression check from an installed wheel | Actual CLI output, reasons and exit codes checked outside the source tree |
| P1 · 5.4 | Validate a second workload and collect user feedback | Pagination, secondary checks and multiple sizes. Record where maintainers still need custom scripts |

Keep ordinary plan version 1 and evidence format 2 compatible.

Start with a CI recipe. Package a reusable GitHub Action only after two
workloads demonstrate common requirements and users need reuse. The recipe
must detect missing reports and preserve non-zero exits. Defer general init
and doctor commands until user trials identify specific onboarding failures.

## Phase 6 · Catalog stability

The [catalog stability check](docs/catalog-stability.md) observes changes
within a process and across fresh starts. The command uses reviewed stdio
configuration and an explicit blocking policy. The local server checks do not replace the Phase 5.4 user sessions.

## Verified A/B

[Verified A/B v1](docs/verified-ab.md) compares manifest-backed workloads.
Changing the representation of the extracted records requires a separate design.

## Research and next milestones

### Phase 7.0 · Delivery feasibility study

The experimental lab uses two reference clients to compare a single tool
result with the serialized outgoing request. Reuse its fixtures to test
measurement profiles and A/B comparisons. Keep client observations separate
from format 2 evidence. Evaluate adoption in two independent applications
before committing to a client delivery interface or changing the release plan.

### 0.4.0 — explain measured differences

A local review candidate now evaluates optional TextContent fragmentation and
one or two tokenizers on the same observed A/B response; see
[Explain cost](docs/explain-cost.md). Independent acceptance and release are
separate. Evaluate further diagnostics only from comparable observations.
Evaluate text_json_blocks, TextContent fragmentation and multiple tokenizers
on the same observed response. Report overlapping views separately. Distinguish
catalog estimates from response measurements. Only add resources/read or
prompts/get for a demonstrated workload with explicit execution permissions.

### Later research

- **0.5.0 — Client-aware delivery.** Compare SDK estimates with observed client
  forwarding. Keep provider usage separate.
- **0.6.0 — Session analysis.** Study repeated context and history costs on
  fixed sequences. Reuse compatible traces where practical.
- **Future — Context Advisor.** Require reproducible experiments for each
  recommendation. Revisit after paired checks have been used on real changes.

## Decisions to revisit

Defer a catalog directory, client-wide configuration scanner, automatic
compression, proxy, general GUI, load generator, OAuth manager and generic
schema replay. Start interoperability with recipes. A third-party JSON
result alone cannot establish format 2 trial evidence. Revisit priorities
if another tool combines typed expected results, response budgets and offline
policy checks, or if a small script meets the same needs more easily.

## Correctness backlog

Investigate bounded detection of repeated ordered partial values against
an unordered full collection without fixed positions. The two-row example
in [semantic validation](docs/semantic-validation.md) passes planning and
fails at runtime. Also track joins of partial relations across several IDs.
Neither case justifies assuming general satisfiability in 0.2.0.
