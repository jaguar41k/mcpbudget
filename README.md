# MCPBudget

MCPBudget is an open-source regression testing framework for measuring MCP context consumption and verifying that optimizations preserve expected results.

A server can return fewer tokens by losing a record. MCPBudget checks the expected records and the token budget together. Use it to catch larger tool definitions, unexpected response growth or missing data before merging a server change. Local fixtures require no model API key.

## Real-world impact

The official MCP Filesystem Server [shipped `--compact-tree` in 2.6.0](https://github.com/modelcontextprotocol/servers/pull/6003).
After measuring the token cost of indentation in `directory_tree` with MCPBudget,
we [proposed compact JSON](https://github.com/modelcontextprotocol/servers/issues/5970).
Upstream maintainer cliffhall [implemented the opt-in flag](https://github.com/modelcontextprotocol/servers/pull/5995).

On a synthetic tree with 1,000 entries, enabling the flag reduced estimated
response tokens by **47.08%** (56,727 → 30,021). MCPBudget verified all 1,000
entries against the expected records and rejected a smaller response that
omitted one entry. [See how we measured it](#filesystem-benchmark).

## Quickstart

Install with Python 3.11 or newer and run four checks against the bundled
local MCP server. The demo needs no repository, Git, Node.js or API key.

```sh
python -m pip install mcpbudget-cli==0.4.0
mcpbudget demo
mcpbudget demo --json
```

The four real local workload checks demonstrate unchanged data, oversized
responses, record loss, and safe reduction **within the listed-field contract**.
The individual check decisions should be 0, 1, 1, 0; the demo itself exits 0
only when those decisions, reasons and measured facts match its self-check.
The first use may download the tokenizer vocabulary. For offline use, prefetch
`o200k_base` in the same environment with a persistent `TIKTOKEN_CACHE_DIR`.
See [demo usage and JSON contract](docs/demo-command.md). Ordinary workload
execution still requires explicit `--allow-calls`.

### Repository examples

Python 3.11+ and [uv](https://docs.astral.sh/uv/) are required for these steps.
Use the v0.4.0 source checkout or unpacked source distribution for the examples.
Keep the examples beside the project. The installed
command is `mcpbudget` and the distribution name is `mcpbudget-cli`.
The first run may download dependencies and tokenizer data.

```sh
uv sync --locked --no-dev --no-editable
. .venv/bin/activate
mcpbudget --version
mcpbudget inspect -c examples/demo.toml --json
```

On Windows use PowerShell activation via `.\.venv\Scripts\Activate.ps1`.
With the locked MCP SDK 2.3.0, the demo catalog reports 171 estimated tokens.
Other SDK versions can change the catalog and invalidate examples/baseline.json.
Inspection starts the
configured server and lists tools without calling them. Review server commands
first, since a local command executes code.

## Observe catalog stability

Use the same reviewed stdio config:

```sh
mcpbudget stability -c examples/demo.toml --profile quick
mcpbudget stability -c examples/demo.toml --profile standard --fail-on order --json
```

Observe repeated complete tool lists in fresh processes and inside a process.
The default is observation only; `--fail-on` selects blocking dimensions.
Exit 0 may include an observed change outside the policy, exit 1 means the
selected policy was violated, and exit 2 means invalid or incomplete evidence.
The command never calls tools or loads a tokenizer, but starts the reviewed
server repeatedly. See [catalog stability](docs/catalog-stability.md) for
profiles, metadata boundaries, limits and a read-only CI recipe.

## Compare two verified revisions

From the v0.4.0 source tree, use the [step-by-step example](docs/verified-ab.md#first-experiment).
Generate the standalone synthetic paginated example and compare
both revisions against one full-record manifest. `plan` and `check` are offline;
`run --allow-calls` executes only the two reviewed workloads. A cheaper response
with missing required values fails. An unchanged policy can be replayed from
private paired evidence without touching either server. See [Verified A/B v1](docs/verified-ab.md)
for commands, decision/outcome semantics, profile and security limits.

### Explain a change in token count

Run this from the source directory with the environment above active.
The example compares two paginated responses. It measures both encodings
on the same calls, then writes a Markdown report offline.

```sh
python examples/verified_ab.py ab-example
cd ab-example
mcpbudget workload ab run --reference-config A.toml --candidate-config B.toml --allow-calls --save-evidence pair.json --explain-out cost.json --compare-encoding cl100k_base
mcpbudget workload ab explain --input cost.json --markdown cost.md
cd ..
```

Check the decision first. A smaller response that loses a required record
still fails. Compare the full response, text blocks and structured data
separately because these views overlap. Keep both JSON files private.
[How to read the report and replay it against the original pair](docs/explain-cost.md).

## Detect a regression

Preview the bundled workload without opening a connection. Then explicitly
allow local calls and compare the results with a trusted reference.

```sh
mcpbudget workload plan -c examples/workload-gate.toml --strict --json
mcpbudget workload check -c examples/workload-gate.toml --strict --allow-calls --baseline examples/workload-gate-baseline.json --json
```

Expect exit 0 and `"passed": true`. The gate requests two and four items,
checks IDs, fields, counts and channel agreement, and allows zero token growth.
In a disposable copy of the TOML, change the server arguments to
`["examples/workload_gate_server.py", "--variant", "inflated"]` and repeat
the check with that copy. Expect exit 1 for growth. Replace `inflated` with
`missing` to see a correctness failure even with a smaller response.

For your own server, pin the data and check the values that matter. Use
`workload run` on a known-good revision to save a reviewed reference. Keep
the fixture, assertions, extraction and sampling consistent between builds.
[Planning guide](https://github.com/jaguar41k/mcpbudget/blob/main/docs/workload-planning.md)

## CI

Add `--markdown summary.md` to a live or offline
`workload check` to get a per-size report alongside JSON. A smaller response
with missing records still fails. The [Job Summary recipe](docs/workload-planning.md#github-actions)
shows the decision in GitHub Actions with read-only permissions.

After installing the project in CI, run the same gate with the environment's
Python on PATH. Preserve its exit status and save the JSON as a build artifact.

```sh
mcpbudget workload check -c examples/workload-gate.toml --baseline examples/workload-gate-baseline.json --allow-calls --json > workload-gate-report.json
```

For checks, **0** means success, **1** means a correctness or budget failure,
and **2** means invalid input, incompatible evidence or an execution error.
Only a check grants a comparison verdict. A diff describes changes.
The [Context Budget workflow](https://github.com/jaguar41k/mcpbudget/blob/main/.github/workflows/context-budget.yml)
also exercises the catalog gate. Use synthetic arguments in stored reports.

## Filesystem benchmark

We compared the default output of [Filesystem 2.6.0 on npm](https://www.npmjs.com/package/@modelcontextprotocol/server-filesystem/v/2.6.0)
with `--compact-tree` using [Verified A/B](docs/verified-ab.md).
Each row shows one call to `directory_tree` per configuration on a synthetic tree.

| Expected entries | Default tokens | Compact tokens | Reduction | Records matched |
| ---: | ---: | ---: | ---: | ---: |
| 100 | 5,907 | 3,021 | 48.86% | 100/100 |
| 1,000 | 56,727 | 30,021 | 47.08% | 1,000/1,000 |

We estimated tokens for the serialized SDK response using `o200k_base` and
Python MCP SDK 2.3.0. We flattened the JSON in the text channel and checked
each entry's name, type, path, parent and depth against a manifest. We did
not independently verify the structured channel.

As a control, we removed one entry from the 1,000-entry fixture. The compact
response dropped to 29,987 tokens, but the check failed because the response
contained only 999 of the 1,000 required entries.

The [original benchmark](benchmarks/filesystem/README.md) used a local
modification of Filesystem 2.4.3 and a different 500-file fixture.

## Measurement and limits

Counts estimate local tokenization of compact, sorted SDK JSON. The full
response excludes top-level `_meta`. Text and structured counts are separate
views that overlap the response. Do not add them. Actual client forwarding,
caching and provider billing can differ. Assertions cover the properties you
specify. A valid plan cannot guarantee every combination is satisfiable.

**Upgrading:** 0.1.0 format 1 workloads could pass incorrect results. Retake
both sides. For 0.1.1 format 2, review `flatten_children` and changed contracts
before reuse. See [migration](https://github.com/jaguar41k/mcpbudget/blob/main/docs/workload-migration.md),
[the user guide](https://github.com/jaguar41k/mcpbudget/blob/main/docs/guide.md)
and [security boundaries](https://github.com/jaguar41k/mcpbudget/blob/main/SECURITY.md).
