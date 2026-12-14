# Research and validation • 14 December 2026

**Test the cost of returning the required records at each requested size.**
A projection change can increase the cost of every row without changing a tool
definition. Dropping rows can make the response cheaper. In a [published
ContextPro evaluation](https://github.com/AlaeddineMessadi/contextpro-mcp/blob/main/docs/benchmarks/2026-09-07.md),
one smaller response omitted a required source file. Check counts, identifiers
and required fields before crediting savings. These checks cover only the
properties specified by the fixture.

We reviewed public specifications, release metadata, source and issue reports. The matrix describes documented capabilities. We did not run competitors, contact maintainers, or measure third-party servers. Issue reports are historical evidence and may describe fixed behavior.

## Evidence that changes the design

* [MCP discussion 2036](https://github.com/modelcontextprotocol/modelcontextprotocol/discussions/2036) reports tool-count growth across services. [Discussion 2812](https://github.com/modelcontextprotocol/modelcontextprotocol/discussions/2812) describes session overhead from schemas. A client can filter, cache or defer tools. Measure the SDK-visible catalog and label that boundary.
* [GitHub MCP 2383](https://github.com/github/github-mcp-server/issues/2383) identifies nested issue bodies in project listings. [1297](https://github.com/github/github-mcp-server/issues/1297) reports trouble even on a small page of review comments. Both are closed. Use deterministic fixtures varying row width as well as page length, one factor at a time.
* [Protocol issue 2210](https://github.com/modelcontextprotocol/modelcontextprotocol/issues/2210) describes large unpaged results. Discovery pagination does nothing to constrain a particular tool's result. The latter requires a separate, explicitly authorized experiment.
* [Agent Framework 7866](https://github.com/microsoft/agent-framework/issues/7866) reports duplicated content, while [VS Code 290063](https://github.com/microsoft/vscode/issues/290063) reports structured output taking precedence. A serialized result and the content delivered to a model are different quantities.
* [Protocol issue 3394](https://github.com/modelcontextprotocol/modelcontextprotocol/issues/3394) raises retry side effects. Do not retry active calls implicitly or infer safety from annotations.

## M2 and M3 decision

[Repowise](https://github.com/repowise-dev/repowise/blob/main/tests/unit/server/mcp/test_retrieval_guard.py)
already checks response token growth and file coverage together.
[Engineering Corpus](https://engineeringcorpus.com/docs/benchmark-method)
measures tokens per relevant hit. The [seven-capability comparison](landscape.md#response-workload-capabilities)
suggests a narrower hypothesis. Maintainers of different servers might reuse a
test that compares two builds at each declared limit, requires the expected
records, and reports serialized response tokens per validated result without an
LLM. A synthetic demonstration can establish feasibility. It cannot establish
demand, exclusivity or general semantic equivalence.

## M0 competitive map

| Existing work | Documented overlap | Implication |
| --- | --- | --- |
| [mcp-tokens](https://github.com/sd2k/mcp-tokens), [mcp-size](https://github.com/zororaka00/mcp-size) | Token breakdowns, comparisons, CI checks, including output-schema analysis in mcp-size | Schema counting alone is commodity functionality. |
| [tool-tax](https://pypi.org/project/tool-tax/) | Stdio probing and PR reporting | Avoid making PR comments the product. |
| [mcp-context-budget](https://pypi.org/project/mcp-context-budget/) | Local lock files, selection, schema/response budgets and recorded fixture compression | Compare live measurements over controlled inputs. |
| [LAP](https://github.com/lCrazyblindl/lap) and its [response experiment](https://github.com/lCrazyblindl/lap/blob/main/docs/RESPONSE-COSTS.md) | Scoring, growth checks and actual allowlisted, credential-free calls with content analysis | Even read-only response measurement has precedent. Make repeated series and baseline compatibility primary. |
| [Subsquid Portal](https://github.com/subsquid-labs/portal-mcp-server/blob/main/scripts/README.md) | In-repo catalog and performance tests with baselines | Evidence for extracting a reusable workflow. Do not replace domain assertions. |
| [MCP Inspector](https://github.com/modelcontextprotocol/inspector), [Glean MCP Server Tester](https://github.com/gleanwork/mcp-server-tester) | Protocol exploration, test assertions, snapshots and size checks | Complement contract suites with cost deltas on matched scenarios. |
| [Langfuse](https://langfuse.com/docs/observability/features/token-and-cost-tracking) | Observed provider usage and inferred costs | Keep CI measurements independent of production traces. |
| [ModelScope MCPBench](https://github.com/modelscope/MCPBench) | Agent task accuracy, latency and token consumption | Avoid model-dependent comparisons and the occupied name. |

See the [source-by-source review](landscape.md) for additional comparisons.

## Protocol and feasibility

[Latest](https://modelcontextprotocol.io/specification/latest) resolved to [2026-07-28](https://modelcontextprotocol.io/specification/2026-07-28). [Versioning](https://modelcontextprotocol.io/specification/2026-07-28/basic/versioning) covers modern per-request metadata and legacy initialization. Use the [official Python SDK](https://github.com/modelcontextprotocol/python-sdk/tree/v2.3.0) ([PyPI 2.3.0](https://pypi.org/project/mcp/2.3.0/)) for negotiation, transport and model decoding. The [tools specification](https://modelcontextprotocol.io/specification/2026-07-28/server/tools) permits changing availability with authorization. [Pagination](https://modelcontextprotocol.io/specification/2026-07-28/server/utilities/pagination) requires opaque cursors, including the empty string. Follow until absent or null, fail on limits, never return a partial success. [Transport cancellation](https://modelcontextprotocol.io/specification/2026-07-28/basic/transports) depends on the binding.

A clean uv environment on macOS arm64 resolved Python 3.12.16, mcp 2.3.0, Pydantic 2.14.4, Typer 0.29.3, Rich 15.0.0, tiktoken 0.14.0, pytest 9.2.0, pytest-asyncio 1.5.0, Ruff 0.17.7 and mypy 2.4.1. Both o200k_base and cl100k_base loaded locally. [tiktoken](https://github.com/openai/tiktoken) requires vocabulary files on a cold machine. [Cache behavior](https://github.com/openai/tiktoken/blob/main/tiktoken/load.py) and [encoding definitions](https://github.com/openai/tiktoken/blob/main/tiktoken_ext/openai_public.py) matter for offline CI.

## Name checks

Anonymous GETs on the review date returned HTTP 404 for both exact PyPI project endpoints [mcpbudget](https://pypi.org/pypi/mcpbudget/json) and [mcpbench](https://pypi.org/pypi/mcpbench/json). GitHub public repository search for [mcpbudget in names](https://api.github.com/search/repositories?q=mcpbudget+in:name) returned zero. [mcpbench in names](https://api.github.com/search/repositories?q=mcpbench+in:name) returned 19 substring matches including ModelScope and [another exact repository name](https://github.com/David-Wu1119/MCPBench). [mcpbench-platform](https://pypi.org/project/mcpbench-platform/) also exists. Use MCPBudget provisionally and call the future dataset **MCPBudget benchmarks**. GitHub names are owner-scoped. No owner was specified. Search and 404s cannot establish registration eligibility, trademark clearance or future availability. Recheck before release. Nothing reserved.

## Candidate projects and falsifiable experiments

These are leads from public repositories, not users or endorsements. Start with synthetic data or local stubs. No live service is required or authorized.

| Project | Proposed test |
| --- | --- |
| [GitHub MCP](https://github.com/github/github-mcp-server) | Same project items with short and long issue bodies |
| [Reference servers](https://github.com/modelcontextprotocol/servers) | Filesystem tree depth and fan-out against a temporary directory |
| [Playwright](https://github.com/microsoft/playwright-mcp) | Accessibility snapshot of a generated local table at three row counts |
| [Chrome DevTools](https://github.com/ChromeDevTools/chrome-devtools-mcp) | Bound console listing growth with synthetic logs |
| [Azure DevOps](https://github.com/microsoft/azure-devops-mcp) | Compare catalog footprint across domain selections |
| [AWS Labs](https://github.com/awslabs/mcp) | Track catalog changes per pinned server separately |
| [MongoDB](https://github.com/mongodb-js/mongodb-mcp-server) | Seeded local documents, fixed limit with different projections |
| [Supabase](https://github.com/supabase/mcp) | Schema listing on synthetic local tables with added columns |
| [MCP Atlassian](https://github.com/sooperset/mcp-atlassian) | Mock Jira pages with and without descriptions |
| [dbt](https://github.com/dbt-labs/dbt-mcp) | Definition overhead for a fixed enabled tool set |
| [Subsquid Portal](https://github.com/subsquid-labs/portal-mcp-server) | Compare the reusable method with their offline controls on identical data |

## Three priority validation workflows

These are proposed experiments after the synthetic prototype. They require
review and authorization before running third-party code. Pin both revisions,
the fixture, tokenizer and result representation. Keep all data local. The
prototype's search assertions will need adapting to each result format.

1. **[Reference filesystem server](https://github.com/modelcontextprotocol/servers/tree/main/src/filesystem).**
   Call `list_directory` on temporary directories with 1, 10 and 100 generated
   entries. Require the exact multiset of names and file/directory tags.
   Compare tokens per entry between revisions. This tests a text response
   whose size depends on fixture contents instead of a limit argument.
2. **[GitHub MCP Server](https://github.com/github/github-mcp-server/blob/main/README.md#L1008-L1020).**
   Inject a local fake API serving synthetic issues with long bodies. Call
   `list_issues` at `perPage` 1, 10, 25, 50 and 100 with a fixed `fields`
   selection and sort order. Require the expected issue numbers and titles.
   Track tokens per issue to catch accidental inclusion of full bodies.
3. **[Chrome DevTools MCP](https://github.com/ChromeDevTools/chrome-devtools-mcp/blob/main/docs/tool-reference.md#list_console_messages).**
   In an isolated browser, load a local page emitting 100 numbered console
   messages. Invoke `list_console_messages` with `pageSize` 10, 25 and 50 and
   explicit `pageIdx` values. Verify each expected message appears exactly once
   across pages. Compare both per-page cost and total tokens to fetch all 100.

## Go/no-go criteria

Compare the effort of adding and maintaining each test against extending the
project's existing suite. Require the same checks to catch inflated, missing
and duplicated records on repeated local runs. If each integration requires
substantial custom logic, prefer a reusable assertion helper over a larger
benchmark framework. Keep dynamic permissions, tokenizer drift, unstable data
and client projections separate from server regressions.
