from typing import Any

import pytest
from pydantic import ValidationError

from mcpbudget.config import Budgets, Config, StdioServer, ToolBudget
from mcpbudget.models import Catalog, InspectionError
from mcpbudget.regression import Delta, compare
from mcpbudget.snapshots import Snapshot, capture

CONFIG = Config(version=1, server=StdioServer(transport="stdio", command="unused"))


class Characters:
    name = "test"
    encoding = "utf8"

    def count(self, text: str) -> int:
        return len(text)


def snapshot(**descriptions: str) -> Snapshot:
    tools: list[dict[str, Any]] = [
        {"name": key, "description": value, "inputSchema": {}}
        for key, value in descriptions.items()
    ]
    return capture(Catalog("test", tools), Characters(), CONFIG)


def test_zero_missing_and_small_baselines() -> None:
    assert Delta.between(0, 0) == Delta(0, 0, 0, None)
    assert Delta.between(0, 1) == Delta(0, 1, 1, None)
    assert Delta.between(1, 3) == Delta(1, 3, 2, 200)
    assert Delta.between(1, 0) == Delta(1, 0, -1, -100)
    assert Delta.between(None, 1) == Delta(None, 1, 1, None)
    assert Delta.between(1, None) == Delta(1, None, -1, None)


def test_empty_catalog_and_exact_absolute_boundaries() -> None:
    empty = snapshot()
    assert compare(empty, empty, Budgets(total_schema_tokens=2)).passed
    new = snapshot(search="one")
    policy = Budgets(
        total_schema_tokens=new.total_schema_tokens,
        tool_tokens=new.tools[0].tokens,
        max_growth_tokens=new.total_schema_tokens - 2,
        allow_additions=["search"],
    )
    assert compare(empty, new, policy).passed
    exceeded = Budgets(total_schema_tokens=1, tool_tokens=0, max_growth_tokens=0)
    assert [v.policy for v in compare(empty, new, exceeded).violations] == [
        "total_schema_tokens",
        "max_growth_tokens",
        "tool_tokens",
    ]
    assert compare(new, empty, Budgets(allow_removals=["search"])).passed


def test_replacement_and_growth_hidden_by_net_shrinkage() -> None:
    before = snapshot(a="x", b="y" * 100)
    after = snapshot(a="xx", c="y")
    report = compare(
        before, after, Budgets(max_growth_tokens=0, allow_additions=["other"], allow_removals=False)
    )
    assert report.catalog.delta < 0 and not report.passed
    assert [(row.name, row.status) for row in report.tools] == [
        ("a", "changed"),
        ("b", "removed"),
        ("c", "added"),
    ]
    assert [(v.tool, v.policy) for v in report.violations] == [
        ("a", "max_growth_tokens"),
        ("b", "allow_removals"),
        ("c", "allow_additions"),
    ]


def test_equal_cost_definition_changes_are_visible() -> None:
    result = compare(snapshot(a="x"), snapshot(a="y"), Budgets(max_growth_tokens=0))
    assert result.passed and result.catalog.delta == 0
    assert result.tools[0].status == "changed"


def test_percentage_gate_uses_unrounded_thresholds_and_separate_schema_measurements() -> None:
    def schemas(value: str, description: str) -> Snapshot:
        tool = {"name": "a", "description": description, "inputSchema": {"x": value}}
        return capture(Catalog("test", [tool]), Characters(), CONFIG)

    before, after = schemas("", "abc"), schemas("x", "")
    assert compare(before, after, Budgets(max_growth_percent=12.5)).passed
    result = compare(before, after, Budgets(max_growth_percent=12.499999))
    assert result.catalog.delta < 0
    assert len(result.violations) == 1
    assert result.violations[0].metric == "input_schema"
    assert result.violations[0].actual == 12.5


def test_positive_growth_from_zero_has_no_percent_and_fails_relative_cap() -> None:
    before = snapshot(a="x" * 100)
    after = capture(
        Catalog("test", [{"name": "a", "inputSchema": {}, "outputSchema": {}}]),
        Characters(),
        CONFIG,
    )
    result = compare(before, after, Budgets(max_growth_percent=1000))
    assert len(result.violations) == 1
    assert result.violations[0].metric == "output_schema"
    assert result.violations[0].actual is None


def test_partial_per_tool_override_inherits_other_fields_and_keeps_catalog_gate() -> None:
    before, after = snapshot(a="x"), snapshot(a="xx")
    policy = Budgets(
        tool_tokens=0,
        max_growth_tokens=0,
        max_growth_percent=0,
        tools={"a": ToolBudget(tool_tokens=100, max_growth_percent=100)},
    )
    assert [(v.tool, v.policy) for v in compare(before, after, policy).violations] == [
        (None, "max_growth_tokens"),
        (None, "max_growth_percent"),
        ("a", "max_growth_tokens"),
    ]


@pytest.mark.parametrize(
    "settings",
    [
        {"tool_tokens": True},
        {"total_schema_tokens": -1},
        {"max_growth_percent": float("nan")},
        {"max_growth_percent": -0.5},
        {"max_growth_tokens": "1"},
        {"allow_additions": ["a", "a"]},
        {"allow_removals": [""]},
        {"tools": {"search": {}}},
        {"typo": 123},
    ],
)
def test_bad_policy_is_rejected(settings: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        Budgets.model_validate(settings)


def test_unknown_override_or_absent_policy_cannot_silently_pass() -> None:
    base = snapshot(a="x")
    for policy in [Budgets(), Budgets(tools={"typo": ToolBudget(tool_tokens=0)})]:
        with pytest.raises(InspectionError, match="policy|override"):
            compare(base, base, policy)
