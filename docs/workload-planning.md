# Plan an MCP workload without starting the server

Use `mcpbudget workload plan` to see which calls a reviewed TOML intends to
make, what the response assertions actually guarantee, and how much work is
scheduled. The command only reads the TOML and locally referenced manifests.
It does not start the configured command, connect, authenticate, initialize,
list tools, or call tools. A locally accepted plan is **not** a policy PASS:
it cannot verify tool availability, the server's input schema, or responses.

## Quick Start

From a repository checkout with dependencies installed, get the local example:

~~~sh
cp examples/workload-plan.toml plan-demo.toml
uv run --locked mcpbudget workload plan -c plan-demo.toml
uv run --locked mcpbudget workload plan -c plan-demo.toml --strict --json
~~~

The example plans 4 measured and 2 warmup calls. It checks the fields in each
returned item, but those assertions trivially hold when there are no items.
Normal preview exits 0 and emits `assertions.completeness_not_verified`.
Strict preview exits 2 with the same warning and `valid: false`.

Uncomment `count_equals_size = true` in the assertion block. The below should
now accept the local plan, then explicitly start the bundled synthetic server:

~~~sh
uv run --locked mcpbudget workload plan -c plan-demo.toml --strict
uv run --locked mcpbudget workload run -c plan-demo.toml --strict --allow-calls
~~~

Repairing the plan is different from proving the server returns the planned
number of records. The run is where response correctness is measured.

## Preview output and codes

JSON shape: `kind: "workload_plan"`, `plan_version: 1`, `strict`, `valid`,
`server_verified: false`, execution limits, estimated `tools/call` totals, and
an ordered scenario/size inventory. Each size gives its page count and active
checks. Per-scenario and workload totals separately count measured and warmup
calls; a non-paginated size counts as one page. Assertion totals count active
predicate types by check and configured size, not instances across repeats.
Each check includes a `role` of `primary` or `secondary`. Use the pair
`(role, name)` to identify a check, since a secondary check can be named
`primary`. Diagnostics for a specific check supply the same `role` and
the name in `check`. Other diagnostics have a null role.
Plan version 1 is separate from measurement format 2.

A diagnostic has a stable `code`, `severity`, `message`, remediation `hint`, and
applicable scenario, size, and check. Error examples include
`arguments.size_arg_conflict`, `arguments.unresolved_template`,
`arguments.duplicate_call_sequence`, `assertions.page_count_length`, and
`workload.call_budget_exceeded`. A hard compile error can return a diagnostic
without scenario inventory if there is no executable plan.

- **Exit 0:** locally valid. Normal mode permits non-blocking warnings.
- **Exit 2:** hard errors in any mode; warnings also reject `--strict`. Info
  entries do not block. `run` and `check` accept the same `--strict` rules.
- Exit 1 remains an actual measured policy/correctness failure, not a plan result.

Warnings cover missing completeness, literal template keys, inactive settings,
implicit whitespace trimming, and more than 10,000 calls without an explicit
call budget. The `arguments.literal_template_key` warning covers literal
`{size}` and `{page}` in keys supplied through `size_arg`, `arguments` and
`pages`, including nested keys. Only values support substitution.
The call count threshold is advisory in normal mode. Intentional duplicate
sequences allowed by `allow_duplicate_calls` report as information; the waiver
still applies only between sizes of that scenario.

Arguments, manifests, server commands and URLs are not shown by default.
`--show-arguments --json` explicitly includes resolved tool arguments, in the
same page order used by execution, for each size. Do not copy that output into
public logs if configured arguments contain sensitive values. This flag does
not reveal the manifest body or connection settings.

## Execution limits

Under `[workload]`, optional `max_total_calls` counts all configured scenarios,
sizes and pages across measured repetitions and warmups. Equality is allowed.
An exceeded limit fails before the tokenizer or transport opens. MCPBudget
does not retry logical tool calls. Discovery, handshake, and SDK HTTP stream
reconnections (including resumption GETs) are not logical `tools/call` requests.

Optional `max_total_duration_seconds` uses monotonic wall time beginning
before transport startup. It includes connection, discovery, calls, in-run
processing, and cleanup. Time spent reading the plan, loading tokenizer
vocabulary, checking completed evidence and writing output is outside this
execution deadline. The tool starts no new call after observing the deadline
and requests cancellation of in-flight work. Transport cleanup can be
cancel-shielded and outlast the nominal deadline. This is not a hard
millisecond guarantee and cannot promise a remote operation is undone.
Per-request and discovery/startup settings retain their existing roles.
A timed-out/partial run returns exit 2 with `duration_budget` and does not
write or replace a measurement artifact. Neither total limit changes
measurement fingerprints.

## Completeness, pages, and exactness

Use `expected_count`, `count_equals_size`, expected IDs, exact records or
`expected_page_counts` to specify intended completeness. A structure-only rule
such as `required_fields` cannot establish it. An explicit `expected_count = 0`
is valid.

