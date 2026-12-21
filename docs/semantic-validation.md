# Semantic validation of shared projections

The test model in `tests/semantic_reference.py` imports only the standard
library. It checks decoded finite JSON by deterministic serialization,
distinguishing integer, bool, floating point, signed floating zero, missing
keys and null. Object order is immaterial. List order and Unicode code points
matter. A nonempty string or integer ID is compared as a string, while a
field inside an exact record keeps its JSON type. This tests decoded values,
without recovering lost decimal precision.

For one fixed projection and a single measured page, a witness is a sequence
of rows that satisfies every rule. An unordered expectation can match any
bijection of the rows. The model enumerates permutations rather than using
the production index. The original 41,472 pairs cover 0 to 3 records. Each
pair's two explicit full collections determine all possible sequences.
There are 2,112 positive and 39,360 negative cases including symmetric cases.

The additional 3,045 combinations contain one complete list and two to four
rules chosen with replacement. Its permutations exhaust possible witnesses.
The partial-only corpus fixes two IDs in order, and tests three partial rules
over missing, null, true and integer one. Removing unrelated keys and removing
unconstrained values preserves a witness, so the 16 candidate sequences suffice
for these 816 combinations. A negative search over an incomplete domain is
inconclusive. A counterexample using a third string ID demonstrates this.

A planner rejection does not replace checking the actual server response.
For full lists and distinct ordered identifier sequences there is at most
one possible order. Shared partial fields without a known assignment can
require a general join or matching search. For example, take two rows with
each of a, b and c ranging uniquely over 0 and 1. Three unordered partial
lists require a=b, b=c and c different from a, keyed respectively by a, b
and c. Every pair admits a witness. All three together do not. This cyclic
join without a full set lies outside the planner guarantee. Use a full list
or explicit ordered IDs to pin the association. Runtime still checks every
predicate. No finite corpus proves satisfiability for arbitrary workloads.

## Running the tests

Run `uv run --locked pytest -q --require-semantic` for the mandatory suite.
The switch requires successful call reports for the enumerations and seeded
properties, including live versus offline checks. Update the required node IDs
in tests/conftest.py if moving or parametrizing a mandatory test. Local focused
runs may omit the switch.

The locked Hypothesis tests use seeds 33001 to 33004. The first three
generate 150 successful examples each by default. For the extended profile
run `MCPBUDGET_EXTENDED=1 uv run --locked pytest -q tests/unit/test_semantic_properties.py --hypothesis-show-statistics`
in a POSIX shell. This raises each unit budget to 2,000. The separate CLI
property uses four budget values with fresh local peers. No deadline or
example database is used. Retain the minimized example and reproduction blob
on failure. Replay with the same locked Hypothesis version.

## Ordered partial requirements without a fixed assignment

For a single projection, combine these two rules.

```toml
[complete]
ordered = false
exact_records_mode = "full"
exact_records = [{id="a", v=1}, {id="b", v=2}]

[partial]
ordered = true
unique_ids = false
exact_records = [{v=1}, {v=1}]
```

These are assertion fragments for two checks. Only one row has v=1.
Neither permutation satisfies both positions. Without a fixed assignment
the planner permits the plan. A measured run against the complete rows
returns 1. This limitation also applies in strict mode. Provide ordered
distinct IDs where the fixture fixes the order. The planner checks necessary
conditions and does not search arbitrary matchings.
