# Catalog stability

`mcpbudget stability` repeatedly observes the tools reported by one reviewed
local MCP server. It is useful for detecting registration-order changes,
changing names, definitions and visible metadata before relying on a catalog
in CI. It uses the official Python MCP SDK model, not raw wire JSON, and does
not call tools or tokenize results.

## Start with a reviewed config

Use the existing inspect v1 configuration. No `[stability]` table is accepted.
The `[budgets]` section is validated normally but does not influence this check.
For example, from the unpacked source distribution:

```sh
mcpbudget stability -c examples/demo.toml --profile quick
mcpbudget stability -c examples/demo.toml --profile standard --fail-on order --json
```

The first command plans two fresh processes and two complete traversals per
process: four full lists. The second plans five fresh processes, two complete
traversals each: ten lists. Every page can add another `tools/list` request.
The deep profile plans 30 × 2 = 60 lists. Explicit `--runs N` (2–100) and
`--in-process K` (1–10) override the profile independently of flag position.
Repeated `--fail-on` is idempotent and other single-use local options must not
be repeated. A global or local `--json` is supported. `K=1` leaves the
in-process scope not assessed.

The default is observation only. The six optional blocking dimensions are
`order`, `membership`, `description`, `input_schema`, `output_schema`, and
`tool_metadata` (repeat `--fail-on` for each one). With `--fail-on order`,
`[a,b] → [a,c,b]` is a composition change, not an order violation; `[a,b] → [b,c,a]`
changes both. A required dimension with zero comparable pairs yields exit 2.

## What the result means

| Real outcome | Decision | Exit |
| --- | --- | ---: |
| Complete sample, no selected policy violation | pass | 0 |
| Complete sample, selected policy violation | fail | 1 |
| Error, incomplete collection/analysis, incompatible protocol or required coverage absent | inconclusive (or safe input/write error) | 2 |

Independently, `observation` is `change_observed`, `no_change_observed`, or
`insufficient_evidence`. Here are excerpts from the actual local synthetic SDK
controls in the review bundle (two fresh processes, two traversals each):

```json
{"observation":"no_change_observed","decision":"pass","exit_code":0}
{"observation":"change_observed","decision":"pass","exit_code":0}
{"observation":"change_observed","decision":"fail","exit_code":1}
```

The second case has an order change and an empty blocking policy, the third
has the same change and `--fail-on order`. A subsequent invalid traversal does
not erase the earlier witness; the series returns 2, and no existing report
is overwritten. No observed change is not proof of stability at another time,
under another permission context, across arbitrary servers, or in raw JSON.
A pure order change may suggest checking tool registration order or server-side
sorting. Clients may already sort. No claim follows about protocol violations,
caching, billing, model quality or semantic incompatibility.

## Scope and evidence

`fresh_process` compares the **first scheduled, complete** traversal of each
fresh process, all unordered compatible pairs. It never substitutes a later
traversal for a missing first one. `in_process` compares all complete pairs
inside each single process, never across processes. Even an empty valid
catalog counts; missing tools capability or incomplete SDK results do not.
Different negotiated protocols are incompatible; known facts from compatible
pairs remain visible.

Order compares the relative sequence of common names when at least two are
common. Membership compares complete sets including empty sets. Other
blocking fields compare same-name tools, separately checking field presence
and type-aware canonical JSON (`exclude_unset=True`, aliases, sorted object
keys and unchanged array order). `tool_metadata` includes the other modeled
fields such as title, annotations and per-tool `_meta`. Unknown wire fields,
raw key order and data the SDK itself discards are not assessed.

The informational dimensions cannot block directly: `pagination` compares
page-size vectors (not opaque cursors), `server_metadata` compares SDK
server-info and instructions properties, `cache_metadata` compares the modern
protocol's TTL/scope, and `result_metadata` compares per-page `_meta`. Legacy
cache metadata is not assessed; absence of a modeled field differs from a
mechanism unavailable in that protocol. The public SDK's instructions property
may collapse absent and null. With the same page-size vector, page metadata is
compared at the corresponding page index. With different partitions, uniform
metadata on both catalogs is comparable independently of the partition;
otherwise only exactly matching tool-offset/length intervals are compared
(including the occurrence number of repeated empty intervals). Partial coverage
is reported explicitly and not described as an unchanged complete comparison.

The strict version-1 JSON (`kind: catalog_stability`, `report_version: 1`) has
method, completeness, dimensions, observation, policy, decision, exit_code, and
separate timing. Each dimension contains both scopes with considered, evaluated,
comparable, fully-comparable, changed, and affected counts. Order's affected
count is the number of unique names participating in any inversion, not the
number of shifted positions. Numeric tool identities are local to a series;
standard field labels and one-based process/traversal witnesses show where to
investigate. At most 20 example witnesses per dimension; candidate counts and
truncation remain explicit. A deadline-interrupted analysis labels incomplete
counts as lower bounds and keeps confirmed positives. Times are not evidence
identity. Lifecycle counts distinguish attempted starts, actual transport
entry, negotiation, completed traversals, failed attempts, and not-started
indices. Page counts describe SDK API calls attempted and SDK result models
received; an SDK-rejected wire response does not count as a received model.
The version-1 validator checks compatible pair capacities, per-process
sequential traversal/page counts, conservative byte/record charges, local tool
IDs and witness bounds, and non-overlapping collection/analysis timing with
floating-point tolerance. On a complete series, unchanged membership or
page-size vectors imply equal record counts in every traversal; unchanged
pagination also implies the same page count. Complete byte charges cannot
exceed the sum of the traversal limits, and a complete empty series contains
exactly its array brackets. When membership and all four definition fields
are unchanged across a complete series, the total canonical byte count
must be divisible by the number of traversals. Reordering tools and moving
page boundaries preserve the array length. A definition change or failed
traversal can invalidate this inference. Unchanged membership determines
the common-name eligibility and upper bound on distinct local IDs. The
validator checks these implications only for complete observations, and bounds
witness examples by the counted pairs and affected IDs. These are necessary
consistency conditions, not authentication of a producer or reconstruction of
individual unseen catalogs.

