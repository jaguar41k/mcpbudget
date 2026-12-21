# Correctness recovery design for workload format 2

## Decision boundary

Only workload check grants a comparison PASS. It needs a valid plan, two
compatible, complete measurements under that plan, successful primary,
secondary, cross-page and requested channel checks in **every** measured
trial on both sides, and satisfaction of every applicable current budget.
Exit 1 denotes observed failure, including an incorrect reference or undefined
cost per useful record under a cap. Exit 2 denotes invalid inputs, unsupported
semantics, absent evidence, incompatibility or execution failure.

* run loads TOML and manifest, checks paths and compiles the plan before
  discovery. It measures each planned call after warmups. Its verdict covers
  correctness and absolute caps only. Growth requires a reference.
  Warmups enforce timeouts, complete successful tool responses and response
  size limits. Extraction may raise a format error, but warmups do not
  produce assertion, channel parity, or budget evidence. Those verdicts use
  measured repetitions only.
* Live check validates the baseline before execution. Fresh reports pass
  through the same schema and plan gate as loaded reports before output.
* Offline check validates both files against the plan. It never calls tools
  or replays predicates on missing bodies. Both check paths compute policy
  anew from counts, ignoring old policy outcomes. JSON and CSV exports are
  measurements. The comparison and exit code carry the check decision.
* diff checks file structure and pair compatibility without a TOML. It has
  no policy verdict: exit 0 does not imply budgets passed. It can describe
  pairs of compatible historical artifacts; differing extraction fingerprints
  still prohibit comparison. Discovery and the separate demo benchmark cannot
  supply workload evidence.

## Identity and trust

The required integer benchmark_version 2 jointly versions extraction,
assertion, composition and aggregation. Bump for incompatible changes to the common artifact meaning, even
without a schema change. A scoped extraction behavior change can instead
invalidate that extractor's fingerprint; the tree projection below is
such a change. Only a fresh run creates this evidence.
Reject v1, missing and unknown versions on either side. Archive historical
measurements and invalidate both CI caches. No flag conversion is sound.

Identity includes server and fixture identity, transport, fixture digest,
encoding and measurement scheme, allowed tool set, repetitions and warmups,
ordered scenarios, tools, sizes and expanded calls, canonical extractors,
assertions with defaults, selected manifest entries, named secondary checks
and parity policy. Canonical JSON sorts object keys and preserves array order.
Reject ambiguous line prefixes. The argument preflight checks the final ordered call sequence of each size
before execution or offline validation. An explicit duplicate opt-in does
not change call identity. Server revisions, SDK and protocol versions
may differ and must be visible. Connection details and operational timeouts
do not identify the logical workload. Budgets are replaceable policy.

Inline and manifest predicates form a conjunction. Reject null assertion
slots, incompatible duplicate definitions, inconsistent cardinalities,
IDs and contradictory record requirements before calls. Missing fields
inherit. Null within an expected record remains data.

Equality is recursive on decoded JSON values. Distinguish bool, integer
and finite binary64 including the sign of floating zero. Integer zero has
one value. Compare strings by code point. Decimal spellings may collapse
before comparison or hashing, including in the SDK. No wire precision claim.

## Verifiable evidence

Keep bounded per-trial metrics and record counts without response bodies.
Recompute nearest-rank medians, extrema, minimum valid count, success,
step deltas, displayed ratios and optional timing summaries. Match every
scenario and size once, check sample coverage, stability implications,
catalog coverage, call shape and derivable cardinalities for successful
trials including secondary checks. Use unrounded counts for policy. Reject
inconsistent flags even if the top-level result appears coherent.

Channel checks are performed for each live call. Format 2 records only
aggregate trial metrics: a parity-only JSON channel may have as few as one
structured byte per call, whereas the structured array adapter requires at
least two. Both require positive aggregate token evidence for the number of
calls. These bounds cannot reconstruct per-call contents from saved totals.

Only use measurements from trusted, immutable producers. Offline validation
cannot authenticate a file, recover discarded response values, prove content
stability, or identify the actual remote endpoint. A coordinated forgery or
a wrong fixture declaration can satisfy every structural constraint.

### Shared projections

After resolving each size, group primary and additional checks by effective
extractor options. Disjoint paths or adapters remain independent. Reject
incompatible counts before startup. For a required nonempty list also check
shared field constraints, ordered positions and identifiers on the same
column. A full record must include every identifier field required by
any check on the projection, including ID lists, uniqueness across pages
and unordered exact records. An unordered list constrains the multiset
of identifiers in another column without imposing its storage order.
All complete lists on that projection must agree on entire rows, including
the associations between identifiers and other values. Ordered lists agree
by position. When an unordered full list exists, its required unique key
can index every complete list without assigning positions to unordered rows.
This preserves multiplicity. Repeated rows remain possible in ordered lists
when no uniqueness rule applies. Partial lists retain listed-field semantics.
A complete collection also supplies the rows for unordered partial checks
on other keys. A full ordered list or a complete sequence of distinct IDs
can fix their positions. The planner then checks the other constraints against
that order. Without a determined order, only necessary conditions apply.
No general satisfiability guarantee is implied. See the [finite reference
model and an example of a partial cycle](semantic-validation.md).

Tree projection now reserves its computed output names and fails on
collisions rather than overwriting source fields. The effective names and
the no-overwrite policy are in the extraction fingerprint. This invalidates
pre-change tree measurements under `workload check`, including trees in
secondary checks, without migrating their missing evidence or changing
unrelated format 2 fingerprints. Regenerate both sides from the actual
fixture. `workload diff` remains descriptive and gives no PASS verdict.

### Optional page evidence and semantic modes

An opt-in `expected_page_counts` assertion adds `page_record_counts` to each
measured trial using it. Participating secondary checks add named vectors in
`secondary_page_record_counts`. Vectors must have one count per planned call
in its canonical order, and must sum to the corresponding existing trial
record total. The offline contract compares the stored vector with the
configured one and checks consistency with the reported errors. No counts
are inferred from a missing vector or from trial totals. The fields are
omitted when unused. Older format 2 evidence remains readable on historical
contracts; an older strict reader predating this opt-in extension may reject
the new optional fields.

Opt-in semantic changes (page assertions, preserved text whitespace, full
record-field matching) affect their assertion or extraction fingerprints.
Historical defaults serialize as before. Operational call/duration limits
are not evidence identity; a cancelled workload produces no full artifact.
