"""Unit tests for generalized workload config, statistics, baselines, and compatibility."""

import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from mcpbudget.models import InspectionError
from mcpbudget.suite import (
    BENCHMARK_VERSION,
    MEASUREMENT_ID,
    SERIALIZATION_ID,
    WorkloadBaseline,
    WorkloadBudget,
    WorkloadExecutionPlan,
    compare_workloads,
    load_suite_config,
    nearest_rank_percentile,
    read_workload_baseline,
    render_suite_csv,
    summarize_timing,
    write_workload_baseline,
)

VALID_SUITE = """
version = 1
server_id = "demo-suite"
revision = "1.0.0"

[server]
transport = "stdio"
command = "python"
args = ["server.py"]

[workload]
fixture_id = "fix-v1"
allowed_tools = ["search"]
repetitions = 3
warmup_runs = 1

[[scenarios]]
name = "basic"
tool = "search"
sizes = [1, 10]
size_arg = "limit"
arguments = { query = "record" }

[scenarios.extract]
adapter = "structured_json"
path = ["results"]

[scenarios.assert]
count_equals_size = true
id_field = "id"
"""


def _baseline_payload(**overrides: Any) -> dict[str, Any]:
    fp = "a" * 64
    base: dict[str, Any] = {
        "benchmark_version": BENCHMARK_VERSION,
        "synthetic": True,
        "server_id": "demo-suite",
        "server_name": "demo-server",
        "server_version": "1.0.0",
        "revision": "rev-1",
        "transport": "stdio",
        "protocol_version": "2026-07-28",
        "sdk_version": "2.3.0",
        "mcpbudget_version": "0.1.0.dev0",
        "tokenizer": "tiktoken/0.14.0",
        "encoding": "o200k_base",
        "serialization": SERIALIZATION_ID,
        "measurement": MEASUREMENT_ID,
        "fixture_id": "fix-v1",
        "fixture_fingerprint": fp,
        "allowed_tools": ["search"],
        "max_response_bytes": 524288,
        "request_timeout_seconds": 15.0,
        "catalog": {
            "tool_count": 1,
            "total_schema_tokens": 100,
            "total_schema_bytes": 400,
            "catalog_sha256": fp,
            "allowed_tool_definitions": {
                "search": {"tokens": 98, "bytes": 398, "sha256": fp},
            },
        },
        "scenarios": [
            {
                "name": "basic",
                "tool": "search",
                "sizes": [10],
                "run_budget": {},
                "extract_fingerprint": (
                    "05ba9d581ba8eab353878e7174b877292dc554490be4f54fd27e4fec9295b5b0"
                ),
                "assert_fingerprint": (
                    "371810dc4b5e3f8475a27b48a624fa434d3780d65fd66d527a3c4b88beda69b5"
                ),
                "results": [
                    {
                        "size": 10,
                        "call_count": 1,
                        "canonical_arguments": '{"limit":10,"query":"record"}',
                        "argument_tokens": 9,
                        "response_tokens": 200,
                        "response_bytes": 800,
                        "structured_tokens": 100,
                        "structured_bytes": 400,
                        "text_tokens": 100,
                        "returned_record_count": 10,
                        "valid_record_count": 10,
                        "tokens_per_useful_result": 20.0,
                        "step_tokens": None,
                        "size_stable_across_trials": True,
                        "content_stable_across_trials": True,
                        "trials": [
                            dict(
                                response_tokens=200,
                                response_bytes=800,
                                structured_tokens=100,
                                structured_bytes=400,
                                text_tokens=100,
                                returned_record_count=10,
                                valid_record_count=10,
                                errors=[],
                                secondary_counts={},
                                content_group=0,
                            )
                            for _ in range(3)
                        ],
                        "deterministic_across_trials": True,
                        "response_tokens_min": 200,
                        "response_tokens_median": 200,
                        "response_tokens_max": 200,
                        "sample_count": 3,
                        "warmup_runs": 1,
                        "correct": True,
                        "errors": [],
                        "budget_passed": True,
                        "budget_violations": [],
                        "failure_reasons": [],
                        "passed": True,
                    }
                ],
            }
        ],
        "passed": True,
        "timing": {
            "clock": "time.perf_counter_ns",
            "percentile_method": "nearest_rank",
            "note": "Test timing metadata.",
            "startup_ms": 10.0,
            "discovery_ms": 2.0,
            "scenarios": {
                "basic": {
                    "10": {
                        "sample_count": 3,
                        "round_trip_ms": {
                            "sample_count": 3,
                            "min": 1.0,
                            "p50": 1.0,
                            "p95": 1.0,
                            "max": 1.0,
                            "samples": [1.0, 1.0, 1.0],
                        },
                        "tokenization_ms": {
                            "sample_count": 3,
                            "min": 0.5,
                            "p50": 0.5,
                            "p95": 0.5,
                            "max": 0.5,
                            "samples": [0.5, 0.5, 0.5],
                        },
                    }
                }
            },
        },
    }
    base.update(overrides)
    return base