## Limits and safety

Review the executable and its config before running: each fresh process starts
it again. Use OS-level isolation for untrusted servers. Direct child cleanup is
handled by the existing SDK; universal descendant management is not promised.
The command is stdio-only, disables SDK list caching and does not use external
analyzers or tokenizer downloads. `timeout_seconds` is one deadline for each
process including handshake, all traversals and cleanup; `max_pages` applies
to each traversal; a monotonic `--max-total-seconds` (1–3600, default 300)
includes collection, cleanup and analysis. SDK cleanup can exceed a deadline;
no new work is started after it, and the result is inconclusive. Output
formatting can finish after the observation deadline to report the result.
The report validator rejects complete observations whose total elapsed time
exceeds the configured deadline beyond clock roundoff (relative tolerance
1e-12, absolute tolerance 1 ns). Incomplete observations can exceed the
deadline while the SDK finishes cleanup.

The canonical UTF-8 array limit is 4 MiB per complete traversal, including
brackets/commas. The monotonic series limits are 128 MiB and 250,000 processed
records, including failed traversals. The product charges accepted canonical
bytes and attempted records before accumulating compact state, never refunds
aborted work, and rejects a next request when the series budget is exhausted.
A record may already have been decoded by the SDK. Neither these limits nor the
compact state bound peak client RSS, SDK buffers, arbitrary metadata sizes or
external process memory. See [SECURITY.md](../SECURITY.md).

Untrusted values, filenames, stderr, instructions and cursors are not emitted.
The in-memory name table and keyed fingerprints are not serialized. `--output`
writes versioned JSON irrespective of stdout format; `--markdown` writes a
matching safe Markdown summary. The complete result with exit 0 or 1 is saved;
an inconclusive result with exit 2 is reported on stdout and existing files
remain intact. Invalid input or an output error returns a separate safe error. Machine-readable
stdout uses the canonical UTF-8 bytes with an LF terminator, identical to the
JSON file for a successful complete render. Text reports use encoding-safe
ASCII witness labels. If stdout fails or is interrupted after a file was
replaced, the command returns 2 rather than a policy violation, identifies
completed replacements on stderr when available, and never attempts to append
a second JSON document to a possibly partial stdout report.
Outputs are checked against the config, explicitly named existing command and
argument files and one another, including normalized paths and existing link
aliases. Each file is atomically replaced individually, not a transaction of
two files. If the second replacement fails, an error identifies that JSON
was already replaced. A user interruption during report generation or replacement
returns a safe exit-2 error; completed replacements are identified, and for an
in-flight atomic replacement the old or new contents may already be present.
The SDK observation cancellation itself returns an inconclusive report. Abrupt
process termination or repeated interrupts may prevent a complete response.
These checks do not isolate an adversarial executable
or prevent concurrent filesystem races.

## Optional planning probability

`--assume-swap-probability 0.1` enables a conditional two-order model. If fresh
starts are independent and one order has probability p, the probability of
observing both orders in N starts is `1 − p^N − (1−p)^N`. For p=0.1 it is 0.18
at N=2 and 0.4095 at N=5; N=29 is the first integer exceeding 95%. Without
those assumptions, none of these numbers is an estimate of defect frequency
or a guarantee. K does not multiply N; an incomplete plan is not described as
achieved. The optional calculation never changes a decision. Text and Markdown
retain round-trip precision for values strictly inside (0, 1); a binary64
result rounded to an endpoint is explicitly described as an approximation,
not exact certainty or impossibility.

## GitHub Actions (reviewed config only)

Use a trusted checkout, locked dependencies, no secrets and read-only contents
permissions. Do not run arbitrary PR-provided executable/configuration in a
privileged job (especially not `pull_request_target`), and do not give write
access to pull requests. After the reviewed checkout is installed:

```yaml
permissions:
  contents: read
jobs:
  catalog:
    runs-on: ubuntu-latest
    steps:
      # Add your pinned, reviewed checkout and uv setup steps first.
      - name: Install locked dependencies
        run: uv sync --locked
      - name: Observe and enforce selected catalog policy
        run: >-
          uv run --locked python scripts/stability_job_summary.py
          mcpbudget stability -c examples/demo.toml --profile standard
          --fail-on order
```

The adapter uses private, fresh JSON and Markdown paths per run, checks strict
JSON, actual process exit, report schema and semantic counter consistency,
then verifies exact canonical UTF-8/LF JSON bytes in both stdout and the
fresh JSON file, and exact regenerated Markdown. It delivers the verified
stdout and then appends to `$GITHUB_STEP_SUMMARY` within the 1 MiB summary
limit. Exit 1 remains a failure;
exit 2 never reads stale output. Malformed, absent, inconsistent or oversized
reports, stdout delivery failures and summary-write failures yield exit 2.
A summary I/O error after successful stdout delivery is still an adapter
error, not a change to the independently observed CLI report; an interrupted
append may be partial. The adapter does not prove
that an arbitrary executable is truthful. It is separate from the existing
workload `scripts/job_summary.py`. Do not suppress status with `|| true`,
`continue-on-error` or a pipeline whose last command can return 0.
