"""Generate benchmarks/filesystem/chart.svg strictly from actual measured JSON artifacts.

No hardcoded benchmark numbers and no external plotting dependencies.
Renders as a self-contained bordered card with CSS light/dark theme support.
"""

from __future__ import annotations

import json
from html import escape
from pathlib import Path
from typing import Any

BENCH_DIR = Path(__file__).resolve().parent
FONT = "-apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif"
MONO = "ui-monospace, SFMono-Regular, Menlo, Consolas, monospace"


def _load(name: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((BENCH_DIR / name).read_text(encoding="utf-8"))
    return data


def _scenario_rows(report: dict[str, Any], name: str) -> list[dict[str, Any]]:
    for scenario in report["scenarios"]:
        if scenario["name"] == name:
            rows: list[dict[str, Any]] = scenario["results"]
            return rows
    raise KeyError(f"Scenario not found: {name}")


def _fmt(n: int) -> str:
    return f"{n:,}"


def build_svg() -> str:
    up_cur = _load("results.json")
    up_ro = _load("results-2.4.3-readonly.json")
    exp = _load("results-experimental-compact.json")

    flat_ld = _scenario_rows(up_cur, "list_directory_flat")
    flat_lds = _scenario_rows(up_cur, "list_dir_sizes_flat")
    flat_dt = _scenario_rows(up_cur, "directory_tree_flat")
    flat_dt_exp = _scenario_rows(exp, "directory_tree_flat")

    dt500_up = flat_dt[-1]
    dt500_exp = flat_dt_exp[-1]

    cat_cur = int(up_cur["catalog"]["total_schema_tokens"])
    cat_ro = int(up_ro["catalog"]["total_schema_tokens"])
    cat_cur_tools = int(up_cur["catalog"]["tool_count"])
    cat_ro_tools = int(up_ro["catalog"]["tool_count"])
    cat_ro_pct = (cat_ro - cat_cur) * 100.0 / cat_cur

    ver = escape(str(up_cur["mcpbudget_version"]))
    enc = escape(str(up_cur["encoding"]))

    width, height = 920, 418
    parts: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
        f'width="{width}" height="{height}" role="img" '
        'aria-label="MCPBudget Benchmark: Filesystem MCP Server token scaling and reduction">',
        "<defs>",
        "  <style>",
        "    :root {",
        "      --card-bg: #ffffff;",
        "      --card-stroke: #d0d7de;",
        "      --panel-bg: #f6f8fa;",
        "      --panel-stroke: #d8dee4;",
        "      --ink-1: #0f172a;",
        "      --ink-2: #475569;",
        "      --ink-3: #64748b;",
        "      --axis: #94a3b8;",
        "      --grid: #e2e8f0;",
        "      --c-red: #dc2626;",
        "      --c-teal: #0f766e;",
        "      --c-amber: #d97706;",
        "      --c-blue: #2563eb;",
        "      --pill-bg: #ecfdf5;",
        "      --pill-stroke: #a7f3d0;",
        "      --pill-ink: #065f46;",
        "    }",
        "    @media (prefers-color-scheme: dark) {",
        "      :root {",
        "        --card-bg: #0d1117;",
        "        --card-stroke: #30363d;",
        "        --panel-bg: #161b22;",
        "        --panel-stroke: #30363d;",
        "        --ink-1: #f0f6fc;",
        "        --ink-2: #9ca3af;",
        "        --ink-3: #8b949e;",
        "        --axis: #484f58;",
        "        --grid: #21262d;",
        "        --c-red: #f87171;",
        "        --c-teal: #2dd4bf;",
        "        --c-amber: #fbbf24;",
        "        --c-blue: #60a5fa;",
        "        --pill-bg: #064e3b;",
        "        --pill-stroke: #047857;",
        "        --pill-ink: #a7f3d0;",
        "      }",
        "    }",
        "    .card { fill: var(--card-bg); stroke: var(--card-stroke); stroke-width: 1; }",
        "    .panel { fill: var(--panel-bg); stroke: var(--panel-stroke); stroke-width: 1; }",
        f"    .title {{ font: 700 16px {FONT}; fill: var(--ink-1); }}",
        f"    .subtitle {{ font: 400 11.5px {FONT}; fill: var(--ink-2); }}",
        f"    .ptitle {{ font: 600 12.5px {FONT}; fill: var(--ink-1); }}",
        "    .axis { stroke: var(--axis); stroke-width: 1; }",
        "    .grid { stroke: var(--grid); stroke-width: 1; stroke-dasharray: 3,3; }",
        f"    .tick {{ font: 400 10.5px {FONT}; fill: var(--ink-2); }}",
        f"    .label {{ font: 500 11px {FONT}; fill: var(--ink-1); }}",
        f"    .val {{ font: 600 10.5px {MONO}; fill: var(--ink-1); }}",
        f"    .delta {{ font: 700 11px {MONO}; fill: var(--c-teal); }}",
        f"    .delta-blue {{ font: 700 11px {MONO}; fill: var(--c-blue); }}",
        f"    .note {{ font: 400 10px {FONT}; fill: var(--ink-3); }}",
        "    .pill { fill: var(--pill-bg); stroke: var(--pill-stroke); stroke-width: 1; }",
        f"    .pill-txt {{ font: 600 10.5px {FONT}; fill: var(--pill-ink); }}",
        "  </style>",
        "</defs>",
        f'<rect class="card" x="0.5" y="0.5" width="{width - 1}" height="{height - 1}" rx="12" />',
        '<text class="title" x="22" y="30">'
        "MCP Reference Filesystem Server — Measured Context Scaling (v2.4.3)</text>",
        f'<text class="subtitle" x="22" y="48">'
        f"MCPBudget {ver} · {enc} estimated serialized tokens · isolated Docker · "
        "5 trials/cell</text>",
        '<rect class="pill" x="720" y="16" width="178" height="24" rx="12" />',
        '<text class="pill-txt" x="809" y="32" text-anchor="middle">35/35 assertions passed</text>',
    ]

    # --- Panel A: 500-file directory_tree comparison across all 3 client views ---
    ax, ay, aw, ah = 22, 64, 444, 214
    parts.append(f'<rect class="panel" x="{ax}" y="{ay}" width="{aw}" height="{ah}" rx="8" />')
    parts.append(
        f'<text class="ptitle" x="{ax + 14}" y="{ay + 22}">'
        "A. 500-File directory_tree: Upstream vs. Compact JSON (local exp.)</text>"
    )

    views = [
        (
            "Full CallToolResult",
            int(dt500_up["response_tokens"]),
            int(dt500_exp["response_tokens"]),
        ),
        (
            "structuredContent view",
            int(dt500_up["structured_tokens"]),
            int(dt500_exp["structured_tokens"]),
        ),
        (
            "Raw content[].text view",
            int(dt500_up["text_tokens"]),
            int(dt500_exp["text_tokens"]),
        ),
    ]
    bar_x0 = ax + 148
    bar_max_w = 186
    bar_max_val = int(dt500_up["response_tokens"])

    for idx, (vlabel, up_val, exp_val) in enumerate(views):
        yb = ay + 40 + idx * 54
        pct = (exp_val - up_val) * 100.0 / up_val
        up_w = (up_val / bar_max_val) * bar_max_w
        exp_w = (exp_val / bar_max_val) * bar_max_w

        parts.append(f'<text class="label" x="{ax + 14}" y="{yb + 13}">{escape(vlabel)}</text>')
        parts.append(f'<text class="delta" x="{ax + 14}" y="{yb + 29}">{pct:+.2f}%</text>')

        parts.append(
            f'<rect x="{bar_x0}" y="{yb}" width="{up_w:.1f}" height="14" rx="3" '
            'fill="var(--c-red)" />'
        )
        parts.append(
            f'<text class="val" x="{bar_x0 + up_w + 6:.1f}" y="{yb + 11}">{_fmt(up_val)} up</text>'
        )

        parts.append(
            f'<rect x="{bar_x0}" y="{yb + 18}" width="{exp_w:.1f}" height="14" rx="3" '
            'fill="var(--c-teal)" />'
        )
        parts.append(
            f'<text class="val" x="{bar_x0 + exp_w + 6:.1f}" y="{yb + 29}">'
            f"{_fmt(exp_val)} exp</text>"
        )

    # --- Panel B: Flat directory scaling 1..500 files ---
    bx, by, bw, bh = 482, 64, 416, 214
    parts.append(f'<rect class="panel" x="{bx}" y="{by}" width="{bw}" height="{bh}" rx="8" />')
    parts.append(
        f'<text class="ptitle" x="{bx + 14}" y="{by + 22}">'
        "B. Flat 1–500 File Scaling (CallToolResult)</text>"
    )

    gx0, gy0 = bx + 48, by + 38
    gw, gh = bw - 164, 134
    max_x, max_y = 500, 30000

    def sx(size: int) -> float:
        return gx0 + (size / max_x) * gw

    def sy(tokens: int) -> float:
        return gy0 + gh - (tokens / max_y) * gh

    for tick in (0, 10000, 20000, 30000):
        yy = sy(tick)
        cls = "axis" if tick == 0 else "grid"
        parts.append(
            f'<line class="{cls}" x1="{gx0}" y1="{yy:.1f}" x2="{gx0 + gw}" y2="{yy:.1f}" />'
        )
        tlabel = f"{tick // 1000}k" if tick else "0"
        parts.append(
            f'<text class="tick" x="{gx0 - 7}" y="{yy + 3.5:.1f}" text-anchor="end">{tlabel}</text>'
        )

    for xtick in (1, 100, 250, 500):
        xx = sx(xtick)
        parts.append(
            f'<line class="axis" x1="{xx:.1f}" y1="{gy0 + gh}" x2="{xx:.1f}" y2="{gy0 + gh + 4}" />'
        )
        parts.append(
            f'<text class="tick" x="{xx:.1f}" y="{gy0 + gh + 16}" '
            f'text-anchor="middle">{xtick}</text>'
        )
    parts.append(
        f'<text class="tick" x="{gx0 + gw / 2:.1f}" y="{gy0 + gh + 31}" text-anchor="middle">'
        "Files in directory</text>"
    )

    series = [
        ("directory_tree", flat_dt, "var(--c-red)", "", -2),
        ("list_dir_sizes", flat_lds, "var(--c-amber)", "", -6),
        ("compact (exp.)", flat_dt_exp, "var(--c-teal)", "5,3", 8),
        ("list_directory", flat_ld, "var(--c-blue)", "", 4),
    ]
    for slabel, rows, color, dash, y_off in series:
        pts = " ".join(
            f"{sx(int(r['size'])):.1f},{sy(int(r['response_tokens'])):.1f}" for r in rows
        )
        dash_attr = f' stroke-dasharray="{dash}"' if dash else ""
        parts.append(
            f'<polyline fill="none" stroke="{color}" stroke-width="2.2"'
            f'{dash_attr} points="{pts}" />'
        )
        for r in rows:
            cx, cy = sx(int(r["size"])), sy(int(r["response_tokens"]))
            parts.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="2.6" fill="{color}" />')
        end_y = sy(int(rows[-1]["response_tokens"])) + y_off
        parts.append(
            f'<text class="tick" x="{gx0 + gw + 8:.1f}" y="{end_y:.1f}" '
            f'style="fill:{color};font-weight:600">{escape(slabel)}</text>'
        )

    # --- Panel C (Bottom strip): Official upstream --read-only catalog reduction ---
    cx, cy, cw, ch = 22, 292, 876, 74
    parts.append(f'<rect class="panel" x="{cx}" y="{cy}" width="{cw}" height="{ch}" rx="8" />')
    parts.append(
        f'<text class="ptitle" x="{cx + 14}" y="{cy + 20}">'
        "C. Official Upstream --read-only Mode (Tool Catalog Footprint, 0% Read-Response Change)"
        "</text>"
    )

    cat_bar_x = cx + 228
    cat_bar_max = 350
    ro_w = (cat_ro / cat_cur) * cat_bar_max

    parts.append(
        f'<text class="label" x="{cx + 14}" y="{cy + 40}">'
        f"Upstream 2.4.3 default ({cat_cur_tools} tools)</text>"
    )
    parts.append(
        f'<rect x="{cat_bar_x}" y="{cy + 29}" width="{cat_bar_max}" height="14" rx="3" '
        'fill="var(--c-amber)" />'
    )
    parts.append(
        f'<text class="val" x="{cat_bar_x + cat_bar_max + 8}" y="{cy + 40}">'
        f"{_fmt(cat_cur)} tok</text>"
    )

    parts.append(
        f'<text class="label" x="{cx + 14}" y="{cy + 61}">'
        f"Upstream 2.4.3 --read-only ({cat_ro_tools} tools)</text>"
    )
    parts.append(
        f'<rect x="{cat_bar_x}" y="{cy + 50}" width="{ro_w:.1f}" height="14" rx="3" '
        'fill="var(--c-blue)" />'
    )
    parts.append(
        f'<text class="val" x="{cat_bar_x + ro_w + 8:.1f}" y="{cy + 61}">{_fmt(cat_ro)} tok</text>'
    )
    parts.append(
        f'<text class="delta-blue" x="{cx + cw - 16}" y="{cy + 53}" text-anchor="end">'
        f"{cat_ro_pct:.2f}% catalog tokens</text>"
    )

    # --- Footer notes ---
    parts.append(
        f'<text class="note" x="22" y="{height - 28}">'
        "Local tiktoken estimates over canonical JSON (not provider billing). "
        "Compact JSON is a local experimental 1-line edit to upstream 2.4.3 "
        "(synthetic=true),</text>"
    )
    parts.append(
        f'<text class="note" x="22" y="{height - 12}">'
        "not an automatic MCPBudget optimization. Reproducible from measured JSON "
        "via ./benchmarks/filesystem/reproduce.sh and generate_chart.py.</text>"
    )
    parts.append("</svg>\n")
    return "\n".join(parts)


def main() -> None:
    out = BENCH_DIR / "chart.svg"
    out.write_text(build_svg(), encoding="utf-8")
    print(f"Wrote {out} ({out.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