Set `expected_page_counts = [2, 2]` in the primary or secondary `assert` block
to check the number of extracted records separately for both pages in each
**measured** repetition. Every configured call, including an implicit single
call, requires one entry in its original page order. The sum must agree with
all applicable aggregate constraints. An optional fixture manifest may
provide the vector per scenario size; an inline vector cannot contradict
it. This checks the page assignment, not just total size: `[4, 0]` fails the
example even though both splits total four. Dynamic pages can keep using
only aggregate assertions. Warmups keep their existing timeout/response
bounds and are not correctness trials.

For `text_lines`, `line_whitespace = "strip"` is the historical default:
leading/trailing whitespace is trimmed for lines and prefix remainders.
`"preserve"` keeps whitespace verbatim within the extracted line/remainder,
does not normalize Unicode, and uses only actual empty lines for blank
handling. Configured prefixes match literally in preserve mode. With
`trailing_size`, the recognized column delimiter and size are not part of
the name; this existing parser requires a size unit at the end. Strict
preview asks for an explicit whitespace choice. `trailing_size` without
`prefix_tags` remains inactive and is diagnosed.

For `exact_records`, `exact_records_mode = "listed_fields"` keeps historical
behavior: require the listed top-level fields, allow extra ones, and compare
listed values recursively with exact JSON types and keys.
`exact_records_mode = "full"` also requires the entire top-level key set to
match, in ordered or ID-keyed matching. Both modes reject extra nested keys
inside an expected object and keep `true` distinct from `1`. The setting does
not change `expected_values`, which is still a listed-field predicate.

Checks reading the same records share field requirements. If one uses
`full` and another requires unique IDs, each expected record must include
the required ID field, even when the first check disables `unique_ids`.
An explicitly empty result remains valid when all counts allow it.

Two full lists must also agree on which values occur together. For example,
`(id=a, alt=x), (id=b, alt=y)` conflicts with `(id=a, alt=y), (id=b, alt=x)`
even if one list uses `id` and the other uses `alt`. Reordering whole rows
is allowed for unordered matching. A contradiction returns `config.invalid`
in preview and a configuration error in run/check before startup. Planning
checks these necessary conditions without searching every possible solution
for partial records or joining unrelated paths.

Changing the effective basis of a check changes its fingerprint. Retake
the baseline; old totals cannot prove a new per-page, normalization or
full-field constraint. The [format 2 contract](workload-contract.md)
describes the narrowly scoped optional evidence fields.

## Verification transparency (`--explain`)

Pass `--explain` to `mcpbudget workload plan` or `mcpbudget workload check` in
text mode to inspect what each scenario, size, and projection checks, verifies,
or leaves unchecked:

~~~sh
mcpbudget workload plan -c examples/workload-gate.toml --strict --explain
mcpbudget workload check -c examples/workload-gate.toml --strict --baseline examples/workload-gate-baseline.json --current examples/workload-gate-baseline.json --explain
~~~

- **`workload plan --explain`** reports configuration intent only (`configured`
  or `not_configured` per property and budget cap) without contacting the MCP
  server. Local plan acceptance never emits `PASS` or `verified`.
- **`workload check --explain`** uses the compiled plan, verified format-2
  trial evidence on both sides, and the existing comparison verdict without
  recomputing assertions or budgets. Each property reports `verified`,
  `failed`, `not_configured`, or `insufficient_evidence` (for example after an
  extraction error, on an empty `0`-record result where no field values were
  observed, or when format-2 combines ordering with a record/ID failure).
- A passing row can still have limited evidence. A projection needs at least
  one verified assertion beyond extraction and no unresolved configured
  properties to be `verified`. An observed failure takes precedence. An empty
  value rule adds no evidence. Empty or indistinguishable templates cannot
  demonstrate relative order.
- A matched expected count of zero establishes the count. No record values
  were observed in that trial. Secondary summaries count such results
  separately from verified nonempty results. An extraction error is never
  counted as an observation of an empty result.
- On passing rows the same scope applies to reductions, unchanged token
  estimates and growth. A response cap or per-result cap by itself puts no
  limit on growth relative to the baseline.
- Cost notes describe the verified scope of the primary and secondary checks.
  A verified count alone cannot establish ID membership or other field values.
  Expected IDs check identity separately from payload values. Their ordering
  and distinguishable template positions are reported only when verified.
  In listed-fields mode, an empty template leaves that position open.
  For example, with `id_field = "code"`, `exact_records = [{code="A"}, {}]`
  checks one ID. Adding `expected_values = {code="A"}` constrains the ID on
  every row. Since the local ID condition is already implied by the constant,
  it supplies no relative-order evidence. Neither rule checks a non-ID value.
  A constant rule on another field alone leaves ID membership and other field
  values unchecked. Constant rules apply only to observed records.
