from dataclasses import FrozenInstanceError, replace
from typing import Any

import pytest

from mcpbudget import suite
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
    entry = {"exact_records": [{"id": "a", "metadata": {"tags": ["original"]}}]}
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
    assert isinstance(args, suite.StdioServer)
    args.args.append("materialized connection edited")

    assert scenario.extract.path == ["rows"]
    assert row.materialize_calls() == ({"query": {"items": ["original"]}},)
    assert row.assertions.exact_records == [{"id": "a", "metadata": {"tags": ["original"]}}]
    assert plan.connection.thaw() == suite.StdioServer(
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
    monkeypatch.setattr(suite.anyio, "current_time", lambda: 5.0)
    suite._check_execution_deadline(5.1)
    with pytest.raises(InspectionError) as caught:
        suite._check_execution_deadline(5.0)
    assert caught.value.code == "duration_budget"
