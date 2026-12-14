"""Unit tests for generalized workload config, statistics, baselines, and compatibility."""

import json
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
    compare_workloads,
    load_suite_config,
    nearest_rank_percentile,
    read_workload_baseline,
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
                "extract_fingerprint": fp,
                "assert_fingerprint": fp,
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
        "timing": {"clock": "time.perf_counter_ns", "startup_ms": 10.0},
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

    v2 = tmp_path / "v2.json"
    v2.write_text(json.dumps({**payload, "benchmark_version": 2}), encoding="utf-8")
    with pytest.raises(InspectionError) as v2_err:
        read_workload_baseline(v2)
    assert v2_err.value.code == "incompatible"


def test_cross_revision_comparison_allows_version_change_and_rejects_incompatibilities() -> None:
    base = WorkloadBaseline.model_validate(_baseline_payload())
    upgraded = WorkloadBaseline.model_validate(
        _baseline_payload(server_version="2.0.0", revision="rev-2", timing={"startup_ms": 999.0})
    )
    diff = compare_workloads(
        base,
        upgraded,
        default_budget=WorkloadBudget(max_growth_tokens=0, max_growth_percent=0.0),
        enforce_budgets=True,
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


def test_comparison_distinguishes_budget_and_correctness_regressions() -> None:
    base = WorkloadBaseline.model_validate(_baseline_payload())

    inflated_payload = _baseline_payload(server_version="2.0.0")
    inflated_payload["scenarios"][0]["results"][0]["response_tokens"] = 250
    inflated_payload["scenarios"][0]["results"][0]["tokens_per_useful_result"] = 25.0
    inflated = WorkloadBaseline.model_validate(inflated_payload)
    inf_cmp = compare_workloads(
        base,
        inflated,
        default_budget=WorkloadBudget(max_growth_percent=10.0),
        enforce_budgets=True,
    )
    assert inf_cmp["passed"] is False
    inf_row = inf_cmp["scenarios"][0]["results"][0]
    assert inf_row["current_correct"] is True
    assert inf_row["budget_passed"] is False
    assert inf_row["failure_reasons"] == ["budget"]
    assert inf_row["budget_violations"] == ["max_growth_percent"]

    # Cheaper but incorrect must still fail with correctness reason.
    broken_payload = _baseline_payload(server_version="2.0.0")
    broken_row = broken_payload["scenarios"][0]["results"][0]
    broken_row["response_tokens"] = 150
    broken_row["tokens_per_useful_result"] = None
    broken_row["correct"] = False
    broken_row["errors"] = ["count", "ids_or_order"]
    broken = WorkloadBaseline.model_validate(broken_payload)
    brk_cmp = compare_workloads(
        base,
        broken,
        default_budget=WorkloadBudget(max_growth_percent=10.0),
        enforce_budgets=True,
    )
    assert brk_cmp["passed"] is False
    row = brk_cmp["scenarios"][0]["results"][0]
    assert row["delta_tokens"] == -50
    assert row["budget_passed"] is True
    assert row["current_correct"] is False
    assert row["failure_reasons"] == ["correctness"]