def test_load_suite_config_and_manifest_fingerprint_verification(tmp_path: Path) -> None:
    manifest = {"scenarios": {"basic": {"1": {"expected_count": 1}, "10": {"expected_count": 10}}}}
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    cfg_path = tmp_path / "workload.toml"
    cfg_path.write_text(
        VALID_SUITE.replace(
            'fixture_id = "fix-v1"',
            'fixture_id = "fix-v1"\nfixture_manifest = "manifest.json"',
        ).replace(
            'id_field = "id"',
            'id_field = "id"\nmanifest_key = "basic"',
        ),
        encoding="utf-8",
    )
    config, loaded_manifest, fp = load_suite_config(cfg_path)
    assert config.server_id == "demo-suite"
    assert loaded_manifest == manifest
    assert len(fp) == 64

    bad_fp = tmp_path / "bad_fp.toml"
    bad_fp.write_text(
        cfg_path.read_text(encoding="utf-8").replace(
            'fixture_manifest = "manifest.json"',
            f'fixture_manifest = "manifest.json"\nfixture_fingerprint = "{"0" * 64}"',
        ),
        encoding="utf-8",
    )
    with pytest.raises(InspectionError) as err:
        load_suite_config(bad_fp)
    assert err.value.code == "config"


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ('tool = "search"', 'tool = "not_allowlisted"'),
        ("sizes = [1, 10]", "sizes = [10, 1]"),
        ("sizes = [1, 10]", "sizes = [1, 1]"),
        ("version = 1", 'version = 1\nextra_secret = "PRIVATE"'),
        ("repetitions = 3", "repetitions = 0"),
        ('adapter = "structured_json"', 'adapter = "eval_python"'),
    ],
)
def test_invalid_suite_configs_fail_without_echoing_secrets(
    tmp_path: Path, before: str, after: str
) -> None:
    path = tmp_path / "invalid.toml"
    path.write_text(VALID_SUITE.replace(before, after), encoding="utf-8")
    with pytest.raises(InspectionError) as err:
        load_suite_config(path)
    assert err.value.code == "config"
    assert "PRIVATE" not in str(err.value)


def test_nearest_rank_percentile_and_timing_summary() -> None:
    samples = [5.0, 1.0, 3.0, 4.0, 2.0]
    assert nearest_rank_percentile(samples, 50.0) == 3.0
    assert nearest_rank_percentile(samples, 95.0) == 5.0
    summary = summarize_timing(samples)
    assert summary["sample_count"] == 5
    assert summary["min"] == 1.0
    assert summary["p50"] == 3.0
    assert summary["p95"] == 5.0
    assert summary["max"] == 5.0
    assert summary["samples"] == [5.0, 1.0, 3.0, 4.0, 2.0]


