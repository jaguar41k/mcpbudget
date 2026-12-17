from dataclasses import FrozenInstanceError, replace
from typing import Any

import anyio
import pytest

from mcpbudget import assertions, suite
from mcpbudget.config import StdioServer
from mcpbudget.models import InspectionError


def source() -> dict[str, Any]:
    return {
        "version": 1,
        "server": {"transport": "stdio", "command": "unused", "args": ["original"]},
        "workload": {"fixture_id": "sample", "allowed_tools": ["fetch"]},
        "scenarios": [
            {
                "name": "sample",
                "tool": "fetch",
                "sizes": [1],
                "arguments": {"query": {"items": ["original"]}},
                "extract": {"adapter": "structured_json", "path": ["rows"]},
                "assert": {"manifest_key": "selected"},
            },
        ],
    }


def test_plan_detaches_all_mutable_input_and_materialized_values() -> None:
    raw = source()
    cfg = suite.WorkloadSuiteConfig.model_validate(raw)
    entry: dict[str, Any] = {"exact_records": [{"id": "a", "metadata": {"tags": ["original"]}}]}
    manifest = {"scenarios": {"selected": {"1": entry}}}
    plan = suite.build_workload_plan(cfg, manifest, "a" * 64)
    assert plan == suite.build_workload_plan(cfg, manifest, "a" * 64)

    config_scenario = cfg.scenarios[0]
    config_scenario.arguments["query"]["items"].append("original model edited")
    config_scenario.extract.path.append("wrong")
    raw["scenarios"][0]["arguments"]["query"]["items"].append("source edited")
    entry["exact_records"][0]["metadata"]["tags"].append("manifest edited")
    cfg.workload.allowed_tools.append("extra")
    cfg.budgets.max_growth_tokens = 20

    scenario = plan.scenarios[0]
    row = scenario.size_plans[0]
    scenario.extract.path.append("materialized extractor edited")
    calls = row.materialize_calls()
    calls[0]["query"]["items"].append("materialized args edited")
    assertion = row.assertions
    assert assertion.exact_records is not None
    assertion.exact_records[0]["metadata"]["tags"].append("materialized assert edited")
    args = plan.connection.thaw()
    assert isinstance(args, StdioServer)
    args.args.append("materialized connection edited")

    assert scenario.extract.path == ["rows"]
    assert row.materialize_calls() == ({"query": {"items": ["original"]}},)
    assert row.assertions.exact_records == [{"id": "a", "metadata": {"tags": ["original"]}}]
    assert plan.connection.thaw() == StdioServer(
        transport="stdio", command="unused", args=["original"]
    )
    assert plan.allowed_tools == ("fetch",)
    assert plan.default_budget.max_growth_tokens is None
    with pytest.raises(FrozenInstanceError):
        row.call_count = 2  # type: ignore[misc]
    assert plan != replace(plan, repetitions=4)


@pytest.mark.parametrize(("cap", "rejected"), [(6, False), (5, True)])
def test_budget_counts_warmup_and_all_sizes(cap: int, rejected: bool) -> None:
    raw = source()
    raw["workload"].update(repetitions=2, warmup_runs=1, max_total_calls=cap)
    raw["scenarios"][0]["sizes"] = [1, 2]
    raw["scenarios"][0]["size_arg"] = "limit"
    raw["scenarios"][0]["assert"] = {"count_equals_size": True}
    plan = suite.build_workload_plan(suite.WorkloadSuiteConfig.model_validate(raw), None, "a" * 64)
    assert plan.pages == 2
    assert plan.total_calls == 6
    issues = suite.blocking_plan_issues(plan, strict=False)
    assert bool(issues) is rejected
    if rejected:
        assert issues[0].code == "workload.call_budget_exceeded"


def test_execution_deadline_uses_monotonic_boundary(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(anyio, "current_time", lambda: 5.0)
    suite._check_execution_deadline(5.1)
    with pytest.raises(InspectionError) as caught:
        suite._check_execution_deadline(5.0)
    assert caught.value.code == "duration_budget"


def test_page_partition_not_just_total() -> None:
    records = [{"id": str(index)} for index in range(4)]
    guarded = assertions.AssertionSpec(expected_count=4, expected_page_counts=[2, 2])
    dynamic = assertions.AssertionSpec(expected_count=4)
    assert assertions.evaluate_assertions(records, guarded).correct
    assert assertions.evaluate_cross_page([records[:2], records[2:]], guarded) == []
    assert assertions.evaluate_cross_page([records, []], guarded) == ["page_counts"]
    assert assertions.evaluate_cross_page([records, []], dynamic) == []


@pytest.mark.parametrize(
    ("spec", "issue"),
    [
        ({"expected_count": 1, "expected_page_counts": [1, 1]}, "assertions.invalid_contract"),
        ({"expected_page_counts": [1]}, "assertions.page_count_length"),
    ],
)
def test_page_plan_conflicts(spec: dict[str, Any], issue: str) -> None:
    raw = source()
    raw["scenarios"][0]["pages"] = [{"page": 1}, {"page": 2}]
    raw["scenarios"][0]["assert"] = spec
    with pytest.raises(suite.PlanRejected) as caught:
        suite.build_workload_plan(suite.WorkloadSuiteConfig.model_validate(raw), None, "a" * 64)
    assert caught.value.issue.code == issue


def test_manifest_page_assertion_is_a_real_evidence_contract() -> None:
    cfg = suite.WorkloadSuiteConfig.model_validate(
        {
            **source(),
            "scenarios": [{**source()["scenarios"][0], "pages": [{"page": 1}, {"page": 2}]}],
        }
    )
    split = {"scenarios": {"selected": {"1": {"expected_page_counts": [0, 0]}}}}
    loose = {"scenarios": {"selected": {"1": {"expected_count": 0}}}}
    active = suite.build_workload_plan(cfg, split, "a" * 64)
    old = suite.build_workload_plan(cfg, loose, "a" * 64)
    assert active.scenarios[0].assert_fingerprint != old.scenarios[0].assert_fingerprint
    assert not active.issues
    compiled = active.scenarios[0].size_plans[0].assertions
    assert compiled.expected_count == 0
    assert compiled.expected_page_counts == [0, 0]


def test_maximum_workload_plan_counts_without_unrolling_repeats() -> None:
    raw = source()
    raw["workload"].update(repetitions=50, warmup_runs=10)
    exemplar = {
        **raw["scenarios"][0],
        "size_arg": "limit",
        "sizes": list(range(1, 21)),
        "pages": [{"cursor": page} for page in range(50)],
        "assert": {"count_equals_size": True},
    }
    raw["scenarios"] = [{**exemplar, "name": f"case-{index}"} for index in range(50)]
    plan = suite.build_workload_plan(suite.WorkloadSuiteConfig.model_validate(raw), None, "a" * 64)
    assert plan.pages == 50_000
    assert plan.total_calls == 3_000_000
    assert len(plan.scenarios) == 50
    assert all(len(scenario.size_plans) == 20 for scenario in plan.scenarios)
    assert [issue.code for issue in suite.blocking_plan_issues(plan, strict=True)] == [
        "workload.large_call_count"
    ]
    assert not suite.blocking_plan_issues(plan, strict=False)
