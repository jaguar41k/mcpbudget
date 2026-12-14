"""Deterministic regression tests from Astra audit evidence (C1-C4, C11-C13, views/mutation).

All tests run locally without Docker or external network access.
"""

from __future__ import annotations

import copy
import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from mcp.types import CallToolResult, TextContent
from pydantic import ValidationError

from mcpbudget import assertions as a
from mcpbudget import suite as s
from mcpbudget.config import TokenizerConfig
from mcpbudget.inspection import canonical_json
from mcpbudget.models import InspectionError
from mcpbudget.tokenizers import Tiktoken


def _valid_timing(
    scenario_name: str = "basic", size: int = 10, sample_count: int = 3
) -> dict[str, Any]:
    samples = [1.0] * sample_count
    stat = {
        "sample_count": sample_count,
        "min": 1.0,
        "p50": 1.0,
        "p95": 1.0,
        "max": 1.0,
        "samples": samples,
    }
    return {
        "clock": "time.perf_counter_ns",
        "percentile_method": "nearest_rank",
        "note": s.TIMING_METHOD_NOTE,
        "startup_ms": 5.0,
        "discovery_ms": 2.0,
        "scenarios": {
            scenario_name: {
                str(size): {
                    "sample_count": sample_count,
                    "round_trip_ms": dict(stat),
                    "tokenization_ms": dict(stat),
                }
            }
        },
    }


def _valid_baseline(**overrides: Any) -> dict[str, Any]:
    fp = "a" * 64
    payload: dict[str, Any] = {
        "benchmark_version": s.BENCHMARK_VERSION,
        "synthetic": True,
        "server_id": "demo-suite",
        "server_name": "demo-server",
        "server_version": "1.0.0",
        "revision": "rev-1",
        "transport": "stdio",
        "protocol_version": "2026-07-28",
        "sdk_version": "2.3.0",
        "mcpbudget_version": "0.1.0",
        "tokenizer": "tiktoken/0.14.0",
        "encoding": "o200k_base",
        "serialization": s.SERIALIZATION_ID,
        "measurement": s.MEASUREMENT_ID,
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
        "timing": _valid_timing(),
    }
    payload.update(overrides)
    return payload


# --- C2: Recursive type-aware assertions & keyed comparison safety (probes.py) ---


def test_c2_exact_records_rejects_bool_as_int_and_float_as_int() -> None:
    spec = a.AssertionSpec(exact_records=[{"id": "x", "v": 1}])
    bool_outcome = a.evaluate_assertions([{"id": "x", "v": True}], spec)
    assert bool_outcome.correct is False
    assert "exact_records" in bool_outcome.errors
    assert bool_outcome.valid_record_count == 0

    float_outcome = a.evaluate_assertions([{"id": "x", "v": 1.0}], spec)
    assert float_outcome.correct is False
    assert "exact_records" in float_outcome.errors
    assert float_outcome.valid_record_count == 0

    false_zero_spec = a.AssertionSpec(exact_records=[{"id": "x", "v": 0}])
    false_outcome = a.evaluate_assertions([{"id": "x", "v": False}], false_zero_spec)
    assert false_outcome.correct is False
    assert "exact_records" in false_outcome.errors


