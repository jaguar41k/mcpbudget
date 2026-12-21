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


@pytest.mark.parametrize(
    "policy",
    [
        {"unique_ids": True},
        {"unique_ids": False, "cross_page_unique": True},
        {"unique_ids": False, "expected_ids": ["a"]},
        {"unique_ids": False, "expected_total_ids": ["a"]},
        {"unique_ids": False, "ordered": False, "exact_records": [{"other": "a"}]},
    ],
)
@pytest.mark.parametrize("ordered", [True, False])
def test_shared_full_records_require_all_identifier_columns(
    policy: dict[str, Any], ordered: bool
) -> None:
    closed = assertions.AssertionSpec(
        unique_ids=False,
        ordered=ordered,
        id_field="key",
        exact_records_mode="full",
        exact_records=[{"key": "x"}],
    )
    needs_id = assertions.AssertionSpec(id_field="other", expected_count=1, **policy)
    for pair in ([closed, needs_id], [needs_id, closed]):
        specs = [assertions.compose_assertions(spec, None, 1) for spec in pair]
        with pytest.raises(InspectionError, match="Conflicting"):
            assertions.validate_shared_projection(specs)
    complete = closed.model_copy(update={"exact_records": [{"key": "x", "other": "a"}]})
    assertions.validate_shared_projection([complete, needs_id])


def test_shared_full_manifest_secondary_conflict_and_independent_paths() -> None:
    raw = source()
    scenario = raw["scenarios"][0]
    scenario["assert"] = {"expected_count": 1, "unique_ids": False}
    scenario["checks"] = [
        {
            "name": "closed",
            "extract": scenario["extract"],
            "assert": {
                "manifest_key": "selected",
                "unique_ids": False,
                "exact_records_mode": "full",
            },
        },
        {"name": "ids", "extract": scenario["extract"], "assert": {"expected_count": 1}},
    ]
    doc = {"scenarios": {"selected": {"1": {"exact_records": [{"v": 1}]}}}}
    with pytest.raises(InspectionError, match="Conflicting"):
        suite.build_workload_plan(suite.WorkloadSuiteConfig.model_validate(raw), doc, "a" * 64)
    scenario["checks"][1]["extract"] = {"adapter": "structured_json", "path": ["other"]}
    assert not suite.build_workload_plan(
        suite.WorkloadSuiteConfig.model_validate(raw), doc, "a" * 64
    ).issues


@pytest.mark.parametrize("key", ["limit_{page}", "limit_{size}"])
def test_template_keys_including_injected_size_arg(key: str) -> None:
    raw = source()
    scenario = raw["scenarios"][0]
    scenario["allow_duplicate_calls"] = True
    scenario["assert"] = {"expected_count": 1}
    cases: list[dict[str, Any]] = [
        {"size_arg": key},
        {"arguments": {key: 1}},
        {"arguments": {"a": [{key: 1}]}},
        {"pages": [{key: 1}]},
    ]
    for options in cases:
        cfg = suite.WorkloadSuiteConfig.model_validate(
            {**raw, "scenarios": [{**scenario, "arguments": {}, **options}]}
        )
        plan = suite.build_workload_plan(cfg, None, "a" * 64)
        assert [issue.code for issue in plan.issues] == ["arguments.literal_template_key"]
        assert not suite.blocking_plan_issues(plan, strict=False)
        assert suite.blocking_plan_issues(plan, strict=True)
        if "arguments" not in options:
            assert plan.scenarios[0].size_plans[0].materialize_calls() == ({key: 1},)


@pytest.mark.parametrize("ids", [[True, "b"], ["a", "a"], ["a", "missing"]])
def test_unordered_full_records_must_satisfy_other_id_column(ids: list[Any]) -> None:
    closed = assertions.AssertionSpec(
        expected_count=2,
        ordered=False,
        exact_records_mode="full",
        exact_records=[{"id": "x", "code": ids[0]}, {"id": "y", "code": ids[1]}],
    )
    other = assertions.AssertionSpec(id_field="code", expected_ids=["a", "b"], expected_count=2)
    with pytest.raises(InspectionError):
        assertions.validate_shared_projection([closed, other])
    # The source records are unordered. A valid permutation must remain legal.
    valid = closed.model_copy(
        update={"exact_records": [{"id": "x", "code": "b"}, {"id": "y", "code": "a"}]}
    )
    assertions.validate_shared_projection([valid, other])


