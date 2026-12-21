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
