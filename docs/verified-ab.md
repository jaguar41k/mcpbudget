# Verified A/B v1

MCPBudget 0.3.0 compares two reviewed stdio workloads against the same
full-record contract. The strict v1 profile includes the producer package
version. After upgrading, run both roles again to create a fresh evidence
pair. Preserve old pairs with their original environment. Ordinary Format 2
evidence keeps its existing compatibility rules.

## First experiment

Use the Python environment that already contains the installed MCPBudget CLI and
locked dependencies. Prefetch `o200k_base` into `TIKTOKEN_CACHE_DIR` before
isolating execution (see [offline tokenizer setup](guide.md#offline-tokenizer-cache)).
The example source files are included in the sdist and repository, not
in the wheel. The generator creates a new directory and copies only a local
synthetic MCP peer. No Git, Node, external endpoint or API key is needed.

From the reviewed source directory, with the project environment active:

```sh
python examples/verified_ab.py /tmp/verified-ab-example
cd /tmp/verified-ab-example
mcpbudget workload ab plan --reference-config A.toml --candidate-config B.toml --json
mcpbudget workload ab run --reference-config A.toml --candidate-config B.toml \
  --allow-calls --save-evidence pair.json --markdown ab.md --json
mcpbudget workload ab check --reference-config A.toml --candidate-config B.toml \
  --evidence pair.json --require-reduction --json
```

The first command validates two plans, not a result. The second runs a real
local SDK session for each role: two pages per trial, three measured trials
per side. Both must match the complete extracted records in a fixed manifest,
a named secondary collection and explicitly requested text/structured parity.
The candidate removes unrelated presentation padding; expect `pass/reduced`.
The last command checks the recorded pair without running either server.
With unchanged policy, JSON is identical for `run` and `check` when both use
identical `--require-reduction` settings. Live and offline Markdown agree too. Each measured JSON row has one table
row in Markdown, and the explanations and warnings are outside that table.

For a negative control, go back to the reviewed source directory and generate
another new directory:

```sh
python examples/verified_ab.py /tmp/verified-ab-loss --negative
cd /tmp/verified-ab-loss
mcpbudget workload ab run --reference-config A.toml --candidate-config B.toml \
  --allow-calls --save-evidence pair.json --markdown ab.md --json
mcpbudget workload ab check --reference-config A.toml --candidate-config B.toml \
  --evidence pair.json --json
```

Both comparison commands return 1, `fail/invalid`, even though the candidate
is cheaper. They identify the incomplete required collection. The `plan`
preview may return 0 because it has not observed a server yet. A config does
not itself prove that the server currently contains the declared data.

## Optional measured-cost diagnostics

The local Explain review candidate adds `--explain-out` and an optional
second encoding to `workload ab run`, plus an offline
`workload ab explain` reader. The ordinary A/B decision and evidence stay
unchanged. See [Explain measured differences](explain-cost.md) for measured
channels, private numeric evidence, limits and replay.

## What the roles mean

Both sides are ordinary workload TOML version 1. They must be synthetic stdio
workloads with explicit, different revisions, identical server and fixture
identities, the same actual canonical manifest, equal effective tokenizer
encoding and allowlist, and identical ordered scenario, size, call argument,
extraction and assertion contracts. The plan reads each config and manifest
once. It compares decoded types, not TOML formatting or Python's implicit
numeric equality. The command/args used to launch each server may differ.
Operational limits and budgets may differ. The two sides together cannot plan
more than 10,000 calls including warmups. Fresh discovery must identify the
same nonempty server name and a compatible measurement profile; allowed tools
must exist. Server versions and catalog estimates can differ and are reported
separately. Changing a launch command while keeping the revision and logical
contract is not detectable offline; review and trust the actual producer.

For every size, the primary rule must select a nonempty `exact_records` set
from the manifest via `manifest_key`, with `exact_records_mode = "full"`.
Every secondary check also needs full exact records; an explicitly empty
secondary collection is allowed but proves no field values. Include an
`expected_page_counts` vector for every multi-call projection. The vector
proves counts per call, not which individual record belonged to a page.
An ordered contract checks the order of the concatenated extracted records.
Tree flattening excludes the children container and adds the configured
metadata fields; it does not prove unrelated parts of the response. A
`text_json` tree verifies the extracted text view, not `structuredContent`
unless an independent structured projection or configured parity is verified.
For type, Unicode, nested values, signed zero, normalizations and composition,
see [the workload contract](workload-contract.md).

Use ordinary `workload check` if you already have one trusted baseline and
only need its existing correctness/limit policy, or deliberately use a less
restrictive listed-field or count contract. A/B v1 does not migrate or promote
single Format 2 artifacts or older experiments into paired evidence.

## Read the decision before the delta

| Exit | Decision | Meaning |
| --- | --- | --- |
| 0 | pass | Both sides' fixed correctness predicates passed and B meets the current policy and any requested reduction goal. |
| 1 | fail | Correctness, B policy or the explicit reduction goal failed. |
| 2 | no comparison decision | Invalid config/evidence, incompatibility, unsupported scope, incomplete execution, cancellation or output failure. |

Outcome is independent of decision. In descending priority: `invalid` if any
measured side fails correctness; `inconclusive` if correct measured trials
vary in size or content on either side; `mixed` if some stable comparable
rows grow and others shrink; `reduced` if at least one shrinks and none grows;
`increased` if at least one grows and none shrinks; `unchanged` otherwise.
A smaller but incorrect response is invalid. With a strict token cap a
reduction can still fail policy. Without `--require-reduction`, a correct
mixed, unchanged, increased or inconclusive result can pass a permissive
policy; this is **not** an established reduction. One measured trial can
establish a single observed difference, not repeatability. Do not aggregate
percentages from different sizes. The JSON reports each row, within-side
ranges, bounded coverage, parity, current B policy source and historical
absolute budget status of A. A's absolute limit does not determine the new
comparison decision. To revise B policy, edit the budgets in B's TOML and
rerun `check`; no tool call is needed, and no measurement is rewritten.

## What is measured

`verified-ab-sdk-response-v1` records the actual SDK, `mcp-types`, MCPBudget,
Pydantic/core and tiktoken versions, one resolved encoding, historical
negotiated protocol, and the complete fixed observation method. `plan` marks
protocol pending; `check` verifies this profile against installed metadata
and both saved sides, without reading the tokenizer vocabulary. Local package
versions alone cannot prove identical executable bytes. The admitted v1 byte ceiling
for ordinary tokens is 128 bytes in either pinned tiktoken 0.14.0 encoding;
all ordinary vocabulary entries were enumerated in the development tests. An
unreviewed tokenizer version is not silently assigned this verified ceiling.

Main metric: estimate of ordinary-token encoding of the complete SDK
`CallToolResult` (`model_dump(mode="json", by_alias=True, exclude_unset=True)`),
with only the top-level `_meta` excluded from the canonical sorted, compact,
finite UTF-8 JSON. The response byte limit applies before excluding it.
UTF-8 bytes are separately measured. Structured tokens/bytes measure the
separate canonical structured channel; text tokens sum individual text
blocks. The overlapping channels do **not** add to the main metric.
Sum pages in each trial, then take each metric's independent nearest-rank
median (lower central value for even trial count); record token extrema and
minimum valid count. Warmups and timing are excluded. Catalog, arguments,
transport framing, model/client forwarding and provider billing are outside
this local response estimate. No causal savings, whole-response equality or
universal semantic equivalence is inferred.

## Privacy and execution

`plan` and `check` open no MCP connections or programs and load no tokenizer
vocabulary. Only `run` with explicit `--allow-calls` invokes both reviewed
commands sequentially, with their individual limits. A complete incorrect A
still allows B diagnostics; execution failure/incomplete A stops before B.
Use a preloaded vocabulary, no external network, no secrets and read-only
synthetic data. Follow [SECURITY.md](../SECURITY.md), including OS limits on
**both** the SDK client and server; the CLI is not a sandbox and post-decode
limits do not bound an SDK's pre-decode buffers.

`--save-evidence` writes a **private** paired v1 document containing two
complete Format 2 payloads, configured `canonical_arguments`, profile and
role/contract/content bindings. No raw response body, connection command or
response hash is stored. The SHA-256 binding detects accidental relocation or
substitution, not an attacker who fabricates observations and recomputes all
bindings. Only compare trusted retained evidence. In addition to profile and
count consistency, every trial on both roles must satisfy the necessary
byte/token bound of the admitted ordinary vocabulary for the complete and
structured measurements. An error in one nonmedian trial cannot be hidden
by aggregation or a recalculated binding. Successful full projections supply
conservative joint JSON-path bounds: shared object prefixes and repeated
paths are counted once; provably disjoint keys, colons, braces, sibling
arrays and separators must fit the measured channel. Ordered page counts
fix concatenated segments; unordered counts imply only necessary minima
and no inferred membership. Text JSON permits alternate decoded numeric
spellings. A text-block minimum inferred from a full projection is not a
new measured `text_bytes` field. Text-lines evidence accounts for empty blocks joined by the SDK
extractor, including cases with zero text tokens. These bounds cannot
recover discarded records. Historical per-response caps must also accommodate each
necessarily observed full record (and ordered count segments where known). Actual
canonical structured bytes and conservative text bytes occupy disjoint fields in
the serialized response; this is a consistency bound, not an additive token metric.
Current operational limits are separate from recorded measurement limits.
Joint per-page bounds do not assume the largest unrelated unordered branches
occur on the same page. This is a conservative certificate, not full
reconstruction of an unknown JSON document or proof of arbitrary feasibility.
Each nested canonical
payload is limited to 32 MiB; a whole document is limited to 65 MiB. The
ordinary format is unchanged.

Public stdout JSON and Markdown intentionally omit paths, values, names,
commands, private arguments and raw errors. Scope may be represented by row
numbers and error categories. Save public Markdown separately; do not make
private evidence a public CI artifact. `run` without `--save-evidence` writes
no private file. Use new private output paths for every CI attempt. Output
path preflight guards inputs, symlink/hardlink aliases and conservative
portable names. Each requested file is independently atomic; a later error
cannot roll back a previous replacement. Do not treat stale files as results
of an exit 2. A stable, private output directory is assumed.
