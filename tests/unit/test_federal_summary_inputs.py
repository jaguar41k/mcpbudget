"""Synthetic, independently keyed inputs for the Federal summary consumer."""

import copy
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from mcpbudget.inspection import canonical_json
from mcpbudget.suite import (
    WorkloadBaseline,
    _summarize_trials,
    _Trial,
    summarize_timing,
)

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "benchmarks/federal-regulations/summarize.py"
POSITIVE = {
    "paginated": "results-upstream-paginated.json",
    "pages": "results-upstream-per-page.json",
    "single": "results-experimental-large.json",
}
DATA = (("public_inspection", 131), ("open_comments", 1051))
TOOLS = [f"regulations_list_{dataset}" for dataset, _ in DATA]
IDENTITIES = {
    "paginated": "0.7.0-upstream-paginated-100",
    "pages": "0.7.0-upstream-per-page-peak",
    "single": "experimental-0.7.0-per-page-1500",
}
MISSING = ["count", "ids_or_order", "exact_records", "cross_page_completeness"]
DUPLICATE = [
    "duplicates",
    "ids_or_order",
    "exact_records",
    "cross_page_duplicates",
    "cross_page_completeness",
]


def args_for(dataset: str, page: int, limit: int) -> dict[str, Any]:
    value: dict[str, Any] = {"page": page, "per_page": limit}
    if dataset == "open_comments":
        value["type"] = ["PRORULE", "RULE", "NOTICE"]
    return value


def timing_for(count: int) -> dict[str, Any]:
    return {
        "sample_count": count,
        "round_trip_ms": summarize_timing([1.0] * count),
        "tokenization_ms": summarize_timing([2.0] * count),
    }


def row_for(
    size: int,
    calls: list[dict[str, Any]],
    *,
    count: int | None = None,
    valid: int | None = None,
    errors: list[str] | None = None,
    repetitions: int = 3,
    warmup: int = 1,
) -> dict[str, Any]:
    trial = _Trial(
        response_tokens=size * 10,
        response_bytes=size * 100,
        structured_tokens=size * 4,
        structured_bytes=size * 40,
        text_tokens=size * 3,
        returned_record_count=size if count is None else count,
        valid_record_count=size if valid is None else valid,
        secondary_counts={},
        errors=errors or [],
        content_group=0,
    )
    return {
        "size": size,
        "call_count": len(calls),
        "canonical_arguments": canonical_json(calls[0] if len(calls) == 1 else calls),
        "argument_tokens": 1,
        "step_tokens": None,
        "warmup_runs": warmup,
        **_summarize_trials([trial] * repetitions),
        "trials": [trial.model_dump() for _ in range(repetitions)],
        "budget_passed": True,
        "budget_violations": [],
        "failure_reasons": ["correctness"] if errors else [],
        "passed": not errors,
    }


def scenario_for(
    name: str,
    dataset: str,
    size: int,
    calls: list[dict[str, Any]],
    negative: str | None,
) -> dict[str, Any]:
    if negative is None:
        row = row_for(size, calls)
    else:
        visible = negative == "duplicate" and dataset == "public_inspection"
        count = size if visible else size - 1
        valid = 100 if negative == "duplicate" and dataset == "open_comments" else size - 1
        row = row_for(
            size,
            calls,
            count=count,
            valid=valid,
            errors=DUPLICATE if visible else MISSING,
            repetitions=1,
            warmup=0,
        )
    return {
        "name": name,
        "tool": f"regulations_list_{dataset}",
        "sizes": [size],
        "extract_fingerprint": "1" * 64,
        "assert_fingerprint": "2" * 64,
        "run_budget": {},
        "results": [row],
    }


def workload(strategy: str, negative: str | None = None) -> dict[str, Any]:
    base: dict[str, Any] = json.loads((ROOT / "examples/workload-gate-baseline.json").read_bytes())
    atom = base["catalog"]["allowed_tool_definitions"]["list_items"]
    base.update(
        fixture_id="federal-regulations-synthetic-v1",
        fixture_fingerprint="e" * 64,
        revision=IDENTITIES[strategy],
        allowed_tools=TOOLS,
        passed=negative is None,
        scenarios=[],
        catalog={
            "tool_count": 2,
            "total_schema_bytes": 2 * atom["bytes"] + 3,
            "total_schema_tokens": 2 * atom["tokens"],
            "catalog_sha256": "f" * 64,
            "allowed_tool_definitions": {name: atom for name in TOOLS},
        },
        timing={
            "clock": "time.perf_counter_ns",
            "percentile_method": "nearest_rank",
            "note": "Synthetic test timing.",
            "startup_ms": 0.0,
            "discovery_ms": 0.0,
            "scenarios": {},
        },
    )
    for dataset, size in DATA:
        page_count = (size + 99) // 100
        if strategy == "pages":
            for page in range(1, page_count + 1):
                name = f"{dataset}_p{page}"
                width = min(size - (page - 1) * 100, 100)
                base["scenarios"].append(
                    scenario_for(name, dataset, width, [args_for(dataset, page, 100)], negative)
                )
        else:
            name = f"{dataset}_{strategy}"
            calls = (
                [args_for(dataset, p, 100) for p in range(1, page_count + 1)]
                if strategy == "paginated"
                else [args_for(dataset, 1, 1500)]
            )
            base["scenarios"].append(scenario_for(name, dataset, size, calls, negative))
    for sc in base["scenarios"]:
        r = sc["results"][0]
        base["timing"]["scenarios"][sc["name"]] = {str(r["size"]): timing_for(r["sample_count"])}
    WorkloadBaseline.model_validate(base)
    return base


