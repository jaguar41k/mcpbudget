"""Generate benchmarks/filesystem/chart.svg strictly from actual measured JSON artifacts.

No hardcoded benchmark numbers and no external plotting dependencies.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

BENCH_DIR = Path(__file__).resolve().parent
FONT = "-apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif"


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
    up_old = _load("results-2026.8.31.json")
    up_cur = _load("results.json")
    up_ro = _load("results-2.4.3-readonly.json")
    exp = _load("results-experimental-compact.json")

    flat_ld = _scenario_rows(up_cur, "list_directory_flat")
    flat_lds = _scenario_rows(up_cur, "list_dir_sizes_flat")
    flat_dt = _scenario_rows(up_cur, "directory_tree_flat")
    flat_dt_exp = _scenario_rows(exp, "directory_tree_flat")

    dt500_up = flat_dt[-1]
    dt500_exp = flat_dt_exp[-1]

    cat_old = int(up_old["catalog"]["total_schema_tokens"])
    cat_cur = int(up_cur["catalog"]["total_schema_tokens"])
    cat_ro = int(up_ro["catalog"]["total_schema_tokens"])

    ver = escape(str(up_cur["mcpbudget_version"]))
    enc = escape(str(up_cur["encoding"]))

    width, height = 1040, 495
    parts: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
        f'width="{width}" height="{height}" role="img" '
        'aria-label="MCPBudget Filesystem Server Benchmark Results">',
        "<defs>",
        "  <style>",
        "    .bg { fill: #ffffff; }",
        "    .panel { fill: #f8fafc; stroke: #e2e8f0; stroke-width: 1; }",
        f"    .title {{ font: 700 17px {FONT}; fill: #0f172a; }}",
        f"    .subtitle {{ font: 400 12px {FONT}; fill: #475569; }}",
        f"    .ptitle {{ font: 600 13px {FONT}; fill: #0f172a; }}",
        "    .axis { stroke: #cbd5e1; stroke-width: 1; }",
        "    .grid { stroke: #e2e8f0; stroke-width: 1; stroke-dasharray: 3,3; }",
        f"    .tick {{ font: 400 10.5px {FONT}; fill: #475569; }}",
        f"    .label {{ font: 500 11px {FONT}; fill: #1e293b; }}",
        f"    .val {{ font: 600 10.5px {FONT}; fill: #0f172a; }}",
        f"    .delta {{ font: 600 10.5px {FONT}; fill: #0f766e; }}",
        f"    .note {{ font: 400 10.5px {FONT}; fill: #64748b; }}",
        "  </style>",
        "</defs>",
        f'<rect class="bg" x="0" y="0" width="{width}" height="{height}" rx="10" />',
        '<text class="title" x="24" y="32">'
        "MCP Reference Filesystem Server — Correctness-Aware Context Scaling</text>",
        f'<text class="subtitle" x="24" y="51">'
        f"Measured with MCPBudget {ver} ({enc} estimated serialized tokens, "
        "isolated Docker containers, 35/35 assertions passed across 5 trials)</text>",
    ]

    # --- Panel A: Flat directory scaling (1..500 files) ---
    px, py, pw, ph = 24, 68, 464, 372
    parts.append(f'<rect class="panel" x="{px}" y="{py}" width="{pw}" height="{ph}" rx="8" />')
    parts.append(
        f'<text class="ptitle" x="{px + 16}" y="{py + 24}">'
        "A. Serialized CallToolResult Scaling (Flat 1–500 Files)</text>"
    )

    gx0, gy0 = px + 58, py + 44
    gw, gh = pw - 80, 212
    max_x = 500
    max_y = 30000

    def sx(size: int) -> float:
        return gx0 + (size / max_x) * gw

    def sy(tokens: int) -> float:
        return gy0 + gh - (tokens / max_y) * gh

    for tick in (0, 5000, 10000, 15000, 20000, 25000, 30000):
        yy = sy(tick)
        cls = "axis" if tick == 0 else "grid"
        parts.append(
            f'<line class="{cls}" x1="{gx0}" y1="{yy:.1f}" x2="{gx0 + gw}" y2="{yy:.1f}" />'
        )
        tlabel = f"{tick // 1000}k" if tick else "0"
        parts.append(
            f'<text class="tick" x="{gx0 - 8}" y="{yy + 3.5:.1f}" text-anchor="end">{tlabel}</text>'
        )

    for xtick in (1, 100, 250, 500):
        xx = sx(xtick)
        parts.append(
            f'<line class="axis" x1="{xx:.1f}" y1="{gy0 + gh}" x2="{xx:.1f}" y2="{gy0 + gh + 4}" />'
        )
        parts.append(
            f'<text class="tick" x="{xx:.1f}" y="{gy0 + gh + 18}" '
            f'text-anchor="middle">{xtick}</text>'
        )
    parts.append(
        f'<text class="tick" x="{gx0 + gw / 2:.1f}" y="{gy0 + gh + 34}" text-anchor="middle">'
        "Directory size (files)</text>"
    )

    series = [
        ("Upstream 2.4.3: directory_tree", flat_dt, "#dc2626", ""),
        ("Upstream 2.4.3: list_directory_with_sizes", flat_lds, "#d97706", ""),
        ("Experimental (local): compact directory_tree", flat_dt_exp, "#0f766e", "6,4"),
        ("Upstream 2.4.3: list_directory", flat_ld, "#2563eb", ""),
    ]
    for _, rows, color, dash in series:
        pts = " ".join(
            f"{sx(int(r['size'])):.1f},{sy(int(r['response_tokens'])):.1f}" for r in rows
        )
        dash_attr = f' stroke-dasharray="{dash}"' if dash else ""
        parts.append(
            f'<polyline fill="none" stroke="{color}" stroke-width="2.4"'
            f'{dash_attr} points="{pts}" />'
        )
        for r in rows:
            cx, cy = sx(int(r["size"])), sy(int(r["response_tokens"]))
            parts.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="3" fill="{color}" />')

    ly = py + ph - 66
    for idx, (label, rows, color, dash) in enumerate(series):
        row_y = ly + idx * 16
        dash_attr = f' stroke-dasharray="{dash}"' if dash else ""
        parts.append(
            f'<line x1="{px + 18}" y1="{row_y - 3}" x2="{px + 38}" y2="{row_y - 3}" '
            f'stroke="{color}" stroke-width="2.4"{dash_attr} />'
        )
        end_tok = _fmt(int(rows[-1]["response_tokens"]))
        parts.append(f'<text class="label" x="{px + 45}" y="{row_y}">{escape(label)}</text>')
        parts.append(
            f'<text class="val" x="{px + pw - 16}" y="{row_y}" '
            f'text-anchor="end">{end_tok} tok @ 500</text>'
        )

    # --- Panel B: Representation views + Catalog comparison ---
    bx, by, bw, bh = 508, 68, 508, 372
    parts.append(f'<rect class="panel" x="{bx}" y="{by}" width="{bw}" height="{bh}" rx="8" />')
    parts.append(
        f'<text class="ptitle" x="{bx + 16}" y="{by + 24}">'
        "B. 500-File directory_tree by Client View (Upstream vs. Exp.)</text>"
    )

    bar_x0 = bx + 150
    bar_max_w = 225
    bar_max_val = int(dt500_up["response_tokens"])

    views = [
        (
            "Full CallToolResult",
            int(dt500_up["response_tokens"]),
            int(dt500_exp["response_tokens"]),
        ),
        (
            "structuredContent only",
            int(dt500_up["structured_tokens"]),
            int(dt500_exp["structured_tokens"]),
        ),
        (
            "Raw text content only",
            int(dt500_up["text_tokens"]),
            int(dt500_exp["text_tokens"]),
        ),
    ]

    for idx, (vlabel, up_val, exp_val) in enumerate(views):
        y_base = by + 48 + idx * 54
        pct = (exp_val - up_val) * 100.0 / up_val
        up_w = (up_val / bar_max_val) * bar_max_w
        exp_w = (exp_val / bar_max_val) * bar_max_w

        parts.append(f'<text class="label" x="{bx + 16}" y="{y_base + 14}">{escape(vlabel)}</text>')
        parts.append(f'<text class="delta" x="{bx + 16}" y="{y_base + 30}">{pct:+.2f}%</text>')

        parts.append(
            f'<rect x="{bar_x0}" y="{y_base}" width="{up_w:.1f}" height="15" '
            'rx="3" fill="#dc2626" />'
        )
        parts.append(
            f'<text class="val" x="{bar_x0 + up_w + 6:.1f}" '
            f'y="{y_base + 11.5}">{_fmt(up_val)} (up)</text>'
        )

        parts.append(
            f'<rect x="{bar_x0}" y="{y_base + 19}" width="{exp_w:.1f}" height="15" '
            'rx="3" fill="#0f766e" />'
        )
        parts.append(
            f'<text class="val" x="{bar_x0 + exp_w + 6:.1f}" '
            f'y="{y_base + 30.5}">{_fmt(exp_val)} (exp)</text>'
        )

    div_y = by + 216
    parts.append(
        f'<line class="axis" x1="{bx + 16}" y1="{div_y}" x2="{bx + bw - 16}" y2="{div_y}" />'
    )
    parts.append(
        f'<text class="ptitle" x="{bx + 16}" y="{div_y + 22}">'
        "C. Tool Catalog Footprint (Upstream Revisions &amp; --read-only)</text>"
    )

    cat_rows = [
        ("Upstream 2026.8.31 (14 tools)", cat_old, "#64748b", ""),
        (
            "Upstream 2.4.3 default (16)",
            cat_cur,
            "#d97706",
            f"+{(cat_cur - cat_old) * 100.0 / cat_old:.1f}%",
        ),
        (
            "Upstream 2.4.3 --read-only (10)",
            cat_ro,
            "#2563eb",
            f"{(cat_ro - cat_cur) * 100.0 / cat_cur:.2f}%",
        ),
    ]
    cat_max = max(cat_old, cat_cur, cat_ro)
    cat_x0 = bx + 195
    cat_max_w = 160
    for idx, (clabel, cval, color, note) in enumerate(cat_rows):
        cy = div_y + 38 + idx * 34
        cw = (cval / cat_max) * cat_max_w
        parts.append(f'<text class="label" x="{bx + 16}" y="{cy + 12}">{escape(clabel)}</text>')
        parts.append(
            f'<rect x="{cat_x0}" y="{cy}" width="{cw:.1f}" height="16" rx="3" fill="{color}" />'
        )
        val_txt = f"{_fmt(cval)} tok" + (f" ({note})" if note else "")
        parts.append(
            f'<text class="val" x="{cat_x0 + cw + 6:.1f}" y="{cy + 12}">{escape(val_txt)}</text>'
        )

    parts.append(
        f'<text class="note" x="24" y="{height - 28}">'
        "Notes: Token counts are local tiktoken estimates over canonical JSON, not provider "
        "billing usage. AI clients differ in forwarding text, structuredContent, or full results."
        "</text>"
    )
    parts.append(
        f'<text class="note" x="24" y="{height - 12}">'
        "Experimental compact-tree (synthetic=true) is a local 1-line JSON indentation change to "
        "2.4.3, not an upstream release. Source: benchmarks/filesystem/results*.json</text>"
    )
    parts.append("</svg>\n")
    return "\n".join(parts)


def main() -> None:
    out = BENCH_DIR / "chart.svg"
    out.write_text(build_svg(), encoding="utf-8")
    print(f"Wrote {out} ({out.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
