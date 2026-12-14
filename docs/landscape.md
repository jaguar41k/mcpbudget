# What existing tools already do

Research supplement, 14 December 2026. This is a review of public documentation,
source and issue reports. No competing CLI or external server was run for this
review. Search covered GitHub, PyPI and vendor docs, using terms including
`MCP token budget CI baseline`, `tools/call response size regression`,
`MCP structuredContent duplicate` and `MCP pagination tokens`. The table
records documented capabilities. Omission does not establish that a feature is
absent. Recheck moving links before publishing any comparisons.

## Response workload capabilities

The closest precedent is [Repowise's retrieval test](https://github.com/repowise-dev/repowise/blob/main/tests/unit/server/mcp/test_retrieval_guard.py).
It exercises local search with the default limit and a limit of ten. For each
configuration it checks median estimated response tokens, precision and coverage
against a saved baseline. [Engineering Corpus](https://engineeringcorpus.com/docs/benchmark-method)
also measures efficiency per relevant hit. It divides total answer tokens by the
number of relevant files in the top ten. Neither the ratio nor the idea of
testing quality alongside cost is new.

The comparison below concerns **tool results**. A dash means the cited sources
did not establish that capability. “Custom” means the test author supplies the
logic. “Scaling” means comparing the same workload at different input sizes.
“Revision gate” requires comparing estimated response tokens to a previous
build. A saved request fixes inputs but cannot freeze a live data source.

| Source | Parameterized calls | Scaling | Correctness assertions | Completeness | Revision gate | Tokens per useful result | Reproducible fixtures |
| --- | --- | --- | --- | --- | --- | --- | --- |
| [Repowise](https://github.com/repowise-dev/repowise/blob/main/tests/unit/server/mcp/test_retrieval_guard.py) | Query and limit | Two search settings scored separately | Precision and coverage floors | Expected file coverage with tolerance | Yes, median by setting | — | Sample repository and labeled questions |
| [Portal MCP](https://github.com/subsquid-labs/portal-mcp-server/blob/main/scripts/README.md) | Recorded reference calls | — | Totals, result structure and text parity | Skipped or repeated rows fail | [Characters](https://github.com/subsquid-labs/portal-mcp-server/blob/main/scripts/quality-baseline.json) only for the size gate | — | Offline cases plus separate live checks |
| [Glean MCP Server Tester](https://github.com/gleanwork/mcp-server-tester/blob/main/docs/assertions.md) | Arguments in tests | Custom | Equality, schema and predicates | Custom count or ID checks | Text byte bounds and snapshots | — | [Playwright specs](https://github.com/gleanwork/mcp-server-tester) |
| [mcp-testbench](https://pypi.org/project/mcp-testbench/) | JSONL replay | — | Text, structured subset and field equality | Custom expected fields | — | — | Saved requests and expectations |
| [mcp-fuzz](https://github.com/vishalhabib99/mcp-fuzz) | Schema-generated inputs | — | Behavioral checks | — | Response length outliers | — | — |
| [LAP](https://github.com/lCrazyblindl/lap/blob/main/experiments/response_costs.py) | [Explicit arguments](https://github.com/lCrazyblindl/lap/blob/main/experiments/response_fixtures.json) | — | — | — | [Single measurement per fixture](https://github.com/lCrazyblindl/lap/blob/main/docs/RESPONSE-COSTS.md) | — | Fixed calls, some network inputs |
| [mcp-context-budget](https://pypi.org/project/mcp-context-budget/) | — | — | — | — | Lockfile estimate ceiling | — | Recorded responses for compression |
| [mcp-tokens](https://github.com/sd2k/mcp-tokens) and [mcp-size](https://github.com/zororaka00/mcp-size) | — | — | — | — | Catalog only | — | — |
| [ContextPro evaluation](https://github.com/AlaeddineMessadi/contextpro-mcp/blob/main/docs/benchmarks/2026-09-07.md) | Fixed retrieval tasks | Fixed top five | Required-file scoring | Complete sets and recall | Strategies compared on one revision | — | Frozen archive and scripted tasks |
| [Engineering Corpus](https://engineeringcorpus.com/docs/benchmark-method) | Fixed queries | Ranking cutoffs only | Ranking quality gates | Recall against labels | Ranking gate | Yes, relevant files | Pinned repositories and recorded grades |

**Remaining hypothesis.** A server maintainer can reuse one comparison across
projects that checks exact expected records at each limit and shows the
corresponding token delta between revisions. An aggregate median can hide a
regression at the largest size. A coverage average can hide a missing record.
The [three proposed pilots](research.md#three-priority-validation-workflows)
should test whether this saves work compared with adding a few assertions and a
token counter to the project's existing suite.

## M0 overview

| Project | What the maintainer can already do | Implication for MCPBudget |
| --- | --- | --- |
| [mcp-tokens](https://github.com/sd2k/mcp-tokens) | Inspect a server, use local tiktoken or an Anthropic token counter, save JSON, fail on absolute or percentage growth. | A tokenizer and a catalog diff alone have little novelty. |
| [mcp-size](https://github.com/zororaka00/mcp-size) | Break down definitions including input and output schemas, compare a baseline and enforce budgets. | Even field-level diagnosis is an existing feature. |
| [tool-tax](https://pypi.org/project/tool-tax/) | Probe stdio servers, inspect files, diff catalogs in PRs and try lazy schema loading. | Leave proxying and client configuration to specialist tools. |
| [mcp-context-budget](https://pypi.org/project/mcp-context-budget/) | Select tools, check schema and response estimates via a lockfile and compress saved responses. Its documented live stdio inspection ends after listing tools. | A distinct workflow would exercise a candidate build on fixed local inputs. |
| [LAP](https://pypi.org/project/lap-score/) and its [response experiment](https://raw.githubusercontent.com/lCrazyblindl/lap/main/docs/RESPONSE-COSTS.md) | Gate menu size, estimate OpenAPI payloads and publish measured MCP calls from an explicit allowlist. The experiment describes one call per fixture and distinguishes text and structured representations. | Allowlisting and tokenized reference data also have precedent. Compare repeated observations for matching inputs across revisions. |
| [Glean MCP Server Tester](https://github.com/gleanwork/mcp-server-tester) | Write Playwright tests with response-size and snapshot assertions. | An isolated size ceiling is already easy to express. |
| [mcp-fuzz](https://github.com/vishalhabib99/mcp-fuzz) | Generate test inputs, flag response-length outliers and estimate token cost with a character heuristic. | Controlled data and fixed requests matter more for reproducibility than automatic coverage. |
| [mcp-testbench 0.4.0](https://pypi.org/project/mcp-testbench/0.4.0/) and [mcp-java-testkit](https://github.com/senor14/mcp-java-testkit) | Test contracts with snapshots. The Python tool classifies breaking changes and replays calls. The JVM toolkit includes catalog and individual tool budgets. | A compatible schema can still return much more data. Target that failure alongside existing contract tests. |
| [Langfuse tracing](https://langfuse.com/docs/observability/features/mcp-tracing) and [usage tracking](https://langfuse.com/docs/observability/features/token-and-cost-tracking) | Correlate client and server traces and record LLM usage and cost. | Runtime usage answers a different question from the estimated size of a controlled fixture. |
| [mcpcost](https://mcpcost.ulehla.dev/) | Browse searchable server pages and changes in advertised tool costs. Its CLI also supports a budget. | Another catalog directory would duplicate existing work. Publish equivalent, pinned workloads if the research track proceeds. |

## What should a regression test catch?

| Reported problem | Reproducible test to try |
| --- | --- |
| [MCP proposal 1576](https://github.com/modelcontextprotocol/modelcontextprotocol/issues/1576) and [discussion 2812](https://github.com/modelcontextprotocol/modelcontextprotocol/discussions/2812) discuss repeated definitions and ways clients can avoid loading all of them. | Measure a full, consistently sorted catalog. Keep field estimates separate and label the result as potential exposure. |
| [GitHub MCP 1297](https://github.com/github/github-mcp-server/issues/1297) describes expensive retries with smaller pages. A later comment points to cursor support. [GitHub MCP 2383](https://github.com/github/github-mcp-server/issues/2383) describes large nested fields per item. | Seed a local fake with long review bodies. Measure the same requested page sizes before and after a change. Check actual item counts so an empty result cannot pass as an optimization. |
| [Playwright MCP 1216](https://github.com/microsoft/playwright-mcp/issues/1216) discusses repeated page snapshots, noisy console output and a possible extra call when a snapshot is omitted. | Use fixed local pages of increasing complexity. Distinguish the size of one call from total bytes needed to complete the same task. |
| [Microsoft Agent Framework 7866](https://github.com/microsoft/agent-framework/issues/7866) reports duplicated content. [VS Code 290063](https://github.com/microsoft/vscode/issues/290063) reports one representation displacing the other. | Return the same data in text and structured forms, then vary one field. Report each view and a serialized full-result estimate independently. |

These are historical reports, not assertions about today's releases. A protocol
proposal does not create an enforced limit. The tests in the table are proposals.