def catalog() -> dict[str, Any]:
    raw = {"name": "local_fixture", "inputSchema": {"type": "object"}}
    size = len(canonical_json(raw).encode())
    return {
        "format_version": 1,
        "server_id": "catalog-fixture",
        "transport": "stdio",
        "protocol_version": "2026-07-28",
        "sdk_version": "2.3.0",
        "mcpbudget_version": "0.1.1",
        "measurement": "estimated_serialized_json",
        "serialization": "sdk-tool-array-v1",
        "tokenizer": "tiktoken/0.14.0",
        "encoding": "o200k_base",
        "tool_count": 1,
        "total_schema_bytes": size + 2,
        "total_schema_tokens": 8,
        "tools": [
            {
                "name": raw["name"],
                "tokens": 7,
                "bytes": size,
                "name_tokens": 2,
                "input_schema_tokens": 2,
                "output_schema_tokens": 0,
                "description_tokens": 0,
            }
        ],
    }


def put(directory: Path, name: str, value: object) -> None:
    (directory / name).write_text(json.dumps(value), encoding="utf-8")


@pytest.fixture
def bundle(tmp_path: Path) -> Path:
    for strategy, artifact in POSITIVE.items():
        put(tmp_path, artifact, workload(strategy))
    for label, strategy in (("upstream", "paginated"), ("experimental", "single")):
        for fault in ("missing", "duplicate"):
            put(tmp_path, f"neg-{label}-{fault}.json", workload(strategy, fault))
    for kind in ("upstream", "experimental"):
        put(tmp_path, f"inspect-{kind}.json", catalog())
    return tmp_path


def run(bundle: Path, optimized: bool) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, *(["-O"] if optimized else []), SCRIPT, bundle],
        capture_output=True,
        encoding="utf-8",
        check=False,
        timeout=30,
    )


def tune(row: dict[str, Any], count: int, warmup: int) -> None:
    trials = [row["trials"][0]] * count
    row.update(
        _summarize_trials([_Trial.model_validate(x) for x in trials]),
        trials=trials,
        warmup_runs=warmup,
    )


@pytest.mark.parametrize("optimized", [False, True])
@pytest.mark.parametrize(
    ("case", "strategy", "diagnostic", "structural"),
    [
        ("ok", "paginated", "", True),
        ("one", "paginated", "expected 3 measured trials", True),
        ("two", "pages", "expected 3 measured trials", True),
        ("four", "single", "expected 3 measured trials", True),
        ("no-warmup", "pages", "expected 1 warmup", True),
        ("two-warmups", "single", "expected 1 warmup", True),
        ("short-scenario", "paginated", "invalid workload evidence", False),
        ("short-page", "pages", "invalid workload evidence", False),
        ("missing-row", "pages", "scenario inventory or order", True),
        ("duplicate-row", "single", "invalid workload evidence", False),
        ("unexpected-scenario", "paginated", "scenario inventory or order", True),
        ("extra-call", "paginated", "call plan", True),
        ("reversed-pages", "paginated", "call plan", True),
    ],
)
def test_positive_plan(
    bundle: Path,
    optimized: bool,
    case: str,
    strategy: str,
    diagnostic: str,
    structural: bool,
) -> None:
    artifact = POSITIVE[strategy]
    data = json.loads((bundle / artifact).read_bytes())
    rows = data["scenarios"]
    if case in {"one", "two", "four", "no-warmup", "two-warmups", "short-scenario", "short-page"}:
        count = {"one": 1, "two": 2, "four": 4, "short-scenario": 1, "short-page": 1}.get(case, 3)
        warmup = {"no-warmup": 0, "two-warmups": 2}.get(case, 1)
        for sc in rows[:1] if case.startswith("short-") else rows:
            row = sc["results"][0]
            tune(row, count, warmup)
            data["timing"]["scenarios"][sc["name"]][str(row["size"])] = timing_for(count)
    elif case == "missing-row":
        dropped = rows.pop()
        del data["timing"]["scenarios"][dropped["name"]]
    elif case == "duplicate-row":
        rows[0]["results"].append(copy.deepcopy(rows[0]["results"][0]))
    elif case == "unexpected-scenario":
        extra = copy.deepcopy(rows[0])
        extra["name"] = "unexpected"
        data["timing"]["scenarios"]["unexpected"] = data["timing"]["scenarios"][rows[0]["name"]]
        rows.append(extra)
    elif case in {"extra-call", "reversed-pages"}:
        row = rows[0]["results"][0]
        args = json.loads(row["canonical_arguments"])
        if case == "extra-call":
            args.append(args[-1])
        else:
            args.reverse()
        row.update(canonical_arguments=canonical_json(args), call_count=len(args))
    if structural:
        WorkloadBaseline.model_validate(data)
    else:
        with pytest.raises(ValidationError):
            WorkloadBaseline.model_validate(data)
    put(bundle, artifact, data)
    summary = bundle / "summary.json"
    if case != "missing-row":
        summary.write_bytes(b"previously accepted summary")
    result = run(bundle, optimized)
    if case == "ok":
        assert result.returncode == 0, result.stderr
        assert json.loads(result.stdout)["benchmark_version"] == 2
    else:
        assert result.returncode == 1, result.stdout
        assert diagnostic in result.stderr
        if case == "missing-row":
            assert not summary.exists()
        else:
            assert summary.read_bytes() == b"previously accepted summary"
