# MCPBudget

MCPBudget is an open-source regression testing framework for measuring MCP context consumption and verifying that optimizations preserve expected results.

A server can return fewer tokens by losing a record. MCPBudget checks the expected records and the token budget together. Use it to catch larger tool definitions, unexpected response growth or missing data before merging a server change. Local fixtures require no model API key.

## Quickstart

Python 3.11+ and [uv](https://docs.astral.sh/uv/) are required for these steps.
Install the CLI with `python -m pip install mcpbudget-cli==0.2.0`. For the
reproducible examples below, start in the [v0.2.0 source tree](https://github.com/jaguar41k/mcpbudget/tree/v0.2.0) or extracted
source distribution. Keep the examples beside the project. The installed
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

## Real-world impact

MCPBudget identified the cost of indentation in `directory_tree` on the
official Filesystem Server 2.4.3. We compared it with a **local experimental
modification** on a deterministic flat fixture of 500 files using `o200k_base`.

| Estimated tokens | Official 2.4.3 | Local experiment | Reduction |
|---|---:|---:|---:|
| Serialized SDK result | 27,027 | 14,026 | 48.10% |
| Raw text | 11,002 | 6,003 | 45.44% |

We proposed compact output in [issue #5970](https://github.com/modelcontextprotocol/servers/issues/5970).
Upstream maintainer cliffhall implemented the opt-in `--compact-tree` flag in
[PR #5995](https://github.com/modelcontextprotocol/servers/pull/5995), merged December 20, 2026.
On December 21, [release PR #6003](https://github.com/modelcontextprotocol/servers/pull/6003)
was open and [npm](https://www.npmjs.com/package/@modelcontextprotocol/server-filesystem)
listed 2.5.0 as latest. Publication of the flag was still pending.
The figures above predate that implementation. MCPBudget runs independently of the server.
[Historical benchmark and methodology](https://github.com/jaguar41k/mcpbudget/blob/main/benchmarks/filesystem/README.md)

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
