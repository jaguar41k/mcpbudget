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
* Live check validates the baseline before execution. Fresh reports pass
  through the same schema and plan gate as loaded reports before output.
* Offline check validates both files against the plan. It never calls tools
  or replays predicates on missing bodies. Both check paths compute policy
  anew from counts, ignoring old policy outcomes. JSON and CSV exports are
  measurements. The comparison and exit code carry the check decision.
* diff checks file structure and pair compatibility without a TOML. It has
  no policy verdict. Discovery and the separate demo benchmark cannot
  supply workload evidence.

## Identity and trust

The required integer benchmark_version 2 jointly versions extraction,
assertion, composition and aggregation. Bump for incompatible interpretation,
even without a schema change. Only a fresh run creates this evidence.
Reject v1, missing and unknown versions on either side. Archive historical
measurements and invalidate both CI caches. No flag conversion is sound.

Identity includes server and fixture identity, transport, fixture digest,
encoding and measurement scheme, allowed tool set, repetitions and warmups,
ordered scenarios, tools, sizes and expanded calls, canonical extractors,
assertions with defaults, selected manifest entries, named secondary checks
and parity policy. Canonical JSON sorts object keys and preserves array order.
Reject ambiguous line prefixes. Server revisions, SDK and protocol versions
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

Only use measurements from trusted, immutable producers. Offline validation
cannot authenticate a file, recover discarded response values, prove content
stability, or identify the actual remote endpoint. A coordinated forgery or
a wrong fixture declaration can satisfy every structural constraint.

### Shared projections

After resolving each size, group primary and additional checks by effective
extractor options. Disjoint paths or adapters remain independent. Reject
incompatible counts before startup. For a required nonempty list also check
shared field constraints, ordered positions and identifiers on the same
column. No general satisfiability guarantee is implied. Existing format 2
fingerprints and interpretation of valid measurements remain unchanged.
