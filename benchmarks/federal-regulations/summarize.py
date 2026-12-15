"""Summarize verified MCPBudget v0.1.1 Federal Regulations case-study outputs."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any


def _load(path: Path) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


def _scenario_row(report: dict[str, Any], name: str) -> tuple[dict[str, Any], dict[str, Any]]:
    for sc in report["scenarios"]:
        if sc["name"] == name:
            row = sc["results"][0]
            timing = report["timing"]["scenarios"][name][str(row["size"])]
            return row, timing
    raise KeyError(f"Scenario not found: {name}")


def _peak_from_pages(per_page: dict[str, Any], prefix: str) -> dict[str, Any]:
    rows = [
        (sc["name"], sc["results"][0], per_page["timing"]["scenarios"][sc["name"]])
        for sc in per_page["scenarios"]
        if sc["name"].startswith(prefix)
    ]
    assert rows, f"No per-page scenarios matching {prefix}"
    return {
        "page_count": len(rows),
        "sum_response_tokens": sum(r["response_tokens_median"] for _, r, _ in rows),
        "sum_response_bytes": sum(r["response_bytes"] for _, r, _ in rows),
        "sum_text_tokens": sum(r["text_tokens"] for _, r, _ in rows),
        "sum_structured_tokens": sum(r["structured_tokens"] for _, r, _ in rows),
        "sum_structured_bytes": sum(r["structured_bytes"] for _, r, _ in rows),
        "peak_response_tokens": max(r["response_tokens_median"] for _, r, _ in rows),
        "peak_response_bytes": max(r["response_bytes"] for _, r, _ in rows),
        "peak_text_tokens": max(r["text_tokens"] for _, r, _ in rows),
        "peak_structured_tokens": max(r["structured_tokens"] for _, r, _ in rows),
        "peak_structured_bytes": max(r["structured_bytes"] for _, r, _ in rows),
    }


def _pct(delta: float, base: float) -> float:
    return round((delta / base) * 100.0, 2) if base else 0.0


def main() -> None:
    out_dir = Path(sys.argv[1]).resolve()
    insp_up = _load(out_dir / "inspect-upstream.json")
    insp_exp = _load(out_dir / "inspect-experimental.json")
    pag = _load(out_dir / "results-upstream-paginated.json")
    per_page = _load(out_dir / "results-upstream-per-page.json")
    single = _load(out_dir / "results-experimental-large.json")

    assert pag["benchmark_version"] == 2 and pag["passed"] is True
    assert per_page["benchmark_version"] == 2 and per_page["passed"] is True
    assert single["benchmark_version"] == 2 and single["passed"] is True
    assert pag["fixture_fingerprint"] == single["fixture_fingerprint"]
    assert pag["fixture_fingerprint"] == per_page["fixture_fingerprint"]

    datasets: list[tuple[str, str, str, str]] = [
        (
            "public_inspection",
            "public_inspection_paginated",
            "public_inspection_single",
            "public_inspection_p",
        ),
        (
            "open_comments",
            "open_comments_paginated",
            "open_comments_single",
            "open_comments_p",
        ),
    ]

    comparisons: dict[str, Any] = {}
    for key, pag_name, single_name, page_prefix in datasets:
        p_row, p_tim = _scenario_row(pag, pag_name)
        s_row, s_tim = _scenario_row(single, single_name)
        peaks = _peak_from_pages(per_page, page_prefix)

        # Verify per-page sums match the multi-page paginated total exactly.
        assert peaks["sum_response_tokens"] == p_row["response_tokens_median"], (key, peaks, p_row)
        assert peaks["sum_response_bytes"] == p_row["response_bytes"], (key, peaks, p_row)
        assert peaks["sum_text_tokens"] == p_row["text_tokens"], (key, peaks, p_row)
        assert peaks["sum_structured_tokens"] == p_row["structured_tokens"], (key, peaks, p_row)

        comparisons[key] = {
            "records": p_row["size"],
            "paginated_upstream_0_7_0": {
                "calls": p_row["call_count"],
                "total_response_tokens": p_row["response_tokens_median"],
                "peak_response_tokens": peaks["peak_response_tokens"],
                "total_response_bytes": p_row["response_bytes"],
                "peak_response_bytes": peaks["peak_response_bytes"],
                "total_text_tokens": p_row["text_tokens"],
                "peak_text_tokens": peaks["peak_text_tokens"],
                "total_structured_tokens": p_row["structured_tokens"],
                "peak_structured_tokens": peaks["peak_structured_tokens"],
                "total_structured_bytes": p_row["structured_bytes"],
                "peak_structured_bytes": peaks["peak_structured_bytes"],
                "round_trip_ms_p50": p_tim["round_trip_ms"]["p50"],
                "round_trip_ms_p95": p_tim["round_trip_ms"]["p95"],
                "tokenization_ms_p50": p_tim["tokenization_ms"]["p50"],
                "correct": p_row["correct"],
                "deterministic_across_trials": p_row["deterministic_across_trials"],
                "valid_record_count": p_row["valid_record_count"],
            },
            "large_single_call_experimental_1500": {
                "calls": s_row["call_count"],
                "total_response_tokens": s_row["response_tokens_median"],
                "peak_response_tokens": s_row["response_tokens_median"],
                "total_response_bytes": s_row["response_bytes"],
                "peak_response_bytes": s_row["response_bytes"],
                "total_text_tokens": s_row["text_tokens"],
                "peak_text_tokens": s_row["text_tokens"],
                "total_structured_tokens": s_row["structured_tokens"],
                "peak_structured_tokens": s_row["structured_tokens"],
                "total_structured_bytes": s_row["structured_bytes"],
                "peak_structured_bytes": s_row["structured_bytes"],
                "round_trip_ms_p50": s_tim["round_trip_ms"]["p50"],
                "round_trip_ms_p95": s_tim["round_trip_ms"]["p95"],
                "tokenization_ms_p50": s_tim["tokenization_ms"]["p50"],
                "correct": s_row["correct"],
                "deterministic_across_trials": s_row["deterministic_across_trials"],
                "valid_record_count": s_row["valid_record_count"],
            },
            "delta_single_vs_paginated": {
                "calls_delta": s_row["call_count"] - p_row["call_count"],
                "total_response_tokens_delta": (
                    s_row["response_tokens_median"] - p_row["response_tokens_median"]
                ),
                "total_response_tokens_pct": _pct(
                    s_row["response_tokens_median"] - p_row["response_tokens_median"],
                    p_row["response_tokens_median"],
                ),
                "total_response_bytes_delta": s_row["response_bytes"] - p_row["response_bytes"],
                "peak_response_tokens_ratio": round(
                    s_row["response_tokens_median"] / peaks["peak_response_tokens"], 2
                ),
                "peak_response_bytes_ratio": round(
                    s_row["response_bytes"] / peaks["peak_response_bytes"], 2
                ),
                "total_text_tokens_delta": s_row["text_tokens"] - p_row["text_tokens"],
                "total_text_tokens_pct": _pct(
                    s_row["text_tokens"] - p_row["text_tokens"],
                    p_row["text_tokens"],
                ),
                "total_structured_tokens_delta": (
                    s_row["structured_tokens"] - p_row["structured_tokens"]
                ),
                "total_structured_tokens_pct": _pct(
                    s_row["structured_tokens"] - p_row["structured_tokens"],
                    p_row["structured_tokens"],
                ),
                "round_trip_ms_p50_delta": round(
                    s_tim["round_trip_ms"]["p50"] - p_tim["round_trip_ms"]["p50"], 3
                ),
                "round_trip_ms_p50_pct": _pct(
                    s_tim["round_trip_ms"]["p50"] - p_tim["round_trip_ms"]["p50"],
                    p_tim["round_trip_ms"]["p50"],
                ),
            },
        }

    neg_controls: dict[str, Any] = {}
    for label in (
        "neg-upstream-missing",
        "neg-upstream-duplicate",
        "neg-experimental-missing",
        "neg-experimental-duplicate",
    ):
        neg = _load(out_dir / f"{label}.json")
        assert neg["passed"] is False, f"Negative control {label} unexpectedly passed!"
        neg_controls[label] = {
            "passed": neg["passed"],
            "scenarios": {
                sc["name"]: {
                    "correct": sc["results"][0]["correct"],
                    "returned_record_count": sc["results"][0]["returned_record_count"],
                    "valid_record_count": sc["results"][0]["valid_record_count"],
                    "failure_reasons": sc["results"][0]["failure_reasons"],
                    "errors": sc["results"][0]["errors"],
                }
                for sc in neg["scenarios"]
            },
        }

    summary = {
        "upstream_repo": "cyanheads/federal-regulations-mcp-server",
        "upstream_issue": "https://github.com/cyanheads/federal-regulations-mcp-server/issues/102",
        "upstream_commit": "166e6b7b60190746d984cfdc61cebc016d1e66be",
        "upstream_npm_package": "@cyanheads/federal-regulations-mcp-server@0.7.0",
        "upstream_npm_integrity": (
            "sha512-jUo7AGW2rFclwBm8gZn8tKwdMo4zxQcnmgUdjBPI+p8QvXOxBQHq7Kk80Qs9H/EtbcFaphYMKvkNwVFIw8Hopg=="
        ),
        "fixture_id": pag["fixture_id"],
        "fixture_fingerprint": pag["fixture_fingerprint"],
        "fixture_nature": "deterministic_synthetic_replay",
        "mcpbudget_version": pag["mcpbudget_version"],
        "benchmark_version": pag["benchmark_version"],
        "catalog": {
            "upstream_0_7_0_tools": insp_up["tool_count"],
            "upstream_0_7_0_schema_tokens": insp_up["total_schema_tokens"],
            "upstream_0_7_0_schema_bytes": insp_up["total_schema_bytes"],
            "experimental_1500_tools": insp_exp["tool_count"],
            "experimental_1500_schema_tokens": insp_exp["total_schema_tokens"],
            "experimental_1500_schema_bytes": insp_exp["total_schema_bytes"],
        },
        "comparisons": comparisons,
        "negative_controls": neg_controls,
    }

    out_path = out_dir / "summary.json"
    out_path.write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