def test_baseline_atomic_write_omit_timing_and_strict_read(tmp_path: Path) -> None:
    target = tmp_path / "baseline.json"
    payload = _baseline_payload()
    write_workload_baseline(target, payload, omit_timing=True)
    loaded = read_workload_baseline(target)
    assert loaded.timing is None
    assert loaded.server_id == "demo-suite"

    bad_json = tmp_path / "nan.json"
    bad_json.write_text('{"benchmark_version": 1, "x": NaN}', encoding="utf-8")
    with pytest.raises(InspectionError) as err:
        read_workload_baseline(bad_json)
    assert err.value.code == "baseline"

    future = tmp_path / "future.json"
    future.write_text(json.dumps({**payload, "benchmark_version": 999}), encoding="utf-8")
    with pytest.raises(InspectionError) as future_err:
        read_workload_baseline(future)
    assert future_err.value.code == "incompatible"


def test_cross_revision_comparison_allows_version_change_and_rejects_incompatibilities(
    comparison_plan: WorkloadExecutionPlan,
) -> None:
    base = WorkloadBaseline.model_validate(_baseline_payload())
    upgraded_payload = _baseline_payload(server_version="2.0.0", revision="rev-2")
    upgraded_payload["timing"]["startup_ms"] = 999.0
    upgraded = WorkloadBaseline.model_validate(upgraded_payload)
    diff = compare_workloads(
        base,
        upgraded,
        enforce_budgets=True,
        plan=replace(
            comparison_plan,
            default_budget=WorkloadBudget(max_growth_tokens=0, max_growth_percent=0.0),
        ),
    )
    assert diff["passed"] is True
    assert diff["baseline_server_version"] == "1.0.0"
    assert diff["current_server_version"] == "2.0.0"

    # Incompatible fixture fingerprint must fail closed.
    bad_fp = WorkloadBaseline.model_validate(_baseline_payload(fixture_fingerprint="b" * 64))
    with pytest.raises(InspectionError) as fp_err:
        compare_workloads(base, bad_fp)
    assert fp_err.value.code == "incompatible"

    # Incompatible canonical arguments must fail closed.
    bad_args_payload = _baseline_payload()
    bad_args_payload["scenarios"][0]["results"][0]["canonical_arguments"] = '{"limit":10}'
    bad_args = WorkloadBaseline.model_validate(bad_args_payload)
    with pytest.raises(InspectionError) as args_err:
        compare_workloads(base, bad_args)
    assert args_err.value.code == "incompatible"


def test_comparison_distinguishes_budget_and_correctness_regressions(
    comparison_plan: WorkloadExecutionPlan,
) -> None:
    base = WorkloadBaseline.model_validate(_baseline_payload())

    inflated_payload = _baseline_payload(server_version="2.0.0")
    inf_row_data = inflated_payload["scenarios"][0]["results"][0]
    inf_row_data["response_tokens"] = 250
    inf_row_data["response_tokens_min"] = 250
    inf_row_data["response_tokens_median"] = 250
    inf_row_data["response_tokens_max"] = 250
    inf_row_data["tokens_per_useful_result"] = 25.0
    for trial in inf_row_data["trials"]:
        trial["response_tokens"] = 250
    inflated = WorkloadBaseline.model_validate(inflated_payload)
    inf_cmp = compare_workloads(
        base,
        inflated,
        enforce_budgets=True,
        plan=replace(comparison_plan, default_budget=WorkloadBudget(max_growth_percent=10.0)),
    )
    assert inf_cmp["passed"] is False
    inf_row = inf_cmp["scenarios"][0]["results"][0]
    assert inf_row["current_correct"] is True
    assert inf_row["budget_passed"] is False
    assert inf_row["failure_reasons"] == ["budget"]
    assert inf_row["budget_violations"] == ["max_growth_percent"]

    # Cheaper but incorrect must still fail with correctness reason.
    broken_payload = _baseline_payload(server_version="2.0.0", passed=False)
    broken_row = broken_payload["scenarios"][0]["results"][0]
    broken_row["response_tokens"] = 150
    broken_row["response_tokens_min"] = 150
    broken_row["response_tokens_median"] = 150
    broken_row["response_tokens_max"] = 150
    broken_row["tokens_per_useful_result"] = None
    broken_row["correct"] = False
    broken_row["errors"] = ["duplicates"]
    broken_row["failure_reasons"] = ["correctness"]
    broken_row["passed"] = False
    for trial in broken_row["trials"]:
        trial.update(response_tokens=150, errors=broken_row["errors"])
    broken = WorkloadBaseline.model_validate(broken_payload)
    brk_cmp = compare_workloads(
        base,
        broken,
        enforce_budgets=True,
        plan=replace(comparison_plan, default_budget=WorkloadBudget(max_growth_percent=10.0)),
    )
    assert brk_cmp["passed"] is False
    row = brk_cmp["scenarios"][0]["results"][0]
    assert row["delta_tokens"] == -50
    assert row["budget_passed"] is True
    assert row["current_correct"] is False
    assert row["failure_reasons"] == ["correctness"]


