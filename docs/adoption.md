# Adoption through reproducible fixes

Planning notes from 14 December 2026. No outreach has been sent. The [candidate list](research.md#candidate-projects-and-falsifiable-experiments) describes possible experiments, not commitments.

## First contribution

1. Reproduce the [project item problem](https://github.com/github/github-mcp-server/issues/2383) in a local fake. Pin the server commit and dependencies, publish a synthetic fixture generator, and vary page length with the same records. Check item IDs and counts. Keep legacy closed reports as background.
2. Run repeated trials on the same host before and after a minimal projection change. Record versions, commands, seed, sample counts, median and percentile tokens and bytes, and any extra requests needed for equivalent results. Separate definition cost from measured tool content and observed provider usage. Include neutral or worse outcomes.
3. Confirm relevance on the current upstream branch. Read contribution guidelines and search for existing work. With permission, offer a minimal failing test and a backward-compatible fix. Explain what data is omitted and how to get it. A useful patch should work without requiring MCPBudget.
4. Only if maintainers want ongoing checks, prepare an optional local CI example after M2–M3 exist. Start with a reporting job. Agree on tolerances, ownership and when to refresh the baseline before gating merges.
5. Ask whether someone independently reproduced the result and which diagnostics changed their decision. Record consented feedback, false positives and actionable issues. Prioritize fixes over traffic, star counts or directory coverage.

## Where to listen

GitHub status checked via the public API on the review date. Recheck before engaging.

* [FastMCP integration tests](https://github.com/PrefectHQ/fastmcp/discussions/1184) was open and updated on November 28. [GitHub MCP release validation](https://github.com/github/github-mcp-server/discussions/2888) and [CSV output](https://github.com/github/github-mcp-server/discussions/2567) were open. Read for expected workflow and presentation trade-offs. An open thread alone is no invitation to promote a tool.
* Active protocol issues [2932](https://github.com/modelcontextprotocol/modelcontextprotocol/issues/2932) on incremental results and [3394](https://github.com/modelcontextprotocol/modelcontextprotocol/issues/3394) on retries were updated December 3 and 7 respectively. Track changes to semantics. Share evidence only if it answers an outstanding technical question.
* Follow the [MCP contributor community](https://blog.modelcontextprotocol.io/posts/2026-mcp-roadmap/) and [working-group calendar](https://meet.modelcontextprotocol.io/2026) for SDK and tool-discovery work. Check whether a conformance or testing project already wants the fixture.
* Read practitioner discussions on [r/mcp](https://www.reddit.com/r/mcp/comments/1w7x3q6/i_measured_what_106_mcp_servers_cost_in_context/), [r/modelcontextprotocol](https://www.reddit.com/r/modelcontextprotocol/comments/1veu6xi/clientside_notes_from_implementing_mcp_against_a/) and [r/ClaudeAI](https://www.reddit.com/r/ClaudeAI/comments/1yjo8hm/i_measured_15_active_mcp_servers_via_stdio/). Existing catalog studies make a stronger case for sharing response experiments. Treat anecdotes as leads.

## After independent reproduction and authorization

Choose a single audience for the first write-up. Include a runnable example, raw aggregate JSON, the failure it catches, comparison limitations, and a disclosure of authorship. Follow local self-promotion rules. No mass issues, unsolicited DMs, repetitive posts, fake users or requests for votes.

* Check [awesome-mcp-servers](https://github.com/punkpeye/awesome-mcp-servers) and [awesome-mcp-clients](https://github.com/punkpeye/awesome-mcp-clients) submission criteria. Skip listings without an appropriate testing or developer-tool category.
* Consider [Show HN](https://news.ycombinator.com/showhn.html) once there is a released, directly runnable project. Check [submission restrictions](https://news.ycombinator.com/showlim) first.
* Review [Glama's MCP Newsletter](https://glama.ai/newsletter) and [MCP Newsletter](https://www.mcpnewsletter.com/) for editorial fit. Offer one independently reproducible finding through an accepted submission route.
