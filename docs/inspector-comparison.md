# MCP Inspector and MCPBudget

21 December 2026 · [Inspector 2.20.0](https://github.com/modelcontextprotocol/inspector/releases/tag/2.20.0)
and [MCPBudget 0.2.0](https://github.com/jaguar41k/mcpbudget/releases/tag/v0.2.0).
This is a local functional comparison on a synthetic server. It makes no
performance, market-share or provider billing claims.

## Where the tools overlap

Inspector offers a web interface, CLI, TUI and experimental persistent connections.
Its [CLI](https://github.com/modelcontextprotocol/inspector/blob/2.20.0/clients/cli/README.md)
supports machine-readable results, tool schema portability checks, load
scenarios, absolute thresholds and comparisons against a compatible load
baseline. Those comparisons cover latency, successful throughput and error
rate. The [smoke guide](https://github.com/modelcontextprotocol/inspector/blob/2.20.0/docs/cli-smoke-testing.md)
shows shell assertions with jq. For a known field or a few calls, this can be sufficient.

The [draft roadmap](https://github.com/modelcontextprotocol/inspector/blob/2.20.0/docs/inspector-roadmap-2026-h2.md)
discusses replay, comparisons and assertions in sections 5.2, 5.3 and 5.6.
These proposals carry no release guarantee. The reviewed CLI and source did
not reveal a built-in model-token regression budget tied to useful-record
checks. A custom pipeline can implement one. Compare maintenance effort and
coverage against that alternative, including the cost of writing assertions.

## Local check

macOS ARM64, Node 24.24.0, Python 3.12, locked MCP SDK 2.3.0, o200k_base.
Use the MCPBudget 0.2.0 checkout with its locked environment active and a
separate installation of Inspector 2.20.0. Keep the fixture local. For each
variant normal, inflated and missing, run the following in a disposable copy.
Capture exit codes separately. The second and third checks intentionally fail
in MCPBudget. Set variant to the desired name before each run.

~~~sh
variant=normal
mcp-inspector --cli --format json --method tools/call --tool-name list_items \
  --tool-args-json '{"limit":4}' -- "$VIRTUAL_ENV/bin/python" \
  examples/workload_gate_server.py --variant "$variant"
mcp-inspector --cli --format json --method tools/call --tool-name list_items \
  --tool-args-json '{"limit":4}' --load --load-requests 3 --load-concurrency 1 \
  --load-max-error-rate 0 -- "$VIRTUAL_ENV/bin/python" \
  examples/workload_gate_server.py --variant "$variant"
sed 's/gate_server.py"]/gate_server.py", "--variant", "'"$variant"'"]/' \
  examples/workload-gate.toml > comparison.toml
mcpbudget workload check --strict --allow-calls -c comparison.toml \
  --baseline examples/workload-gate-baseline.json --json
~~~

MCPBudget ran the original sizes 2 and 4 twice each. The table shows size 4.
Inspector ran one direct call and three load calls per variant. The load
check tested only error rate. Timing comparisons would require a different design.

| Variant | Returned | Inspector call exit | Load successes | Estimated response tokens | MCPBudget check |
|---|---:|---:|---:|---:|---|
| Normal | 4 | 0 | 3/3 | 118 | 0 |
| Extra metadata | 4 | 0 | 3/3 | 318 | 1, budget |
| Missing item | 3 | 0 | 3/3 | 97 | 1, correctness |

All calls returned valid MCP results. Piping the direct JSON result through
`jq -e '.result.structuredContent.items | length == 4'` caught the missing
item. Extra metadata preserved the records and exceeded the configured
zero-growth token budget.

## Equal-cost substitution

In a temporary fixture copy, replace the padding assignment in the inflated
branch with `payload["items"][0]["value"] = 9` before both channels are
serialized. Restrict sizes to [4]. For each contract below, record a fresh
normal baseline and then select the modified variant. Keep the contract
unchanged within each pair.

- With the bundled checks, 118 tokens became 118. The count, unique IDs,
  field presence and channel agreement held. Strict check returned 0.
- Add the following under the assertion section and record a new baseline.

~~~toml
exact_records = [
  {id="item-1", value=1}, {id="item-2", value=2},
  {id="item-3", value=3}, {id="item-4", value=4}
]
~~~

MCPBudget returned 1 for exact_records. Inspector returned 0 for the direct
call. A jq check for both length 4 and first value 1 returned 1. This targeted
check only covers one value. A pass has meaning only within the chosen
contract. An explicit statement of unchecked properties is a priority for
the [roadmap](../ROADMAP.md).

Use Inspector to discover tools and inspect example responses. Define trusted
synthetic inputs and expectations separately. Run MCPBudget against that
fixture. Do not copy secrets, unrestricted commands or raw user results into CI.