def test_c2_nested_arrays_and_objects_type_aware_comparison() -> None:
    spec = a.AssertionSpec(
        exact_records=[
            {
                "id": "x",
                "tags": [1, "a", {"flag": 0}],
                "meta": {"count": 1, "nested": [True, None]},
            }
        ]
    )
    exact_match = a.evaluate_assertions(
        [
            {
                "id": "x",
                "tags": [1, "a", {"flag": 0}],
                "meta": {"count": 1, "nested": [True, None]},
            }
        ],
        spec,
    )
    assert exact_match.correct is True
    assert exact_match.valid_record_count == 1

    # Nested bool vs int must fail recursively.
    nested_bool_mismatch = a.evaluate_assertions(
        [
            {
                "id": "x",
                "tags": [True, "a", {"flag": 0}],
                "meta": {"count": 1, "nested": [True, None]},
            }
        ],
        spec,
    )
    assert nested_bool_mismatch.correct is False
    assert "exact_records" in nested_bool_mismatch.errors

    nested_dict_mismatch = a.evaluate_assertions(
        [
            {
                "id": "x",
                "tags": [1, "a", {"flag": False}],
                "meta": {"count": 1, "nested": [True, None]},
            }
        ],
        spec,
    )
    assert nested_dict_mismatch.correct is False
    assert "exact_records" in nested_dict_mismatch.errors

    # Missing field vs explicit None must fail.
    null_spec = a.AssertionSpec(exact_records=[{"id": "x", "opt": None}])
    assert a.evaluate_assertions([{"id": "x"}], null_spec).correct is False
    assert a.evaluate_assertions([{"id": "x", "opt": None}], null_spec).correct is True


def test_c2_unordered_exact_records_rejects_missing_or_duplicate_expected_ids() -> None:
    with pytest.raises((ValidationError, InspectionError)):
        a.AssertionSpec(ordered=False, exact_records=[{"v": 2}])

    with pytest.raises((ValidationError, InspectionError)):
        a.AssertionSpec(
            ordered=False,
            exact_records=[{"id": "dup", "v": 1}, {"id": "dup", "v": 2}],
        )


def test_c2_unique_ids_rejects_records_missing_identifiers() -> None:
    outcome = a.evaluate_assertions([{}, {}], a.AssertionSpec(unique_ids=True))
    assert outcome.correct is False
    assert outcome.errors


def test_c2_identifier_normalization_and_unicode_semantics() -> None:
    # Exact integer ID canonicalizes to base-10 string; bool is not a valid ID.
    assert a.evaluate_assertions([{"id": 1}], a.AssertionSpec(expected_ids=["1"])).correct is True
    assert (
        a.evaluate_assertions([{"id": True}], a.AssertionSpec(expected_ids=["1"])).correct is False
    )
    # 1 and "1" collide after canonicalization under unique_ids=True.
    collision = a.evaluate_assertions([{"id": 1}, {"id": "1"}], a.AssertionSpec(unique_ids=True))
    assert collision.correct is False
    assert "duplicates" in collision.errors
    # Exact Unicode code points without implicit NFC/NFD normalization.
    nfd = a.evaluate_assertions([{"id": "e\u0301"}], a.AssertionSpec(expected_ids=["\u00e9"]))
    assert nfd.correct is False


# --- C3: Manifest strict validation & nested values (probes.py) ---


def test_c3_bad_manifest_entry_rejected_not_ignored() -> None:
    with pytest.raises(InspectionError) as err:
        a.evaluate_assertions(
            [],
            a.AssertionSpec(),
            manifest_entry={"expected_ids": [1], "expected_count": "1"},
        )
    assert err.value.code == "config"


