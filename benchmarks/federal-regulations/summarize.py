"""Summarize verified MCPBudget v0.1.1 Federal Regulations case-study outputs."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from mcpbudget.config import Count, Label
from mcpbudget.inspection import MAX_CATALOG_BYTES, canonical_json
from mcpbudget.models import InspectionError
from mcpbudget.snapshots import MAX_FILE_BYTES, Identifier, _reject_json_constant, _unique
from mcpbudget.suite import read_workload_baseline


class VerificationError(ValueError):
    """The saved measurements do not support the stated benchmark conclusion."""


_CASES = {
    "neg-upstream-missing": ("paginated", False),
    "neg-upstream-duplicate": ("paginated", True),
    "neg-experimental-missing": ("single", False),
    "neg-experimental-duplicate": ("single", True),
}
_DATASETS = {"public_inspection": 131, "open_comments": 1051}
_IDENTITY = (
    "benchmark_version",
    "mcpbudget_version",
    "server_id",
    "revision",
    "synthetic",
    "fixture_id",
    "fixture_fingerprint",
    "transport",
    "tokenizer",
    "encoding",
    "measurement",
    "serialization",
)
_SCENARIO_IDENTITY = ("tool", "sizes", "extract_fingerprint", "assert_fingerprint")
_ROW_IDENTITY = ("size", "call_count", "canonical_arguments")
_MISSING = {"count", "ids_or_order", "exact_records", "cross_page_completeness"}
_DUPLICATE = {
    "duplicates",
    "ids_or_order",
    "exact_records",
    "cross_page_duplicates",
    "cross_page_completeness",
}


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise VerificationError(message)


_POSITIVE_REVISIONS = {
    "paginated": "0.7.0-upstream-paginated-100",
    "pages": "0.7.0-upstream-per-page-peak",
    "single": "experimental-0.7.0-per-page-1500",
}
_POSITIVE_REPEATS = 3
_POSITIVE_WARMUPS = 1
_PAGE_SIZE = 100
_SINGLE_SIZE = 1500


def _positive_plan(strategy: str) -> dict[str, tuple[str, int, list[dict[str, Any]]]]:
    """The small fixed design in the matching workload-*.toml files."""
    plan: dict[str, tuple[str, int, list[dict[str, Any]]]] = {}
    for dataset, size in _DATASETS.items():
        tool = f"regulations_list_{dataset}"
        page_length = _SINGLE_SIZE if strategy == "single" else _PAGE_SIZE
        calls: list[dict[str, Any]] = []
        for offset in range(0, size, page_length):
            page = offset // page_length + 1
            args: dict[str, Any] = {"page": page, "per_page": page_length}
            if dataset == "open_comments":
                args["type"] = ["PRORULE", "RULE", "NOTICE"]
            calls.append(args)
            if strategy == "pages":
                plan[f"{dataset}_p{page}"] = (tool, min(page_length, size - offset), [args])
        if strategy != "pages":
            plan[f"{dataset}_{strategy}"] = (tool, size, calls)
    return plan


def _verify_positive(strategy: str, report: dict[str, Any]) -> None:
    _require(
        report["benchmark_version"] == 2
        and report["passed"] is True
        and report["synthetic"] is True
        and report["fixture_id"] == "federal-regulations-synthetic-v1"
        and report["revision"] == _POSITIVE_REVISIONS[strategy],
        f"{strategy}: expected the passing positive format 2 experiment.",
    )
    _require("timing" in report, f"{strategy}: positive timing evidence is missing.")
    plan = _positive_plan(strategy)
    scenarios = report["scenarios"]
    _require(
        [item["name"] for item in scenarios] == list(plan),
        f"{strategy}: positive scenario inventory or order does not match the plan.",
    )
    for sc in scenarios:
        name = sc["name"]
        tool, size, calls = plan[name]
        where = f"{strategy}/{name}@{size}"
        _require(
            sc["tool"] == tool and sc["sizes"] == [size] and len(sc["results"]) == 1,
            f"{where}: expected one result for the planned tool and size.",
        )
        row = sc["results"][0]
        _require(
            row["size"] == size
            and row["call_count"] == len(calls)
            and row["canonical_arguments"]
            == canonical_json(calls[0] if len(calls) == 1 else calls),
            f"{where}: recorded call plan does not match the experiment.",
        )
        _require(
            row["sample_count"] == len(row["trials"]) == _POSITIVE_REPEATS,
            f"{where}: expected {_POSITIVE_REPEATS} measured trials.",
        )
        _require(
            row["warmup_runs"] == _POSITIVE_WARMUPS,
            f"{where}: expected {_POSITIVE_WARMUPS} warmup in the recorded plan.",
        )
        _require(
            row["correct"] is True
            and row["passed"] is True
            and all(
                trial["returned_record_count"] == trial["valid_record_count"] == size
                and not trial["errors"]
                for trial in row["trials"]
            ),
            f"{where}: each recorded trial must pass with the expected record count.",
        )


def verify_negative(
    label: str, report: dict[str, Any], reference: dict[str, Any]
) -> dict[str, Any]:
    """Accept only the documented result of the selected deterministic fault."""
    _require(label in _CASES, "Unknown negative control.")
    strategy, duplicate = _CASES[label]
    _require(
        report.get("benchmark_version") == 2 and report.get("passed") is False,
        f"{label}: expected a failed format 2 workload.",
    )
    _require(
        reference.get("passed") is True
        and all(
            key in report and key in reference and report[key] == reference[key]
            for key in _IDENTITY
        ),
        f"{label}: reference and negative workload identities differ.",
    )
    expected_names = {f"{dataset}_{strategy}" for dataset in _DATASETS}
    sources = {}
    for value in (reference, report):
        cases = {scenario["name"]: scenario for scenario in value["scenarios"]}
        _require(
            cases.keys() == expected_names and len(value["scenarios"]) == len(expected_names),
            f"{label}: unexpected, duplicate, or missing scenario.",
        )
        sources["positive" if value is reference else "negative"] = cases
    observed = {}
    for dataset, size in _DATASETS.items():
        name = f"{dataset}_{strategy}"
        original, candidate = [sources[key][name] for key in ("positive", "negative")]
        context = f"{label}/{name}@{size}"
        _require(
            original["tool"] == f"regulations_list_{dataset}"
            and original["sizes"] == [size]
            and all(original[key] == candidate[key] for key in _SCENARIO_IDENTITY),
            f"{context}: different scenario contract.",
        )
        _require(
            len(original["results"]) == len(candidate["results"]) == 1,
            f"{context}: expected exactly one result row.",
        )
        baseline, row = original["results"][0], candidate["results"][0]
        _require(
            baseline["size"] == size
            and baseline["correct"] is True
            and baseline["returned_record_count"] == baseline["valid_record_count"] == size
            and all(row[key] == baseline[key] for key in _ROW_IDENTITY),
            f"{context}: size, call shape or positive measurement does not match.",
        )
        duplicate_visible = duplicate and dataset == "public_inspection"
        expected_errors = _DUPLICATE if duplicate_visible else _MISSING
        expected_count = size if duplicate_visible else size - 1
        # The duplicate is injected at zero-based index 100. Open-comments
        # deduplicates before returning, so only the first 100 match in order.
        expected_valid = 100 if duplicate and dataset == "open_comments" else size - 1
        _require(
            row["passed"] is False
            and row["correct"] is False
            and row["budget_passed"] is True
            and row["failure_reasons"] == ["correctness"]
            and row["budget_violations"] == [],
            f"{context}: expected correctness-only failure, not another reason.",
        )
        _require(
            len(row["errors"]) == len(expected_errors)
            and set(row["errors"]) == expected_errors
            and row["returned_record_count"] == expected_count
            and row["valid_record_count"] == expected_valid
            and row["sample_count"] == 1
            and row["warmup_runs"] == 0,
            f"{context}: unexpected error codes, record counts or trial coverage.",
        )
        observed[name] = {
            key: row[key]
            for key in (
                "correct",
                "returned_record_count",
                "valid_record_count",
                "failure_reasons",
                "errors",
            )
        }
    return {"passed": False, "scenarios": observed}


def _measurement(path: Path) -> dict[str, Any]:
    return read_workload_baseline(path).to_payload()


class _InspectTool(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    name: Identifier
    bytes: int = Field(gt=0, le=MAX_CATALOG_BYTES)
    tokens: Count
    name_tokens: Count
    description_tokens: Count
    input_schema_tokens: Count
    output_schema_tokens: Count


class _InspectCatalog(BaseModel):
    """The CLI inspect format, which contains no raw definitions or snapshot digests."""

    model_config = ConfigDict(strict=True, extra="forbid")

    format_version: int
    server_id: Label
    transport: Literal["stdio", "streamable_http"]
    protocol_version: Identifier
    sdk_version: Identifier
    mcpbudget_version: Identifier
    serialization: Literal["sdk-tool-array-v1"]
    measurement: Literal["estimated_serialized_json"]
    tokenizer: Identifier
    encoding: Identifier
    tool_count: Count
    total_schema_tokens: Count
    total_schema_bytes: int = Field(ge=2, le=MAX_CATALOG_BYTES)
    tools: list[_InspectTool]


def _read_catalog(path: Path) -> _InspectCatalog:
    label = path.name
    try:
        with path.open("rb") as file:
            raw = file.read(MAX_FILE_BYTES + 1)
        _require(len(raw) <= MAX_FILE_BYTES, f"{label}: inspection report exceeds 32 MiB.")
        data = json.loads(
            raw.decode("utf-8"),
            object_pairs_hook=_unique,
            parse_constant=_reject_json_constant,
        )
    except VerificationError:
        raise
    except (OSError, ValueError, RecursionError, OverflowError):
        raise VerificationError(f"{label}: cannot read a valid inspection JSON report.") from None
    try:
        report = _InspectCatalog.model_validate(data)
    except ValidationError as exc:
        # Keep a known field name, not a Pydantic rendering of untrusted data.
        location = exc.errors(include_input=False, include_context=False)[0]["loc"]
        field = (
            location[0] if location and location[0] in _InspectCatalog.model_fields else "catalog"
        )
        raise VerificationError(f"{label}: invalid field {field}.") from None

    _require(report.format_version == 1, f"{label}: unsupported inspection format_version.")
    names = [tool.name for tool in report.tools]
    _require(
        len(names) == report.tool_count and names == sorted(set(names)),
        f"{label}: inconsistent or duplicate tool inventory.",
    )
    # Match the canonical compact JSON array accounting in Snapshot: two
    # brackets, one comma between adjacent definitions, then definition bytes.
    size = 2 + sum(tool.bytes for tool in report.tools) + max(0, report.tool_count - 1)
    _require(size == report.total_schema_bytes, f"{label}: inconsistent catalog byte total.")
    # Tokenization runs over the complete array. It is not a sum of the
    # separately tokenized definitions or fields, and bodies aren't retained.
    _require(
        report.total_schema_tokens <= report.total_schema_bytes,
        f"{label}: total_schema_tokens exceeds catalog bytes.",
    )
    for tool in report.tools:
        _require(
            max(
                tool.tokens,
                tool.name_tokens,
                tool.description_tokens,
                tool.input_schema_tokens,
                tool.output_schema_tokens,
            )
            <= tool.bytes,
            f"{label}: individual token count exceeds definition bytes.",
        )
    return report


def _verify_catalog_pair(upstream: _InspectCatalog, experimental: _InspectCatalog) -> None:
    for field in (
        "serialization",
        "measurement",
        "encoding",
        "tokenizer",
        "transport",
        "protocol_version",
        "sdk_version",
    ):
        _require(
            getattr(upstream, field) == getattr(experimental, field),
            f"Inspection catalogs use different {field}.",
        )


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
    _require(bool(rows), f"No per-page scenarios matching {prefix}.")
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


def summarize(out_dir: Path) -> None:
    insp_up = _read_catalog(out_dir / "inspect-upstream.json")
    insp_exp = _read_catalog(out_dir / "inspect-experimental.json")
    _verify_catalog_pair(insp_up, insp_exp)
    pag = _measurement(out_dir / "results-upstream-paginated.json")
    per_page = _measurement(out_dir / "results-upstream-per-page.json")
    single = _measurement(out_dir / "results-experimental-large.json")

    for strategy, report in (("paginated", pag), ("pages", per_page), ("single", single)):
        _verify_positive(strategy, report)
        _require(
            report["fixture_fingerprint"] == pag["fixture_fingerprint"],
            "Positive control fixture fingerprint changed.",
        )

    neg_controls = {
        label: verify_negative(
            label,
            _measurement(out_dir / f"{label}.json"),
            pag if strategy == "paginated" else single,
        )
        for label, (strategy, _) in _CASES.items()
    }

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
        for measured, expected in (
            ("sum_response_tokens", "response_tokens_median"),
            ("sum_response_bytes", "response_bytes"),
            ("sum_text_tokens", "text_tokens"),
            ("sum_structured_tokens", "structured_tokens"),
            ("sum_structured_bytes", "structured_bytes"),
        ):
            _require(
                peaks[measured] == p_row[expected], f"{key}: per-page sum differs for {expected}."
            )
        _require(
            p_row["size"] == s_row["size"] == _DATASETS[key]
            and p_row["call_count"] == peaks["page_count"],
            f"{key}: positive control sizes or pagination do not match.",
        )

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
            "upstream_0_7_0_tools": insp_up.tool_count,
            "upstream_0_7_0_schema_tokens": insp_up.total_schema_tokens,
            "upstream_0_7_0_schema_bytes": insp_up.total_schema_bytes,
            "experimental_1500_tools": insp_exp.tool_count,
            "experimental_1500_schema_tokens": insp_exp.total_schema_tokens,
            "experimental_1500_schema_bytes": insp_exp.total_schema_bytes,
        },
        "comparisons": comparisons,
        "negative_controls": neg_controls,
    }

    out_path = out_dir / "summary.json"
    out_path.write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=2, sort_keys=True))


def main() -> None:
    if len(sys.argv) != 2:
        print("Usage: summarize.py RESULTS_DIRECTORY", file=sys.stderr)
        raise SystemExit(2)
    try:
        summarize(Path(sys.argv[1]).resolve())
    except VerificationError as exc:
        print(f"Benchmark verification failed: {exc}", file=sys.stderr)
        raise SystemExit(1) from None
    except InspectionError as exc:
        print(
            f"Benchmark verification failed: invalid workload evidence [{exc.code}].",
            file=sys.stderr,
        )
        raise SystemExit(1) from None
    except (OSError, ValueError, KeyError, TypeError, IndexError, ZeroDivisionError):
        print("Benchmark verification failed: missing or malformed input data.", file=sys.stderr)
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
