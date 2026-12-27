"""IA-1, IA-3, IA-6. Check evidence separately for each projection and trial."""

from __future__ import annotations

import os
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest
from hypothesis import given, seed, settings
from hypothesis import strategies as st

from mcpbudget import _markdown, _transparency, suite
from tests.unit.test_phase5_verification_transparency import (
    _make_baseline,
    _trial,
    _write_plan_toml,
)

COUNT = "expected_count = 2\nunique_ids = false"
IDS = 'expected_ids = ["PRIVATE1","PRIVATE2"]'
CONSTANT = "expected_values = {value = 7}"
FIELDS = 'required_fields = ["value"]'


def _check(
    folder: Path,
    rule: str,
    *,
    secondary: bool,
    before: tuple[int, ...] = (2,),
    after: tuple[int, ...] = (2,),
    delta: int = -10,
    budget: str = "",
) -> tuple[str, str]:
    checks = ""
    if secondary:
        checks = f"""
[[scenarios.checks]]
name = "primary"
extract = {{adapter="structured_json",path=["aux"]}}
[scenarios.checks.assert]
{rule}
"""
    cfg = _write_plan_toml(
        folder,
        assert_block=COUNT if secondary else rule,
        secondary_block=checks,
        require_channel_eq=False,
        repetitions=len(before),
        budgets_block=budget,
    )
    plan, _ = suite.prepare_workload(cfg)

    def sample(counts: tuple[int, ...], tokens: int) -> suite.WorkloadBaseline:
        trials = [
            _trial(
                tokens=tokens,
                returned=2 if secondary else count,
                secondary_counts={"primary": count} if secondary else {},
            )
            for count in counts
        ]
        return _make_baseline(plan, trials_by_size={2: trials})

    base, cur = sample(before, 100), sample(after, 100 + delta)
    cmp = suite.compare_workloads(base, cur, plan=plan, enforce_budgets=True)
    view = _transparency.build_check_explanation(plan, base, cur, cmp)
    row = view.scenarios[0].sizes[0]
    note = row.cost_note
    assert note and note in _transparency.render_explanation(view)
    report = _markdown.render(view)
    assert note in report.partition("<details>")[0]
    assert "PRIVATE" not in report and "PRIVATE" not in note
    assert "Secondary projection verified" not in note
    scope = row.projections[int(secondary)].scope_note
    assert scope and scope in note
    return scope, note


@pytest.mark.parametrize("secondary", [True, False])
@pytest.mark.parametrize(
    "rule", [COUNT, COUNT + "\nexpected_values = {}", COUNT + "\nexact_records = [{},{}]"]
)
def test_count_is_not_membership_or_values(tmp_path: Path, rule: str, secondary: bool) -> None:
    scope, note = _check(tmp_path, rule, secondary=secondary)
    assert "count 2 verified" in scope and "ID membership NOT checked" in scope
    assert "record values were NOT verified" in scope
    assert ("insufficient evidence" in note) == (rule != COUNT)


@pytest.mark.parametrize("secondary", [True, False])
@pytest.mark.parametrize(
    "rule,expected",
    [
        (IDS, "expected IDs verified"),
        (IDS + "\nordered=false", "expected IDs verified"),
        ('expected_total_ids = ["PRIVATE1","PRIVATE2"]', "expected total IDs verified"),
        (
            'id_field="key"\nexact_records=[{key="PRIVATE1"},{key="PRIVATE2"}]',
            "listed IDs verified",
        ),
        ('unique_ids=false\nexpected_values={id="PRIVATE1"}', "constant ID verified"),
    ],
)
def test_id_values_are_distinct_from_payload(
    tmp_path: Path, secondary: bool, rule: str, expected: str
) -> None:
    scope, _ = _check(tmp_path, rule, secondary=secondary)
    assert expected in scope and "non-ID field values were NOT verified" in scope
    assert "ID membership NOT checked" not in scope
    assert ("record order verified" in scope) == (rule == IDS or expected == "listed IDs verified")


@pytest.mark.parametrize("secondary", [True, False])
def test_ids_and_payload_rules_compose(tmp_path: Path, secondary: bool) -> None:
    scope, _ = _check(tmp_path, IDS + "\n" + CONSTANT, secondary=secondary)
    assert "expected IDs verified" in scope and "constant field rule" in scope
    assert "non-ID field values were NOT verified" not in scope


@pytest.mark.parametrize("secondary", [True, False])
@pytest.mark.parametrize("delta", [-10, 0, 10])
@pytest.mark.parametrize("rule", [FIELDS, CONSTANT, "unique_ids = false"])
def test_unbounded_drop_is_visible(tmp_path: Path, secondary: bool, delta: int, rule: str) -> None:
    scope, _ = _check(tmp_path, rule, secondary=secondary, before=(4,), after=(1,), delta=delta)
    assert "completeness NOT checked (fewer records 4 → 1)" in scope
    assert "count 4 verified" not in scope


def test_budget_failure_does_not_conceal_unbounded_drop(tmp_path: Path) -> None:
    _, note = _check(
        tmp_path, FIELDS, secondary=True, after=(1,), delta=10, budget="max_growth_tokens = 0"
    )
    assert "No verified optimization" in note and "fewer records 2 → 1" in note


@seed(521)
@settings(max_examples=2000 if os.getenv("MCPBUDGET_EXTENDED") == "1" else 150, deadline=None)
@given(
    secondary=st.booleans(),
    before=st.tuples(st.integers(0, 8), st.integers(0, 8)),
    after=st.tuples(st.integers(0, 8), st.integers(0, 8)),
    delta=st.sampled_from([-10, 0, 10]),
)
def test_count_ranges(
    secondary: bool, before: tuple[int, int], after: tuple[int, int], delta: int
) -> None:
    with TemporaryDirectory() as td:
        scope, _ = _check(
            Path(td), FIELDS, secondary=secondary, before=before, after=after, delta=delta
        )
    assert "completeness NOT checked" in scope
    assert ("fewer records" in scope) == all(x < y for x in after for y in before)
    assert ("no values observed in empty trials" in scope) == (0 in before + after)


@pytest.mark.parametrize("limit", ["max_response_tokens", "max_tokens_per_useful_result"])
def test_absolute_limit_does_not_imply_growth_limit(tmp_path: Path, limit: str) -> None:
    _, note = _check(tmp_path, COUNT, secondary=False, delta=20, budget=f"{limit} = 1000")
    assert "absolute limits satisfied (no growth limit configured)" in note
    assert "within configured budget" not in note