def test_fixture_manifest_blocks_absolute_traversal_and_symlink_escape(tmp_path: Path) -> None:
    outside = tmp_path / "outside.json"
    outside.write_text('{"secret": true}', encoding="utf-8")
    subdir = tmp_path / "cfg"
    subdir.mkdir()
    symlink = subdir / "link.json"
    symlink.symlink_to(outside)

    for bad_ref in (str(outside), "../outside.json", "link.json", "manifest\n.json"):
        cfg = subdir / "workload.toml"
        cfg.write_text(
            VALID_SUITE.replace(
                'fixture_id = "fix-v1"',
                f'fixture_id = "fix-v1"\nfixture_manifest = {json.dumps(bad_ref)}',
            ),
            encoding="utf-8",
        )
        with pytest.raises(InspectionError) as err:
            load_suite_config(cfg)
        assert err.value.code == "config"
        assert "outside" not in str(err.value)


def test_oversized_suite_toml_and_unsafe_sizes_rejected(tmp_path: Path) -> None:
    huge = tmp_path / "huge.toml"
    huge.write_bytes(b"#" * (1024 * 1024 + 16))
    with pytest.raises(InspectionError, match="1 MiB") as err:
        load_suite_config(huge)
    assert err.value.code == "config"

    huge_size = tmp_path / "huge_size.toml"
    huge_size.write_text(
        VALID_SUITE.replace("sizes = [1, 10]", f"sizes = [1, {2**53}]"), encoding="utf-8"
    )
    with pytest.raises(InspectionError) as size_err:
        load_suite_config(huge_size)
    assert size_err.value.code == "config"


@pytest.mark.parametrize(
    ("field", "bad_value"),
    [
        ("server_version", "\x1b[31mPWNED"),
        ("server_version", "1.0\n::error::injected"),
        ("server_name", "\u202e1.0"),
        ("encoding", "##[error]pwn"),
    ],
)
def test_workload_baseline_rejects_terminal_escapes_and_ci_markers(
    tmp_path: Path, field: str, bad_value: str
) -> None:
    target = tmp_path / "evil.json"
    target.write_text(json.dumps(_baseline_payload(**{field: bad_value})), encoding="utf-8")
    with pytest.raises(InspectionError) as err:
        read_workload_baseline(target)
    assert err.value.code == "baseline"

    evil_errors = _baseline_payload()
    evil_errors["scenarios"][0]["results"][0]["errors"] = ["\x1b]52;c;abc\x07"]
    target.write_text(json.dumps(evil_errors), encoding="utf-8")
    with pytest.raises(InspectionError) as err2:
        read_workload_baseline(target)
    assert err2.value.code == "baseline"


def test_suite_csv_neutralizes_spreadsheet_formula_prefixes() -> None:
    payload = _baseline_payload(server_version="=cmd|' /C calc'!A0")
    payload["scenarios"][0]["tool"] = "@SUM(1+1)"
    csv_text = render_suite_csv(payload)
    assert "'=cmd|' /C calc'!A0" in csv_text
    assert "'@SUM(1+1)" in csv_text
