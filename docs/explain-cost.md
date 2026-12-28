# Explain measured differences

Verified A/B decides whether a reviewed pair meets the declared contract and
the candidate's policy. Optional cost diagnostics explain **where the measured
serialized estimates differ**. They never select a winner, add a budget,
rewrite a response, or infer what a model will receive.

Available in MCPBudget 0.4.0. The separate `workload plan --explain` and
`workload check --explain` options describe verification scope. To measure
costs, run both sides of a new A/B comparison with `--explain-out`.
A saved 0.3.0 pair has a different producer profile and lacks these details.

## First run

Start with the synthetic example and an active MCPBudget 0.4.0 environment.
See [Verified A/B](verified-ab.md#first-experiment) for setup, including the
offline tokenizer cache. The example generator is in the source distribution:

~~~sh
python examples/verified_ab.py explain-example
cd explain-example
mcpbudget workload ab run --reference-config A.toml --candidate-config B.toml \
  --allow-calls --save-evidence pair.json --explain-out cost.json \
  --compare-encoding cl100k_base --json
mcpbudget workload ab explain --input cost.json --markdown cost.md --json
~~~

The first command starts no server. The second runs the **same** A then B
SDK calls as ordinary A/B. It writes the ordinary, private paired evidence
and separate, private numeric cost evidence. Its stdout, decision, exit code,
optional original `--markdown`, and Format 2 / paired v1 payload are the
ordinary A/B results. The third command is an offline consistency check and
renderer, not a second run. Omit `--json` on `explain` for the same human
readable Markdown report in the terminal.

`--explain-out` on its own measures the primary encoding selected by the
reviewed workload. `--compare-encoding` explicitly requests the other one of
`o200k_base` or `cl100k_base`; it cannot replace the primary encoding or be
used without an output path. Prefetch only the primary dictionary for a
single-encoding experiment; prefetch both if explicitly comparing. A/B's
existing producer profile still identifies the actual SDK, types, Pydantic,
tiktoken and MCPBudget versions. No dictionary is loaded in replay.

To bind diagnostics to a retained private pair and the reviewed configs:

~~~sh
mcpbudget workload ab explain --input cost.json --pair pair.json \
  --reference-config A.toml --candidate-config B.toml --json
~~~

All three matching inputs must be supplied together. This runs the existing
ordinary pair validator and recomputes policy offline, then checks the
anonymous coordinates, original per-trial metrics, correctness and stability
receipts, catalog/argument measurements, actual profile and decision against
the diagnostic file. It does not copy private pair fields or hashes into the
diagnostic report. Two distinct runs with identical anonymous facts cannot
be distinguished by this matching method. Neither file is authenticated.
Keep the original reviewed configurations and evidence together; do not
accept untrusted measurements as attestations.

A plain old A/B pair lacks the per-call observations: passing it to
`explain --input` instructs you to rerun A/B with `--explain-out`. A second
encoding, raw-before-metadata measurement or joined-text cost cannot be
recovered from old aggregates.

## Read the first line before any delta

The report starts with the original Verified A/B decision, outcome and exit
code. When the contract fails, an equal or smaller response remains invalid.
A correct response can fail a token budget, even with a reduction. A
mixed, increased, equal or inconclusive result may pass with permissive limits
or with no policy configured; that is not a verified reduction. An absent policy is explicitly
shown as not configured, not as a satisfied token limit. For a stable
contract success without limits, the Explain reason is
`contract_passed_no_policy`. The legacy `candidate_policy_passed` Boolean
continues to reproduce the ordinary A/B no-violation receipt (vacuously true
when no limit exists); use `candidate_policy_state` for whether any limit was
actually configured and met. The overall policy refers only to the configured
effective limits, including scenario overrides; rows without limits remain
`not_configured`. Configured numeric limits are preserved without rounding. A reduction goal has its own state,
and one trial is labeled a single observation rather than repeated stability. The original comparison option
`--require-reduction` retains its existing meaning. Actual contract
observations and min useful counts are kept separately from measured costs.
Parity, when configured, concerns the SDK-local selected channels; no client
delivery guarantee follows.

Live and replay exit 0 for an observed pass, 1 for an observed contract/policy
failure, and 2 for invalid input, profile mismatch, incomplete observations,
technical failure, interruption or output failure. A complete exit-1 trace
is useful and is saved. Exit 2 never creates a new complete successful
diagnostic in the normal private-directory execution path. Check the actual
exit status, not a file left by an earlier invocation.

## What is measured

For each successful complete **actual** `tools/call`, including warmups, the
observer uses the exact existing SDK dump (`mode="json", by_alias=True,
exclude_unset=True`) and canonical compact, sorted, finite Unicode JSON.
It observes the raw serialized result before removing only the top-level
`_meta`, then the ordinary no-top-meta response. Nested metadata and
non-text content remain part of the full response.

- Raw and response: UTF-8 bytes and ordinary tokens in those complete
  serialized views.
- Structured: independently measured canonical serialization of a non-null
  `structuredContent` value. An absent field and a serialized explicit null
  are distinguished in the trace; neither implies measured structural tokens.
  SDK surface normalization can collapse wire-level nulls or stamp metadata.
  Only SDK-visible presence is claimed. Empty JSON objects, arrays and scalar
  values are measured when present.
- Separate text: each SDK text block by numeric position, including empty
  strings; the separate channel sums block costs. Joined text uses the exact
  literal LF concatenation. With one block they are identical. With several
  blocks, bytes equal the block bytes plus the LF separators; ordinary
  tokens need not add. No text blocks means **unavailable**, not zero;
  an existing empty text block actually has zero bytes and tokens. The
  required content array and total content-block count are recorded separately.
- Catalog: the already measured canonical tool array, once per side,
  including its separate tool count. Arguments: canonical effective argument
  plan once per scenario/size (an object for one call, an ordered array for
  several). These are not request envelopes, repeated-call charges or
  additional tool-list observations. They are never added to response costs.

Only the primary encoding counts toward Verified A/B decisions. Secondary
ordinary encoding is optional and applied to the very same strings, without
another RPC. Overlapping serialization and channel views do **not** add.
Token estimates are not provider usage, money, transport bytes, a model's
context, client forwarding or semantic compression guarantees.

Every row's cost is the sum of its pages in each measured trial, followed by
independent lower-nearest-rank p50s for each metric and side. Warmups are
validated separately. If a channel is absent on even one measured page of a
side, that side has no complete channel p50. Coverage records observed pages
over required pages. A comparative delta is available only when both sides
have complete coverage. For the page-detail view, the same rule applies across
trials for that page only. Do not add independent page medians to obtain the
row median. Do not average encodings or percentages across sizes.

Deltas are B minus A. Relative percentages are rounded to two decimals;
exact signed integer differences and directions remain visible. A zero
reference makes the percentage unavailable. For dual encoding, the report
distinguishes opposite directions, equality only in primary or comparison,
equality in both, and same direction. It does not infer a third encoding.

Page details are sorted by descending absolute primary-token change, ties by
scenario, size, page and ordered channel. Unavailable comparisons sort last.
At most 24 page/channel rows are shown; total, comparable and shown counts
remain visible. The largest measured channel change is not a causal
contribution and is not an instruction to remove data. All valid anonymous
call observations are in the private evidence.

## Evidence, limits and output guarantees

The closed `workload_ab_cost_evidence` version 1 document contains actual
measurement profile, one or two effectively observed encoding names, numeric
scenario/size/trial/page coordinates and stage, planned/started/completed
counts, bounded observations, independent measured legacy receipts and a
reconstructible typed report. The SHA-256 covers only the anonymous numeric
facts (and fixed profile and enums), to detect accidental corruption; it is
**not** a digest of a response, private argument or paired artifact. It is not
authentication. The validator rejects missing or repeated observations,
impossible byte/token bounds, malformed JSON, unknown fields/versions,
numeric type aliases, contradictory receipts and derived summaries. The
recorded protocol must be negotiable by the installed SDK. For measured pages,
projection and parity receipts must be feasible given the actual presence and
byte sizes of the required channels. The JSON array/object lower bound counts
only original block bytes, not inserted LF separators, and includes array
brackets, object braces and separating commas. Flattened trees require a
nonempty name member for each node and additional array structure; successful
parity constrains extracted JSON counts in both channels. For successful
parity, compact JSON cannot exceed source-token bytes except for floating
point spelling expansion. A conservative upper bound on the admitted binary64
short-repr runtime accounts for that expansion without assuming the two
canonical/source lengths are equal; source spellings shorter than three bytes
cannot contain a float at all. Literal line
extraction retains its own whitespace rules. Even with `type` omitted by the
SDK dump, every admitted non-text variant has serialized required keys; their
necessary bytes and all array separators must fit the measured response.
The necessary compact-byte floor counts two object braces, each required
serialized key and colon, separating commas, and the minimum JSON value
sizes. A string needs two quotes, and a known nested validated object needs
its own required fields; unknown serialization shapes fall back to the
one-byte generic value bound. The pinned SDK 2.3.0 union yields a 20-byte
minimum for one non-text object (a resource link with two required strings;
the generic nonempty-object floor is six bytes). The bound is checked against
the installed SDK schema rather than silently assuming a new schema preserves
those required fields.
Live collection checks the anonymous mapping against the actual SDK objects
and their serialized fields (including typed structured equality), and
compares the total observed response bytes and blocks with its reservations.
The actual trial receipts and the ordinary comparison's separately
constructed measurements, projection, parity and effective policy receipts
must also agree with the diagnostic mapping, including complete negative
comparisons.
A failed assertion can still have a complete, informative observation. Warmups
still enforce technical extraction constraints without claiming semantic success. Replay cannot re-tokenize
unavailable strings, re-evaluate retained counts against
discarded bodies, or rule out a producer coherently fabricating all facts.

Experimental version 1 traces made before Corrective 01 are read only if they
meet the corrected feasibility rules and their saved decision and report still
match exactly. In particular, old `contract_and_policy_passed` reasons with no
configured policy are rejected (exit 2); rerun the original explicit A/B
experiment to produce a corrected private trace. No silent migration or repair
of checksums/reports is performed. Other conforming v1 traces retain their
original results. Ordinary Verified A/B evidence and report versions and
interfaces are unchanged.

No raw responses, values, names, tool definitions, schema strings, argument
values, paths, URLs, exception text, token sequences or response-body hashes
are saved here. Even anonymous numeric traces should be private by default.
The ordinary `--save-evidence` option is **separate and private**; as before,
it stores canonical configured arguments. Do not attach either private file
to a public PR by default. Human and JSON summaries use fixed labels and
anonymous numeric facts.

Opt-in diagnostic limits are stricter than ordinary Verified A/B: at most
512 planned calls across both roles including warmups, 128 rows, 1 MiB per
configured/observed raw response, 1 MiB canonical argument plan per row,
128 total content blocks per call, 8192 across the pair, 64 MiB total observed
raw response bytes, and 16 MiB per diagnostic evidence/report. Known plan
incompatibility fails before a connection. Actual limits are checked after
SDK decoding, before extra observation work where possible. These do not
bound SDK pre-decode buffers, server memory or tokenizer pathological runtime.
Use the [security boundary](../SECURITY.md) for client and server isolation.

Run/replay protect all referenced config/manifest/pair/input/output paths
from aliases. Diagnostics require existing parent directories and regular,
non-symlink output entries. Multiple outputs are staged in private
destination-local directories via the existing atomic-write mechanism.
Existing targets are retained using same-filesystem hard links. Each
replacement is atomic; in the normal stable private-directory path, detected
write failure, interruption or failed stdout rolls back this attempt's own
replacements and preserves prior successful outputs. A filesystem unable to
retain such a link refuses replacement before publishing. There is no
multi-file atomic transaction, no guarantee under concurrent writers, fatal
termination, power loss or a failed rollback; recovery files may remain
private near the outputs when restoration cannot be safely completed.
Use fresh outputs and always check exit status. No old command changes its
normal output delivery semantics.

The diagnostic code runs only on explicit A/B stdio measurements. Other
commands, HTTP, client delivery, Advisor, automatic rewriting and subsequent
roadmap features are out of scope.
