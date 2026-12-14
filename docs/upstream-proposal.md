# Upstream Contribution Feasibility & Proposal: `@modelcontextprotocol/server-filesystem`

Status: **Prepared locally only. Not submitted to `modelcontextprotocol/servers`. Do not open an issue or PR without explicit owner approval.**

---

## 1. Upstream feasibility audit (verified 2026-12-15)

Target repository: `https://github.com/modelcontextprotocol/servers` (`src/filesystem`, development branch `v2/main`, `@modelcontextprotocol/server-filesystem@2.4.3`).

### Verified upstream findings

1. **Current implementation (`v2/main`, `src/filesystem/server.ts`):**
   * Line `975`: Tool description explicitly states `"The output is formatted with 2-space indentation for readability. Only works within allowed directories."`
   * Line `1048`: `const text = JSON.stringify(treeData, null, 2);`
   * Lines `1050–1053`: Returns both `content: [{ type: "text", text }]` and `structuredContent: { content: text }`.
2. **Existing upstream characterization test (`v2/main`, `src/filesystem/__tests__/server-tools.test.ts:1458–1464`):**
   ```ts
   it("returns the whole tree as 2-space-indented JSON; directories always carry children", async () => {
     const result = await call(client, "directory_tree", {
       path: path.join(dir, "src"),
     });
     expect(textOf(result)).toBe(
       '[\n  {\n    "name": "index.js",\n    "type": "file"\n  }\n]',
     );
   ```
   All other `directory_tree` tests (`directory-tree-depth.test.ts`, `server-tools.test.ts` helper `tree()`) parse responses via `JSON.parse(textOf(result))`, **except** this characterization test which explicitly locks in 2-space indentation as the current v2.x contract.
3. **Existing issues/PRs checked:**
   * Searched `modelcontextprotocol/servers` for `"directory_tree"` combined with `compact`, `indent`, `pretty`, `whitespace`, and `token`: **0 existing open or closed issues/PRs** propose compact JSON formatting for `directory_tree`. (Related prior token-efficiency work: `#1077`/`#5388` added optional `depth` to `directory_tree`, and `#5968` tracks unbounded `read_text_file` response size—confirming maintainers care actively about response size.)
4. **Upstream contribution policy (`modelcontextprotocol/servers/CONTRIBUTING.md` — CRITICAL):**
   * **Upstream accepts issues, NOT external pull requests.** `CONTRIBUTING.md` explicitly states: *"We accept issues, not pull requests. Design and implementation are done by the repository maintainers. If you've already built a fix or feature locally, share the prompt you used to produce it, not the source code."*
   * Unsolicited PRs from non-maintainers are automatically closed. Therefore, the right upstream contribution is a **well-formed GitHub Feature Request Issue** (optionally accompanied by a clear implementation prompt/spec), **not** an unsolicited PR.

---

## 2. Design & compatibility evaluation

| Option | Token savings on `directory_tree` | Catalog (`tools/list`) impact | Backward compatibility | Human readability | Assessment |
| --- | --- | --- | --- | --- | --- |
| **A. Opt-in server CLI flag** (e.g. `--compact-tree` or `--compact-json`, default off) | **-45.4% to -49.3%** across all views when enabled | **0 tokens** added to `tools/list` | **100% backward compatible** (existing 2-space default & characterization test intact) | Preserved by default; operators opt in for LLM agents | **Recommended for v2.x** — mirrors `--read-only`, zero schema bloat, zero breaking change. |
| **B. Optional tool argument** (`compact?: boolean`, default `false`) | **-45.4% to -49.3%** when caller passes `compact: true` | **~20 tokens** added once to `directory_tree.inputSchema` | **100% backward compatible** | Preserved by default; per-call client control | **Viable v2.x alternative** — mirrors `depth?: number` (`#1077`/`#5388`); 20-token schema cost is repaid by a single tree call of >=3 entries. |
| **C. Compact by default** (`JSON.stringify(treeData)`) | **-45.4% to -49.3%** automatically for every user | Slight reduction (-8 tokens removing `"2-space indentation"` text) | **Breaking** against current tool description and `server-tools.test.ts:1458` | Less readable in raw logs, identical after `JSON.parse` | Best reserved for a major release (`v3.0`) unless maintainers explicitly consider formatting non-contractual. |

---

## 3. Ready-to-file GitHub Feature Request Issue (independent of MCPBudget)

*Use the `Feature request` form at `https://github.com/modelcontextprotocol/servers/issues/new/choose` (selecting `filesystem`). This issue stands entirely on its own with plain Node.js reproduction and zero promotion of external tools.*

**Title:**
`filesystem: optional compact JSON output for directory_tree reduces response tokens ~45–49%`