def _full(
    field: str, rows: list[dict[str, Any]], ordered: bool = False
) -> assertions.AssertionSpec:
    return assertions.compose_assertions(
        assertions.AssertionSpec(
            id_field=field, ordered=ordered, exact_records_mode="full", exact_records=rows
        ),
        None,
        None,
    )


@pytest.mark.parametrize(
    "first,second", [(False, False), (True, False), (False, True), (True, True)]
)
@pytest.mark.parametrize("reverse", [False, True])
def test_shared_complete_rows(first: bool, second: bool, reverse: bool) -> None:
    rows = [{"id": "a", "alt": "x", "tag": 1}, {"id": "b", "alt": "y", "tag": 2}]
    one = _full("id", rows, first)
    other = _full("alt", rows[::-1] if reverse else rows, second)
    if first and second and reverse:
        with pytest.raises(InspectionError):
            assertions.validate_shared_projection([one, other])
    else:
        assertions.validate_shared_projection([one, other, _full("tag", rows[::-1])])
    crossed = [dict(rows[0], alt="y"), dict(rows[1], alt="x")]
    for pair in ([one, _full("alt", crossed, second)], [_full("alt", crossed, second), one]):
        with pytest.raises(InspectionError):
            assertions.validate_shared_projection(pair)


@pytest.mark.parametrize(
    "left,right",
    [(True, 1), (1, 1.0), (-0.0, 0.0), ("é", "e\u0301"), ([1, 2], [2, 1]), (None, "null")],
)
def test_other_key_keeps_typed_nested_values(left: Any, right: Any) -> None:
    one = _full("id", [{"id": "a", "alt": "x", "data": {"a": [left], "b": 3}}])
    same = _full("alt", [{"alt": "x", "data": {"b": 3, "a": [left]}, "id": "a"}])
    assertions.validate_shared_projection([one, same])
    changed = _full("alt", [{"alt": "x", "data": {"b": 3, "a": [right]}, "id": "a"}])
    with pytest.raises(InspectionError):
        assertions.validate_shared_projection([one, changed])


def test_full_sets_and_partial_empty_and_multiplicity() -> None:
    assertions.validate_shared_projection([_full("id", []), _full("alt", [])])
    rows = [{"id": "a", "alt": "x"}, {"id": "b", "alt": "y"}]
    partial = assertions.AssertionSpec(
        ordered=False, id_field="alt", exact_records=[{"alt": "y"}, {"alt": "x"}]
    )
    assertions.validate_shared_projection(
        [_full("id", rows), assertions.compose_assertions(partial, None, None)]
    )

    def repeated(data: list[dict[str, Any]]) -> assertions.AssertionSpec:
        return assertions.compose_assertions(
            assertions.AssertionSpec(
                unique_ids=False, exact_records_mode="full", exact_records=data
            ),
            None,
            None,
        )

    a, b = rows
    assertions.validate_shared_projection([repeated([a, a, b]), repeated([a, a, b])])
    with pytest.raises(InspectionError):
        assertions.validate_shared_projection([repeated([a, a, b]), repeated([a, b, b])])


@pytest.mark.parametrize("secondary_only", [True, False])
def test_full_associations_in_selected_manifest(secondary_only: bool) -> None:
    raw = source()
    scenario = raw["scenarios"][0]
    rows = [{"id": "a", "alt": "x"}, {"id": "b", "alt": "y"}]
    first = dict(ordered=False, id_field="id", exact_records_mode="full", exact_records=rows)
    second = dict(ordered=False, id_field="alt", exact_records_mode="full", manifest_key="selected")
    scenario["assert"] = {"expected_count": 2} if secondary_only else first
    checks = [dict(name="rhs", extract=scenario["extract"], **{"assert": second})]
    if secondary_only:
        checks.append(dict(name="lhs", extract=scenario["extract"], **{"assert": first}))
    scenario["checks"] = checks
    entry = {"exact_records": [dict(rows[0], alt="y"), dict(rows[1], alt="x")]}

    def build() -> None:
        suite.build_workload_plan(
            suite.WorkloadSuiteConfig.model_validate(raw),
            {"scenarios": {"selected": {"1": entry, "2": {"exact_records": rows}}}},
            "a" * 64,
        )

    with pytest.raises(InspectionError):
        build()
    checks[0]["extract"] = {"adapter": "structured_json", "path": ["independent"]}
    build()
    checks[0]["extract"] = scenario["extract"]
    entry["exact_records"] = rows[::-1]
    build()
