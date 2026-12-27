"""Deterministic local JSON-RPC test peer; generates all data in memory.

The only persistent trace is one method name per request and a direct PID file
for ephemeral lifecycle tests. Never writes a catalog, cursor or marker to disk.
"""

from __future__ import annotations

import itertools
import json
import os
import random
import sys
import time
from pathlib import Path
from typing import Any

SYNTHETIC = "STABILITY_" + "CONTROL_MARKER_DO_NOT_DISCLOSE"


def claim(folder: Path) -> tuple[int, Any]:
    for i in range(1, 111):
        try:
            stream = (folder / f"process-{i:03}.txt").open("x", encoding="utf-8")
            (folder / f"pid-{i:03}.txt").write_text(str(os.getpid()), encoding="ascii")
            return i, stream
        except FileExistsError:
            continue
    raise RuntimeError("fresh trace directory required")


def catalog(mode: str, run: int, walk: int) -> list[dict[str, Any]]:
    names: str | list[str] = "abc"
    if mode.startswith("late-perm-"):
        names = list(itertools.permutations(("a", "abc", "acb")))[int(mode.rsplit("-", 1)[1])][
            run - 1
        ]
    elif mode == "late":
        names = ("a", "abc", "acb")[run - 1]
    elif mode == "late-schema":
        names = "ab" if run == 1 else "abx"
    elif mode == "inner-schema":
        names = "ab" if walk == 1 else "abx"
    elif mode == "insert":
        names = "ab" if run == 1 else "acb"
    elif mode == "membership-order":
        names = "ab" if run == 1 else "bca"
    elif mode in ("swap", "fresh", "partial", "dup-last", "late-timeout", "protocol-mix"):
        names = "bac" if run == 2 or mode == "protocol-mix" and run == 3 else "abc"
    elif mode == "inner":
        names = "bac" if walk > 1 else "abc"
    elif mode == "both":
        names = "bac" if (run + walk) % 2 else "abc"
    elif mode == "four":
        names = "cba" if run % 2 == 0 else "abc"
    elif mode == "singleton-common":
        names = ("ab", "ac", "bc")[run - 1]
    elif mode == "no-common":
        names = ("ab", "cd")[run - 1]
    elif mode == "late-compatible":
        names = ("ab", "cd", "ba")[run - 1]
    elif mode == "ascending":
        names = ("a", "ab", "abc")[run - 1]
    elif mode == "return-output":
        names = "ab" if run != 2 else "b"
    elif mode == "replace":
        names = "abc" if run == 1 else "abx"
    elif mode == "rare":
        names = "bac" if run in (3, 17, 28) else "abc"
    elif mode == "rare-last":
        names = "bac" if run == 30 else "abc"
    elif mode == "shuffle-start":
        names = list("abcdef")
        random.Random(run).shuffle(names)
    elif mode == "shuffle-walk":
        names = list("abcdef")
        random.Random(walk).shuffle(names)
    elif mode in ("hashseed-real", "hashseed-pinned"):
        names = list(set("abcdef"))
    elif mode == "drift-add":
        names = "abc" if walk == 1 else "abcx"
    elif mode == "empty":
        names = ""
    elif mode == "partition":
        names = "abcd"
    elif mode == "unsafe-name":
        names = [SYNTHETIC + "\n##[error]"]
    elif mode.startswith("many-"):
        names = [f"t{i:03}" for i in range(int(mode.split("-")[1]))]
        if run > 1:
            names.reverse()
    elif mode.startswith("scale-"):
        names = [f"t{i:04}" for i in range(int(mode.split("-")[1]))]
    elif mode.startswith("big-"):
        names = "a"
    tools: list[dict[str, Any]] = [
        {"name": name, "inputSchema": {"type": "object"}} for name in names
    ]
    if not tools:
        return tools
    t = tools[0]
    if mode in ("description", "secret-fields") and run > 1:
        t["description"] = SYNTHETIC
    if mode == "day-stable":
        t["description"] = "same-synthetic-day"
    if mode == "drift-description" and walk > 1:
        t["description"] = "warm"
    if mode == "schema" and run > 1:
        t["inputSchema"]["properties"] = {"x": {"type": "integer"}}
    if mode == "late-schema" and run == 3 or mode == "inner-schema" and walk == 3:
        tools[-1]["inputSchema"]["properties"] = {"x": {"type": "integer"}}
    if mode == "return-output" and run == 3:
        t["outputSchema"] = {"type": "object", "properties": {"x": {}}}
    if mode == "title" and run > 1:
        t["title"] = SYNTHETIC
    if mode == "annotation" and run > 1:
        t["annotations"] = {"readOnlyHint": True}
    if mode == "tool-meta" and run > 1:
        t["_meta"] = {"synthetic": run}
    if mode == "null" and run > 1:
        t["description"] = None
    if mode == "empty-description" and run > 1:
        t["description"] = ""
    if mode == "empty-output" and run > 1:
        t["outputSchema"] = {}
    if mode == "null-output" and run > 1:
        t["outputSchema"] = None
    if mode == "falsy":
        t["_meta"] = {"synthetic": False if run == 1 else 0}
    if mode == "true-one":
        t["inputSchema"]["enum"] = [True if run == 1 else 1]
    if mode == "typed-variants":
        t["inputSchema"]["enum"] = [(False, 0, True, 1, "1", None)[(run - 1) % 6]]
    if mode == "field-count":
        t["description"] = str(run)
        t["outputSchema"] = {
            "type": "object",
            "properties": {"x": {} if run < 3 else {"type": "integer"}},
        }
    if mode == "keys":
        t["inputSchema"]["properties"] = {"a": {}, "b": {}} if run == 1 else {"b": {}, "a": {}}
        if run > 1:
            tools[0] = dict(reversed(list(t.items())))
    if mode == "enum-order":
        t["inputSchema"]["enum"] = [1, 2] if run == 1 else [2, 1]
    if mode == "wire-only":
        t["unknownStamp"] = run
    if mode == "invalid-sdk":
        t["description"] = {"invalid": SYNTHETIC}
    if mode == "secret-fields":
        t["name"] = SYNTHETIC + '"[link](https://example.invalid)'
        t["title"] = SYNTHETIC
        t["inputSchema"]["properties"] = {SYNTHETIC: {"default": SYNTHETIC}}
        t["outputSchema"] = {"type": "object", "description": SYNTHETIC}
        t["_meta"] = {SYNTHETIC: SYNTHETIC}
    if mode.startswith("big-"):
        t["description"] = ""
        empty_size = len(
            json.dumps([t], sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
        )
        count = 4 * 1024 * 1024 - empty_size + int(mode == "big-plus")
        t["description"] = "x" * count
    return tools


def main() -> None:
    mode, folder_arg = sys.argv[1:3]
    if mode == "hashseed-pinned" and os.environ.get("PYTHONHASHSEED") != "17":
        os.execve(
            sys.executable, [sys.executable, *sys.argv], {**os.environ, "PYTHONHASHSEED": "17"}
        )
    folder = Path(folder_arg)
    run, trace = claim(folder)
    walk = 0
    page = 0
    legacy = mode == "legacy" or mode == "legacy-swap" or mode == "protocol-mix" and run == 2
    for line in sys.stdin:
        msg = json.loads(line)
        method = msg["method"]
        print(method, file=trace, flush=True)
        if "id" not in msg:
            continue
        out = {"jsonrpc": "2.0", "id": msg["id"]}
        res: dict[str, Any] = {"resultType": "complete", "ttlMs": 60000, "cacheScope": "private"}
        if method == "server/discover":
            if (
                mode == "timeout-handshake"
                or mode == "late-timeout"
                and run == 3
                or mode == "legacy-timeout"
                and run == 2
            ):
                time.sleep(20)
                continue
            if legacy:
                out["error"] = {"code": -32601, "message": "Method not found"}
            else:
                res.update(
                    supportedVersions=["2026-07-28"],
                    capabilities={} if mode == "no-tools" else {"tools": {}},
                    _meta={
                        "io.modelcontextprotocol/serverInfo": {
                            "name": "synthetic",
                            "version": str(run) if mode == "version" else "1",
                        }
                    },
                )
                if mode in ("instructions", "secret-fields"):
                    res["instructions"] = SYNTHETIC + str(run)
        elif method == "initialize" and legacy:
            res = {
                "protocolVersion": "2025-11-25",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "synthetic", "version": "1"},
            }
        elif method == "tools/list":
            cur = msg.get("params", {}).get("cursor")
            if cur is None:
                walk += 1
                page = 0
            else:
                page += 1
            if mode == "timeout-page" and page == 1 or mode == "timeout-walk" and walk == 2:
                time.sleep(20)
                continue
            if mode == "legacy-swap":
                tools = catalog("swap", run, walk)
            else:
                tools = catalog(mode, run, walk)
            if mode == "ttl":
                res["ttlMs"] = 60000 + run
            if mode == "scope" and run > 1:
                res["cacheScope"] = "public"
            if mode == "result-meta":
                res["_meta"] = {"synthetic": run}
            if mode == "secret-fields":
                print(SYNTHETIC, file=sys.stderr, flush=True)
                res["_meta"] = {SYNTHETIC: SYNTHETIC}
                if run == 3:
                    out["error"] = {"code": -32603, "message": SYNTHETIC}
            if mode in ("input-required", "unknown-result"):
                res["resultType"] = (
                    "input_required" if mode == "input-required" else "unknown_" + SYNTHETIC
                )
            if mode in (
                "pages",
                "empty-cursor",
                "repeat-cursor",
                "cursor-only",
                "timeout-page",
                "dup-last",
                "partial-error",
                "crash",
                "endless-duplicate",
            ):
                if page == 0:
                    tools = tools[:1]
                    res["nextCursor"] = (
                        ""
                        if mode == "empty-cursor"
                        else SYNTHETIC + str(run)
                        if mode == "cursor-only"
                        else "opaque"
                    )
                else:
                    tools = tools[1:]
                    if mode == "repeat-cursor" and page == 1:
                        tools = tools[:1]
                        res["nextCursor"] = "opaque"
                    if mode == "repeat-cursor" and page == 2:
                        tools = tools[1:]
                    if mode == "dup-last" and run == 3 and walk == 2:
                        tools[-1] = dict(name="a", inputSchema={"type": "object"})
                    if mode == "partial-error" and run == 2:
                        out["error"] = {"code": -32603, "message": SYNTHETIC}
                    if mode == "crash" and run == 2:
                        sys.exit(1)
                    if mode == "endless-duplicate" and run == 2:
                        tools = [dict(name="a", inputSchema={"type": "object"})]
                        res["nextCursor"] = "opaque"
            if mode == "unique-pages":
                tools = [dict(name=f"t{page}", inputSchema={"type": "object"})]
                res["nextCursor"] = "opaque"
            if mode == "partition" and run == 1:
                tools = tools[:2] if page == 0 else [] if page == 1 else tools[2:]
                if page < 2:
                    res["nextCursor"] = "opaque"
            if mode == "page-boundaries":
                k = 1 if run == 1 else 2
                total = len(tools)
                tools = tools[page * k : (page + 1) * k]
                if (page + 1) * k < total:
                    res["nextCursor"] = "opaque"
            if mode.startswith("scale-"):
                n, k = map(int, mode.split("-")[1:3])
                del n
                total = len(tools)
                low = page * total // k
                high = (page + 1) * total // k
                tools = tools[low:high]
                if page + 1 < k:
                    res["nextCursor"] = "opaque"
            if mode == "partial" and run == 3 and walk == 2:
                tools = [tools[0], tools[0]]
            res["tools"] = tools
            if legacy:
                res.pop("ttlMs", None)
                res.pop("cacheScope", None)
                res.pop("resultType", None)
        else:
            out["error"] = {"code": -32601, "message": "Unexpected method"}
        if "error" not in out:
            out["result"] = res
        print(json.dumps(out, ensure_ascii=False, separators=(",", ":")), flush=True)
        # Only numeric peak RSS, not payloads. Linux KiB; document other platforms separately.
        try:
            import resource

            (folder / f"rss-{run:03}.txt").write_text(
                str(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss), encoding="ascii"
            )
        except (OSError, ImportError):
            pass


if __name__ == "__main__":
    main()