def test_c3_load_suite_config_rejects_malformed_manifest_before_execution(tmp_path: Path) -> None:
    manifest = {"scenarios": {"s": {"1": {"expected_count": "1", "expected_ids": [123]}}}}
    (tmp_path / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    cfg = tmp_path / "workload.toml"
    cfg.write_text(
        """version = 1
server_id = "bad-manifest"
[server]
transport = "stdio"
command = "python"
args = ["unused.py"]
[workload]
fixture_id = "f1"
fixture_manifest = "manifest.json"
allowed_tools = ["t"]
[[scenarios]]
name = "sc"
tool = "t"
sizes = [1]
[scenarios.extract]
adapter = "text_lines"
[scenarios.assert]
manifest_key = "s"
""",
        encoding="utf-8",
    )
    with pytest.raises(InspectionError) as err:
        s.load_suite_config(cfg)
    assert err.value.code == "config"


def test_c3_unordered_manifest_missing_id_rejected_at_load_time(tmp_path: Path) -> None:
    manifest = {"scenarios": {"s": {"1": {"exact_records": [{"v": 2}]}}}}
    (tmp_path / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    cfg = tmp_path / "workload.toml"
    cfg.write_text(
        """version = 1
server_id = "bad-manifest"
[server]
transport = "stdio"
command = "python"
args = ["unused.py"]
[workload]
fixture_id = "f1"
fixture_manifest = "manifest.json"
allowed_tools = ["t"]
[[scenarios]]
name = "sc"
tool = "t"
sizes = [1]
[scenarios.extract]
adapter = "text_json"
[scenarios.assert]
ordered = false
manifest_key = "s"
""",
        encoding="utf-8",
    )
    with pytest.raises(InspectionError) as err:
        s.load_suite_config(cfg)
    assert err.value.code == "config"


# --- C4 & C11: Artifact invariants & CSV / timing validation (artifacts.py, probes.py) ---


def test_c4_rejects_empty_results_missing_rows_duplicate_sizes_and_duplicate_scenarios(
    tmp_path: Path,
) -> None:
    base = _valid_baseline()

    # Empty results when sizes=[10]
    empty = copy.deepcopy(base)
    empty["scenarios"][0]["results"] = []
    p = tmp_path / "empty.json"
    p.write_text(json.dumps(empty), encoding="utf-8")
    with pytest.raises(InspectionError) as err:
        s.read_workload_baseline(p)
    assert err.value.code == "baseline"

    # Missing row (sizes=[1, 10] but only 1 result)
    missing_row = copy.deepcopy(base)
    missing_row["scenarios"][0]["sizes"] = [1, 10]
    p.write_text(json.dumps(missing_row), encoding="utf-8")
    with pytest.raises(InspectionError) as err:
        s.read_workload_baseline(p)
    assert err.value.code == "baseline"

    # Duplicate scenario names
    dup_sc = copy.deepcopy(base)
    dup_sc["scenarios"].append(copy.deepcopy(base["scenarios"][0]))
    p.write_text(json.dumps(dup_sc), encoding="utf-8")
    with pytest.raises(InspectionError) as err:
        s.read_workload_baseline(p)
    assert err.value.code == "baseline"

    # Unexpected size in results
    wrong_sz = copy.deepcopy(base)
    wrong_sz["scenarios"][0]["results"][0]["size"] = 99
    p.write_text(json.dumps(wrong_sz), encoding="utf-8")
    with pytest.raises(InspectionError) as err:
        s.read_workload_baseline(p)
    assert err.value.code == "baseline"

    # Inconsistent correct/errors and passed flags
    bad_flags = copy.deepcopy(base)
    bad_flags["scenarios"][0]["results"][0]["correct"] = False
    bad_flags["scenarios"][0]["results"][0]["passed"] = True
    p.write_text(json.dumps(bad_flags), encoding="utf-8")
    with pytest.raises(InspectionError) as err:
        s.read_workload_baseline(p)
    assert err.value.code == "baseline"

    # Malformed timing string ("=1+1")
    bad_timing = copy.deepcopy(base)
    bad_timing["timing"]["scenarios"]["basic"]["10"]["round_trip_ms"]["p50"] = "=1+1"
    p.write_text(json.dumps(bad_timing), encoding="utf-8")
    with pytest.raises(InspectionError) as err:
        s.read_workload_baseline(p)
    assert err.value.code == "baseline"


def test_c11_csv_neutralizes_leading_whitespace_formulas_and_rejects_bad_timing() -> None:
    assert s._safe_csv_text("=1") == "'=1"
    assert s._safe_csv_text(" =1") == "' =1"
    assert s._safe_csv_text("  +SUM(A1)") == "'  +SUM(A1)"
    assert s._safe_csv_text("\t-1") == "'\t-1"
    assert s._safe_csv_text("\n@cmd") == "'\n@cmd"

    bad = _valid_baseline()
    bad["timing"]["scenarios"]["basic"]["10"]["round_trip_ms"]["p50"] = "=1+1"
    with pytest.raises(InspectionError) as err:
        s.render_suite_csv(bad)
    assert err.value.code == "baseline"


# --- C13: Unrounded budget evaluation & ordered exact_records valid_record_count ---


def test_c13_budget_evaluates_unrounded_tokens_per_useful_result(
    comparison_plan: s.WorkloadExecutionPlan,
) -> None:
    # 1001 / 1000 = 1.001 > 1.0, even though round(1.001, 2) == 1.00!
    base = _valid_baseline()
    cur = _valid_baseline(server_version="2.0.0")
    cur_row = cur["scenarios"][0]["results"][0]
    cur_row["response_bytes"] = 8000
    for trial in cur_row["trials"]:
        trial.update(
            response_tokens=1001,
            response_bytes=8000,
            returned_record_count=1000,
            valid_record_count=1000,
        )
    cur_row["response_tokens"] = 1001
    cur_row["response_tokens_min"] = 1001
    cur_row["response_tokens_median"] = 1001
    cur_row["response_tokens_max"] = 1001
    cur_row["returned_record_count"] = 1000
    cur_row["valid_record_count"] = 1000
    cur_row["tokens_per_useful_result"] = round(1001 / 1000, 2)  # 1.0

    cmp = s.compare_workloads(
        s.WorkloadBaseline.model_validate(base),
        s.WorkloadBaseline.model_validate(cur),
        enforce_budgets=True,
        plan=replace(
            comparison_plan, default_budget=s.WorkloadBudget(max_tokens_per_useful_result=1.0)
        ),
    )
    assert cmp["passed"] is False
    row = cmp["scenarios"][0]["results"][0]
    assert "max_tokens_per_useful_result" in row["budget_violations"]


def test_c13_ordered_exact_records_mismatch_reduces_valid_record_count() -> None:
    outcome = a.evaluate_assertions(
        [{"id": "x", "v": 2}, {"id": "y", "v": 1}],
        a.AssertionSpec(
            ordered=True,
            exact_records=[{"id": "x", "v": 1}, {"id": "y", "v": 1}],
        ),
    )
    assert outcome.correct is False
    assert "exact_records" in outcome.errors
    assert outcome.valid_record_count == 1


# --- Independent measurement cross-check (small.py / views.py parity without Docker) ---


def test_views_and_small_independent_measurement_matches_suite_measure() -> None:
    tok = Tiktoken(TokenizerConfig(encoding="o200k_base"))
    graph_obj = {
        "entities": [
            {"name": "service-001", "entityType": "service", "observations": ["obs-1", "obs-2"]},
            {"name": "service-002", "entityType": "component", "observations": ["obs-3"]},
        ],
        "relations": [
            {"from": "service-001", "to": "service-002", "relationType": "depends_on"},
        ],
    }
    pretty_text = json.dumps(graph_obj, indent=2)
    res = CallToolResult(
        content=[TextContent(type="text", text=pretty_text)],
        structured_content=graph_obj,
    )
    metrics, records, errs = s._measure_call_result(
        res, 1024 * 1024, tok, a.ExtractConfig(adapter="structured_json", path=["entities"])
    )
    assert not errs
    assert len(records) == 2

    # Independent measurement reproducing small.py / views.py logic.
    full_dump = res.model_dump(mode="json", by_alias=True, exclude_unset=True)
    full_dump.pop("_meta", None)
    assert metrics["response_tokens"] == tok.count(canonical_json(full_dump))
    assert metrics["structured_tokens"] == tok.count(canonical_json(graph_obj))
    assert metrics["text_tokens"] == tok.count(pretty_text)
    assert metrics["response_tokens"] > metrics["text_tokens"] > metrics["structured_tokens"]


# --- Additional C2, C3, C4, C11, and Graph Mutation / Channel Parity coverage ---


def test_c2_empty_responses_ordering_and_duplicate_or_missing_actual_ids() -> None:
    # Empty response against non-empty expected_ids or exact_records must fail.
    assert a.evaluate_assertions([], a.AssertionSpec(expected_ids=["a"])).correct is False
    assert (
        a.evaluate_assertions(
            [], a.AssertionSpec(ordered=False, exact_records=[{"id": "a"}])
        ).correct
        is False
    )
    # Wrong ordering when ordered=True fails; succeeds when ordered=False.
    rows = [{"id": "b", "v": 2}, {"id": "a", "v": 1}]
    assert (
        a.evaluate_assertions(rows, a.AssertionSpec(ordered=True, expected_ids=["a", "b"])).correct
        is False
    )
    assert (
        a.evaluate_assertions(rows, a.AssertionSpec(ordered=False, expected_ids=["a", "b"])).correct
        is True
    )
    # Missing actual ID on unordered exact_records must fail.
    unordered = a.AssertionSpec(ordered=False, exact_records=[{"id": "a", "v": 1}])
    assert a.evaluate_assertions([{"v": 1}], unordered).correct is False
    # Duplicate actual ID must fail.
    assert (
        a.evaluate_assertions([{"id": "a", "v": 1}, {"id": "a", "v": 1}], unordered).correct
        is False
    )
    # Signed zero distinction for floats.
    assert (
        a.evaluate_assertions(
            [{"id": "z", "v": -0.0}], a.AssertionSpec(exact_records=[{"id": "z", "v": 0.0}])
        ).correct
        is False
    )


def test_c4_additional_invariants_bool_int_sample_count_step_and_passed(tmp_path: Path) -> None:
    base = _valid_baseline()

    # Bool as integer count must be rejected.
    bool_count = copy.deepcopy(base)
    bool_count["scenarios"][0]["results"][0]["sample_count"] = True
    p = tmp_path / "bool_count.json"
    p.write_text(json.dumps(bool_count), encoding="utf-8")
    with pytest.raises(InspectionError) as err:
        s.read_workload_baseline(p)
    assert err.value.code == "baseline"

    # Zero sample_count rejected.
    zero_samples = copy.deepcopy(base)
    zero_samples["scenarios"][0]["results"][0]["sample_count"] = 0
    p.write_text(json.dumps(zero_samples), encoding="utf-8")
    with pytest.raises(InspectionError) as err:
        s.read_workload_baseline(p)
    assert err.value.code == "baseline"

    # Mismatched top-level passed vs row passed rejected.
    bad_top = copy.deepcopy(base)
    bad_top["passed"] = False
    p.write_text(json.dumps(bad_top), encoding="utf-8")
    with pytest.raises(InspectionError) as err:
        s.read_workload_baseline(p)
    assert err.value.code == "baseline"

    # Duplicate sizes inside scenario.sizes rejected.
    dup_sizes = copy.deepcopy(base)
    dup_sizes["scenarios"][0]["sizes"] = [10, 10]
    dup_sizes["scenarios"][0]["results"].append(
        copy.deepcopy(dup_sizes["scenarios"][0]["results"][0])
    )
    p.write_text(json.dumps(dup_sizes), encoding="utf-8")
    with pytest.raises(InspectionError) as err:
        s.read_workload_baseline(p)
    assert err.value.code == "baseline"

    # Negative timing value rejected.
    neg_timing = copy.deepcopy(base)
    neg_timing["timing"]["scenarios"]["basic"]["10"]["round_trip_ms"]["p50"] = -0.5
    p.write_text(json.dumps(neg_timing), encoding="utf-8")
    with pytest.raises(InspectionError) as err:
        s.read_workload_baseline(p)
    assert err.value.code == "baseline"

    # Inconsistent content_stable_across_trials=False with deterministic_across_trials=True.
    bad_det = copy.deepcopy(base)
    bad_det["scenarios"][0]["results"][0]["size_stable_across_trials"] = True
    bad_det["scenarios"][0]["results"][0]["content_stable_across_trials"] = False
    bad_det["scenarios"][0]["results"][0]["deterministic_across_trials"] = True
    p.write_text(json.dumps(bad_det), encoding="utf-8")
    with pytest.raises(InspectionError) as err:
        s.read_workload_baseline(p)
    assert err.value.code == "baseline"


def test_graph_mutations_entities_relations_and_opt_in_channel_parity() -> None:
    """Synthetic mutation.py regression covering entities, relations, and channel divergence."""
    expected_entities = [
        {"name": "service-001", "entityType": "service", "observations": ["obs-a", "owner-1"]},
        {"name": "service-002", "entityType": "component", "observations": ["obs-b", "owner-2"]},
    ]
    expected_relations = [
        {"from": "service-001", "to": "service-002", "relationType": "depends_on"},
    ]
    entity_extract = a.ExtractConfig(adapter="structured_json", path=["entities"])
    entity_spec = a.AssertionSpec(
        expected_count=2,
        id_field="name",
        unique_ids=True,
        ordered=True,
        required_fields=["name", "entityType", "observations"],
        expected_ids=["service-001", "service-002"],
        exact_records=expected_entities,
    )
    relation_extract = a.ExtractConfig(adapter="structured_json", path=["relations"])
    relation_spec = a.AssertionSpec(
        expected_count=1,
        unique_ids=False,
        ordered=True,
        required_fields=["from", "to", "relationType"],
        exact_records=expected_relations,
    )

    def _eval(payload: dict[str, Any], text: str, *, require_parity: bool = True) -> list[str]:
        res = CallToolResult(
            content=[TextContent(type="text", text=text)],
            structured_content=payload,
        )
        e_rows, e_errs = a.extract_records(res, entity_extract)
        e_out = a.evaluate_assertions(e_rows, entity_spec, extract_errors=e_errs)
        r_rows, r_errs = a.extract_records(res, relation_extract)
        r_out = a.evaluate_assertions(r_rows, relation_spec, extract_errors=r_errs)
        ch_errs = a.check_text_structured_json_equivalence(res) if require_parity else []
        return [
            *e_out.errors,
            *(f"check:relations:{err}" for err in r_out.errors),
            *ch_errs,
        ]

    base_obj: dict[str, list[dict[str, Any]]] = {
        "entities": copy.deepcopy(expected_entities),
        "relations": copy.deepcopy(expected_relations),
    }
    assert _eval(base_obj, json.dumps(base_obj)) == []

    # 1. Deleted relations must fail.
    no_rel = copy.deepcopy(base_obj)
    no_rel["relations"] = []
    errs = _eval(no_rel, json.dumps(no_rel))
    assert "check:relations:count" in errs and "check:relations:exact_records" in errs

    # 2. Changed relation endpoint must fail.
    bad_ep = copy.deepcopy(base_obj)
    bad_ep["relations"][0]["to"] = "service-999"
    assert "check:relations:exact_records" in _eval(bad_ep, json.dumps(bad_ep))

    # 3. Changed relationType must fail.
    bad_type = copy.deepcopy(base_obj)
    bad_type["relations"][0]["relationType"] = "owns"
    assert "check:relations:exact_records" in _eval(bad_type, json.dumps(bad_type))

    # 4. Corrupted observation must fail and reduce valid_record_count.
    bad_obs = copy.deepcopy(base_obj)
    bad_obs["entities"][0]["observations"][1] = "wrong-owner"
    assert "exact_records" in _eval(bad_obs, json.dumps(bad_obs))
    obs_outcome = a.evaluate_assertions(bad_obs["entities"], entity_spec)
    assert obs_outcome.valid_record_count == 1

    # 5. Missing entity must fail.
    no_ent = copy.deepcopy(base_obj)
    no_ent["entities"].pop()
    ent_errs = _eval(no_ent, json.dumps(no_ent))
    assert {"count", "ids_or_order", "exact_records"} <= set(ent_errs)

    # 6. Truncated/divergent text channel fails when opt-in parity is enabled,
    #    and is NOT forced when require_parity=False (intentional human summary text).
    assert "channel:text_invalid_json" in _eval(base_obj, "{", require_parity=True)
    divergent_text = json.dumps({"entities": [], "relations": []})
    assert "channel:text_structured_divergence" in _eval(
        base_obj, divergent_text, require_parity=True
    )
    assert _eval(base_obj, "Human summary: 2 entities, 1 relation", require_parity=False) == []