- Ordered IDs are a sequence of normalized identifiers, not a full row-value
  test. Repeated IDs (for example `A, B, A`) may permit swaps within equal-ID
  positions. Distinct expected IDs or a sufficient certificate that the checked
  position constraints are mutually exclusive can establish record order.
  Otherwise, the report distinguishes a matched ID sequence from genuinely
  local constrained positions; success of overlapping partial templates does
  not prove which original row occupied a position. Equal effective constraints
  after applying common constants and normalized IDs supply no order evidence.
  Integer `1` and string `"1"` share an ID, but remain distinct typed record
  fields; `"01"` and `"-0"` are strings without integer ID aliases.
  In full mode the entire extracted row sequence is pinned; identical full
  rows cannot be distinguished. A finite coverage certificate is conservative,
  not a new satisfiability solver. Failure, empty or indeterminate observations
  cannot establish a positive compound order claim.
- Ordering here is the sequence of extracted records concatenated in planned
  call order. `expected_page_counts` separately checks each page assignment;
  `expected_total_ids` checks a multiset across pages and cannot impose order
  by itself. A listed template or constant still leaves other fields outside
  its check, even when every identifier is fixed. The same qualification is
  visible before the Markdown details section.
- Without a completeness constraint, the note shows the baseline and current
  trial counts or ranges. It says “fewer records” only if every current count
  is below every baseline count. Overlapping ranges stay descriptive. The
  report cannot infer which records disappeared. None of these observations
  introduces an implicit assertion or changes the exit code.
- `--explain` is text-only: combining `--explain` with `--json` (including a
  group-level `--json`) exits `2` with the standard JSON error envelope before
  reading files, calling servers, or writing outputs.
- Default output without `--explain`, plan JSON v1, workload format 2, CSV,
  fingerprints, and exit codes (`0`/`1`/`2`) remain unchanged.
- Reports omit commands, URLs, resolved tool arguments, manifest contents,
  expected record values, private extractor path and assertion field names,
  and response bodies, and never claim verified
  optimization when correctness fails or the baseline is invalid.

## PR summaries with Markdown

In a checkout containing Phase 5.2, use `workload check --markdown PATH`.
The file is available with the normal terminal view, `--json` or `--explain`.
The two stdout modes remain mutually exclusive. This option belongs to
`check` only. It never changes the reference, the comparison policy or the
saved measurement format.

```sh
mcpbudget workload check -c examples/workload-gate.toml --strict \
  --baseline examples/workload-gate-baseline.json --allow-calls \
  --output current.json --omit-timing --csv current.csv \
  --markdown live.md --json > decision.json
mcpbudget workload check -c examples/workload-gate.toml --strict \
  --baseline examples/workload-gate-baseline.json --current current.json \
  --markdown replay.md --explain
```

Read each size separately. Returned records and response tokens are nearest-rank
medians. Valid records use the minimum across trials. A missing useful-result
cost is printed as `n/a`. Failure details stay visible, including the side,
trial numbers and secondary check names. Scope and unchecked completeness stay visible
when details are collapsed. Expand a passing row to map each secondary name
to its checks and inspect the limits. A reduction with a missing record or an invalid baseline fails the
check. Structural checks alone cannot prove field values. Measurements cover
local serialization of the server result, with no claim about model delivery
or billing.

Use public scenario and secondary check names. Markdown omits configuration
paths, arguments, raw bodies, expected values, revision strings and free-form
error messages. Unknown diagnostic codes become `unknown`. Treat the JSON
measurement saved by `--output` separately. It includes canonical arguments
and may be sensitive.

Exit 0 and 1 produce complete reports. On preparation, compatibility, execution
or write errors the CLI exits 2. Use distinct files for all inputs and outputs,
including the fixture manifest. An earlier Markdown survives errors before
its atomic replacement. JSON and CSV are written first. Each replacement is
atomic independently and a later error cannot roll back an earlier file.

### GitHub Actions

The [repository workflow](../.github/workflows/context-budget.yml) uses
read-only contents access, checkout without persisted credentials and locked
dependencies. After checkout, setup and tokenizer preparation, use this step
with the repository's [helper](../scripts/job_summary.py).

```yaml
permissions:
  contents: read
```

Add the following entry to the job’s steps.

```yaml
- name: Check the workload and write the job summary
  run: |
    uv run --locked --no-dev python scripts/job_summary.py \
      mcpbudget workload check -c examples/workload-gate.toml \
      --baseline examples/workload-gate-baseline.json --allow-calls \
      --output workload-current.json --omit-timing > workload-gate-report.json
```

The helper adds `--json` and `--markdown`, uses a fresh temporary directory
and forwards the CLI JSON to stdout. Only an exit of 0 or 1 with matching
boolean `passed`, nonempty scenario results and a complete matching report
can append to `GITHUB_STEP_SUMMARY`. The step returns the check status, so
a regression remains visible and fails the job. Empty output even at exit 0,
invalid JSON, missing or truncated Markdown, or a summary write failure
fail the integration with exit 2. Other CLI errors skip the summary. Do not
reuse a report from an earlier run. No PR comment credentials or automatic
baseline updates are needed. Run only reviewed fixture commands in an
unprivileged job without secrets.
