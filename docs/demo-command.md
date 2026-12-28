# Standalone demo

Install `mcpbudget-cli==0.4.0` in a Python 3.11+ environment using the
[installation guide](guide.md#1-installation). From an empty folder run

```sh
mcpbudget demo
mcpbudget demo --json
mcpbudget --json demo
```

No configuration, repository, Git, Node, npm, API key, external MCP server or
client configuration is needed. There are no data, server, URL or revision
arguments. Existing `workload run` and live `workload check` still require an
explicit `--allow-calls` and a configured allowlist.

## Four real checks and the self-check

The fixed demonstration runs a bundled local Python MCP SDK stdio server with
four scenarios, using the normal strict workload plan, real Format 2 measurement,
validation, `compare_workloads` and verification-transparency model. A required
set of four inventory records has typed `id` and `value` fields. IDs, counts,
order, listed values and the two response channels are checked. Additional
top-level record fields are allowed and not checked. Zero token growth is allowed.

| Experiment | Expected individual check decision | Why |
| --- | --- | --- |
| Normal | 0 | Same required records and cost. |
| Inflated | 1 | Additional metadata is allowed by `listed_fields`, but response growth violates `max_growth_tokens`. |
| Missing | 1 | A required record disappeared; fewer tokens do not make a correctness failure an optimization. |
| Reduced | 0 | Compared to the expanded reference, all specified records/values are preserved and the estimated cost decreases; unchecked fields remain outside the guarantee. |

Each individual code is the verdict of its real comparison row (equivalent to a
single-scenario workload check). The **demo self-check** is a distinct overall
result: exit **0** means all four expected decisions, reasons and measured facts
match; exit **1** means an unexpected result; exit **2** means invalid usage,
preparation/execution failure, timeout, interruption or unavailable/incompatible
evidence. The demo does not turn intentional failures into successful savings.
Counts are measured at runtime, not prescribed token integers. The text is plain,
wraps in narrow terminals and does not rely on color. The decision engine and
ordinary CLI/JSON/CSV/Format 2 remain unchanged.

For example, one measured text run may show `Check code: expected 1; observed 1`
for the missing case, `Returned records: 4 -> 3`, and `NOT a valid optimization`.
The safe reduction has check code 0 and explicitly says `extra fields allowed`.
These facts explain why the overall demo can return 0 while two checks return 1.

## Machine-readable report

`--json` emits exactly one compact deterministic JSON object, with no banner,
progress, raw response bodies, server command arguments, or paths on stdout.
There is a separate `demo_version: 1`; it is not the Format 2 measurement format.

- `kind`: `demo`; `demo_version`: `1`; `synthetic`: `true`.
- `passed`: the overall demo self-check, **not** the combined policy verdict of
  the four workload checks. `mismatches`: safe codes for unexpected facts.
- `contract`: expected record count, listed fields, explicit allowance of extra
  fields, and growth limit. `method`: actual tokenizer, encoding, measurement and
  serialization scheme, SDK/protocol, fixture identity/fingerprint, repetitions
  and warmups. No timing fields are included in deterministic output.
- `experiments`: ordered `normal`, `inflated`, `missing`, `reduced`. Each includes
  `case`, `title`, `intended_change`, `expected`, `observed`, `matched`, and
  `mismatches`. `expected` is an independent table of the case's required code,
  reasons, correctness, record counts, budget and direction. `observed` includes
  the actual check exit code, before/after estimated tokens and serialized
  bytes, deltas, returned/valid record counts, correctness flags, errors,
  budget flags/violations, verified properties and scoped explanation. A missing
  or duplicated observation cannot pass.
- `boundaries`: measurement/trust limits; `next_step`: a concrete ordinary
  workload planning command. Arbitrary invalid argv uses the existing safe
  `{"error":{"code":"usage","message":"..."}}` envelope, exit 2. Inability
  to validate or complete a trustworthy run uses the existing execution error
  envelope, also exit 2; no partial success result is substituted.
  The Phase 5.3.1 corrective candidate checks the raw comparison row size
  against the plan and both measured artifacts before explanation. A different
  integer size is a self-check mismatch (exit 1); a missing or non-integer size
  or unusable result structure is an evidence error (exit 2). The explanation
  cannot replace an unmatched row with a plan-derived observation.

Illustrative fragment from one measured local run (numbers not fixed by schema):

```json
{
  "case": "missing",
  "expected": {"exit_code": 1, "failure_reasons": ["correctness"]},
  "observed": {
    "exit_code": 1, "baseline_records": 4, "current_records": 3,
    "baseline_tokens": 118, "current_tokens": 97,
    "failure_reasons": ["correctness"], "current_correct": false,
    "budget_passed": true
  },
  "matched": true
}
```

## Offline use and failure handling

`demo` contacts only the bundled local MCP server. The first use of tiktoken may
need a public vocabulary download. With network access, prefetch in the exact
installed environment:

```sh
export TIKTOKEN_CACHE_DIR="$HOME/.cache/mcpbudget-tokenizers"
python -c "import tiktoken; tiktoken.get_encoding('o200k_base')"
mcpbudget demo
```

On Windows use `$env:TIKTOKEN_CACHE_DIR = "$HOME/.cache/mcpbudget-tokenizers"`
in PowerShell before running the Python command. Keep the same cache directory
when going offline. A ready cache permits a local offline demo; a genuinely
cold cache without network may fail. An invalid or inaccessible cache is an
execution error, not a policy failure. Correct the directory or prefetch while
online; no silent substitution of a different tokenizer or fixed measurements.

The demo starts a bounded internal acquisition process from the current
installed Python with safe import-path mode and a private temporary directory.
It only launches a fixed in-package server module, and the official SDK's
normal bounded transport execution and cleanup are reused. The overall worker
deadline covers tokenizer preparation as well as workload execution, followed
by bounded termination/cleanup. For the public vocabulary only, the worker
honors ordinary HTTPS proxy and TLS trust environment settings; it does not
use personal netrc credentials. The local server receives the official SDK's
separate filtered environment. No proxy settings are included in output.
Interrupted or incomplete executions return 2
without a misleading success. No work/data files are written in the caller's
current directory; the tokenizer's documented cache may be populated.
The worker and server validate the expected owner before running. A Windows
virtual environment may insert its Python launcher between the owner and
interpreter. In that case the guard verifies the launcher name and its parent
and waits on the original owner. On POSIX the owner must be the direct parent.
PID 1 is valid for a direct launch inside a Linux PID namespace. A different parent
(including reparenting to PID 1) still fails the lifetime guard. The worker
and bundled server stop themselves when their expected parent disappears;
no arbitrary numeric PID is signalled by that guard.

## Next step

To check a real reviewed configuration, create `workload.toml` describing the
server, fixed fixture, assertions and budget. Begin with the non-executing
preview `mcpbudget workload plan -c workload.toml --strict` and the
[planning guide](workload-planning.md). Actual workload calls remain opt-in.

All counts estimate canonical serialized SDK `CallToolResult` JSON without
`_meta`. They are not actual LLM context, provider billing, prompt-cache
usage, or proof of values outside the declared contract. This command is a
local synthetic self-check, not a user study or independent acceptance.