**Body:**
> ### Server
> `@modelcontextprotocol/server-filesystem` (`2.4.3`, `src/filesystem/server.ts`)
>
> ### Summary
> `directory_tree` currently serializes its tree output with 2-space pretty-printing (`JSON.stringify(treeData, null, 2)` at `src/filesystem/server.ts:1048`) and returns the resulting string in both `content[0].text` and `structuredContent.content`.
>
> On medium-to-large directory trees, nearly half of the tokens in `directory_tree` responses are indentation whitespace and newlines—and when serialized inside `structuredContent`, every `\n` is also escaped as `\\n`.
>
> ### Reproducible measurement (`@modelcontextprotocol/server-filesystem@2.4.3`, `o200k_base`)
> Measuring deterministic synthetic fixtures (`flat-500`: 500 files; `nested-100`: 15 directories + 100 files across 3 nesting levels) with `tiktoken` (`o200k_base`, ordinary encoding):
>
> | Fixture | View | Current (`JSON.stringify(treeData, null, 2)`) | Compact (`JSON.stringify(treeData)`) | Delta |
> | --- | --- | ---: | ---: | ---: |
> | Flat 500 files | Raw `content[0].text` | 11,002 tokens | 6,003 tokens | **-45.44%** |
> | Flat 500 files | `structuredContent` | 13,506 tokens | 7,005 tokens | **-48.13%** |
> | Flat 500 files | Full serialized `CallToolResult` | 27,027 tokens | 14,026 tokens | **-48.10%** |
> | Nested 100 files (115 nodes) | Raw `content[0].text` | 2,607 tokens | 1,422 tokens | **-45.45%** |
> | Nested 100 files (115 nodes) | Full serialized `CallToolResult` | 6,477 tokens | 3,285 tokens | **-49.28%** |
>
> Every entry's `name`, `type`, `children`, nesting depth, and `JSON.parse(...)` output are identical.
>
> *(Note: these are local `o200k_base` estimates; actual token counts depend on which content view a given MCP host forwards to an LLM.)*
>
> ### Backward compatibility & proposed design
> Because `directory_tree`'s tool description and characterization test (`src/filesystem/__tests__/server-tools.test.ts:1458`) explicitly specify 2-space indentation, changing the default in `v2.x` could break consumers expecting pretty-printed text.
>
> Two backward-compatible options for `v2.x`:
> 1. **Server CLI flag (e.g. `--compact-tree` or `--compact-json`, default off):** Zero `tools/list` schema overhead, matches the server-level `--read-only` pattern, preserves default 2-space output for existing callers.
> 2. **Optional `directory_tree` parameter (`compact?: boolean`, default `false`):** Mirrors the optional `depth` parameter (`#1077`), allows per-call opt-in by clients, adds ~20 tokens once to `directory_tree`'s input schema.
>
> ### Maintainer workflow prompt (per `CONTRIBUTING.md`)
> > In `src/filesystem`, add an opt-in compact JSON formatting option for `directory_tree` (defaulting to the existing 2-space pretty-printed output for backward compatibility). When enabled, serialize `treeData` with `JSON.stringify(treeData)` instead of `JSON.stringify(treeData, null, 2)` for both `content[0].text` and `structuredContent.content`. Keep the existing `server-tools.test.ts` characterization test passing for the default mode, and add a focused Vitest test verifying that compact mode returns single-line JSON with identical `JSON.parse` tree structure and no newline/indentation whitespace.

---

## 4. Illustrative minimal diff & test (local reference only — do not open an unsolicited PR)

If implemented as an optional `compact?: boolean` parameter on `DirectoryTreeArgsSchema` (Option B), the change in `src/filesystem/server.ts` is ~10 lines:

```diff
--- a/src/filesystem/server.ts
+++ b/src/filesystem/server.ts
@@ -180,6 +180,12 @@ const DirectoryTreeArgsSchema = z.object({
     .describe(
       "Maximum recursion depth (1 lists only immediate children; omitted means unlimited).",
     ),
+  compact: z
+    .boolean()
+    .optional()
+    .default(false)
+    .describe(
+      "When true, emit compact single-line JSON instead of 2-space indented JSON.",
+    ),
 });
@@ -1045,7 +1051,9 @@
       const treeData = await buildTree(rootPath, args.excludePatterns);
-      const text = JSON.stringify(treeData, null, 2);
+      const text = args.compact
+        ? JSON.stringify(treeData)
+        : JSON.stringify(treeData, null, 2);
       const contentBlock = { type: "text" as const, text };
```

Illustrative Vitest test case in `src/filesystem/__tests__/server-tools.test.ts`:

```ts
it("emits compact single-line JSON when compact is true", async () => {
  const result = await call(client, "directory_tree", {
    path: path.join(dir, "src"),
    compact: true,
  });
  const raw = textOf(result);
  expect(raw).toBe('[{"name":"index.js","type":"file"}]');
  expect(raw).not.toContain("\n");
  expect(JSON.parse(raw)).toEqual([{ name: "index.js", type: "file" }]);
});
```
