"""Regression cases for AUD-01..09 and a generated evidence consistency check."""

from __future__ import annotations

import copy
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import pytest
from hypothesis import given, seed, settings
from hypothesis import strategies as st

from mcpbudget import _plan_report, suite
from mcpbudget import _transparency as view
from mcpbudget.models import InspectionError
from tests.unit.test_phase5_verification_transparency import (
    _make_baseline,
    _trial,
    _write_plan_toml,
)

_RULES = {
    "noop": "unique_ids = false",
    "blank": "unique_ids = false\nexpected_values = {}",
    "count_blank": "expected_count = 2\nexpected_values = {}",
    "listed_blank": "unique_ids = false\nexact_records = [{}, {}]",
    "full_blank": 'unique_ids = false\nexact_records_mode = "full"\nexact_records = [{}, {}]',
    "partial": "unique_ids = false\nexact_records = [{v = 1}, {}]",
    "zero": "expected_count = 0\nexpected_values = {v = 1}",
    "zero_only": "expected_count = 0\nunique_ids = false",
    "weak": "expected_values = {v = 1}",
    "count": "expected_count = 2",
    "values": "expected_count = 2\nexpected_values = {v = 1}",
}
_BUDGETS = (
    "",
    "max_growth_tokens = 0",
    "max_response_tokens = 300",
    "max_tokens_per_useful_result = 300.0",
    "max_growth_percent = 50.0",
)
_UNCERTAIN = {"noop", "blank", "count_blank", "listed_blank", "full_blank", "zero"}


def _scenario(
    path: Path,
    primary: str,
    secondary: list[str],
    delta: int,
    budget: str = "",
    empty: tuple[bool, bool] = (False, False),
) -> view.SizeView:
    checks = "".join(
        f"""
[[scenarios.checks]]
name = "s{i}"
extract = {{ adapter = "structured_json", path = ["s{i}"] }}
[scenarios.checks.assert]
{_RULES[rule]}
"""
        for i, rule in enumerate(secondary)
    )
    plan, _ = suite.prepare_workload(
        _write_plan_toml(
            path,
            assert_block=_RULES[primary],
            secondary_block=checks,
            require_channel_eq=False,
            repetitions=1,
            budgets_block=budget,
            scenario_budgets_block="[scenarios.budgets]",
        )
    )

    def sample(tokens: int, zero: bool) -> suite.WorkloadBaseline:
        def count(rule: str) -> int:
            return 0 if rule in ("zero", "zero_only") or (rule == "weak" and zero) else 2

        trial = _trial(
            tokens=tokens,
            returned=count(primary),
            secondary_counts={f"s{i}": count(rule) for i, rule in enumerate(secondary)},
        )
        return _make_baseline(plan, trials_by_size={2: [trial]})

    base, cur = sample(100, empty[0]), sample(100 + delta, empty[1])
    comparison = suite.compare_workloads(base, cur, enforce_budgets=True, plan=plan)
    original = copy.deepcopy(comparison)
    exp = view.build_check_explanation(plan, base, cur, comparison)
    assert comparison == original
    assert exp.catalog and exp.catalog.identical and exp.sdk_or_protocol_differs is False
    assert exp.baseline_method and exp.baseline_method.revision == "rev-1"
    scenario = exp.scenarios[0]
    assert scenario.budget_source == ("default [budgets]" if budget else "none configured")
    row = scenario.sizes[0]
    decision = original["scenarios"][0]["results"][0]
    assert exp.passed == row.passed == decision["passed"]
    assert row.failure_reasons == tuple(decision["failure_reasons"])
    assert row.budget_violations == tuple(decision["budget_violations"])
    assert row.budget_passed == decision["budget_passed"]
    assert row.baseline_returned_count == base.scenarios[0].results[0].returned_record_count
    assert row.current_valid_count == decision["valid_record_count"]
    assert row.cost_note and row.cost_note in view.render_explanation(exp)
    return row


@pytest.mark.parametrize("kind", ["noop", "blank", "count_blank", "listed_blank"])
def test_empty_rules_never_promote_extraction_or_count(tmp_path: Path, kind: str) -> None:
    row = _scenario(tmp_path, kind, [kind], -10)
    assert row.passed and row.cost_note
    assert all(p.overall_state == "insufficient_evidence" for p in row.projections)
    assert "primary record values were NOT verified" in row.cost_note
    assert "Secondary projection has insufficient evidence." in row.cost_note


@pytest.mark.parametrize("delta", [-10, 0, 10])
@pytest.mark.parametrize("primary", ["zero", "weak", "full_blank", "partial"])
def test_direction_and_permutation_do_not_change_evidence(
    tmp_path: Path, delta: int, primary: str
) -> None:
    checks = ["zero_only", "count", "zero", "noop"]
    budget = "max_response_tokens = 300"
    row = _scenario(tmp_path, primary, checks, delta, budget, (False, True))
    reverse = _scenario(tmp_path, primary, checks[::-1], delta, budget, (False, True))
    assert row.passed and row.cost_note and row.cost_note == reverse.cost_note
    assert row.secondary_summary == view.SecondarySummary(1, 2, 1, 0)
    assert "2 matched the expected zero count (no values observed)" in row.cost_note
    assert "1 with insufficient evidence" in row.cost_note
    assert ("no growth limit configured" in row.cost_note) == (delta > 0)
    if primary in ("zero", "weak"):
        assert "at least one primary trial returned 0 records" in row.cost_note
    elif primary == "full_blank":
        assert "0 field values compared" in row.cost_note
    else:
        assert "partial listed-field verification only" in row.cost_note


@pytest.mark.parametrize(
    ("records", "count", "distinguishable"),
    [
        ("[]", 0, False),
        ("[{}, {}]", 2, False),
        ("[{v=1}, {v=1}]", 2, False),
        ("[{v=1}, {v=true}]", 2, True),
    ],
)
def test_plan_check_share_order_scope(
    tmp_path: Path, records: str, count: int, distinguishable: bool
) -> None:
    cfg = _write_plan_toml(
        tmp_path,
        repetitions=1,
        require_channel_eq=False,
        assert_block=f'unique_ids=false\nexact_records_mode="full"\nexact_records={records}',
    )
    report, plan = _plan_report.compile_report(cfg, strict=True, show_arguments=False)
    assert plan is not None
    planned = view.build_plan_explanation(plan, report)
    base = _make_baseline(plan, trials_by_size={2: [_trial(returned=count)]})
    comparison = suite.compare_workloads(base, base, enforce_budgets=True, plan=plan)
    checked = view.build_check_explanation(plan, base, base, comparison)
    for exp in (planned, checked):
        proj = exp.scenarios[0].sizes[0].projections[0]
        order = next(p for p in proj.properties if p.name == "record_order")
        assert ("positional constraints from" in order.detail) == distinguishable
        if exp.mode == "check":
            assert order.state == ("verified" if distinguishable else "insufficient_evidence")


def test_count_only_expected_empty_has_no_contradictory_fraction(tmp_path: Path) -> None:
    row = _scenario(tmp_path, "count", ["zero_only", "zero_only"], 0)
    assert all(p.overall_state == "verified" for p in row.projections)
    assert row.secondary_summary == view.SecondarySummary(0, 2, 0, 0)
    assert row.cost_note and "0/2" not in row.cost_note
    assert "0 verified with records, 2 matched the expected zero count" in row.cost_note


def test_unknown_and_extraction_cannot_certify_other_trials(tmp_path: Path) -> None:
    plan, _ = suite.prepare_workload(_write_plan_toml(tmp_path))
    good = _make_baseline(plan, trials_by_size={2: [_trial(), _trial()]})
    bad = _make_baseline(
        plan,
        trials_by_size={
            2: [
                _trial(returned=0, errors=["extract:missing_path", "count"]),
                _trial(valid=1, errors=["future_error"]),
            ]
        },
    )
    comp = suite.compare_workloads(good, bad, enforce_budgets=True, plan=plan)
    row = view.build_check_explanation(plan, good, bad, comp).scenarios[0].sizes[0]
    proj = row.projections[0]
    assert proj.overall_state == "failed" and not proj.empty_result
    assert not row.baseline_errors and "future_error" in row.current_errors
    assert "future_error" in proj.properties[0].error_codes
    for prop in proj.properties:
        if prop.name in ("record_count", "unique_ids", "required_fields"):
            assert prop.current_state == "insufficient_evidence"
            assert "unrecognized" in prop.detail
            assert "no failure" not in prop.detail and "matched expected" not in prop.detail


def test_mixed_trials_scope_empty_observations(tmp_path: Path) -> None:
    plan, _ = suite.prepare_workload(
        _write_plan_toml(
            tmp_path,
            assert_block="expected_values = {v=1}",
            require_channel_eq=False,
        )
    )
    base = _make_baseline(plan, trials_by_size={2: [_trial(returned=0), _trial()]})
    comp = suite.compare_workloads(base, base, enforce_budgets=True, plan=plan)
    proj = view.build_check_explanation(plan, base, base, comp).scenarios[0].sizes[0].projections[0]
    assert proj.baseline_trial_counts == proj.current_trial_counts == (0, 2)
    for prop in proj.properties:
        if prop.name in ("unique_ids", "expected_values"):
            assert prop.state == "insufficient_evidence"
            assert "0 records observed in at least one trial" in prop.detail


def test_missing_metric_rejected_without_assert_statement() -> None:
    budget = suite.WorkloadBudget(max_tokens_per_useful_result=50.0)
    row: dict[str, Any] = dict(
        baseline_tokens=100,
        current_tokens=100,
        delta_tokens=0,
        delta_percent=0.0,
        current_tokens_per_useful_result=None,
        valid_record_count=0,
        budget_violations=[],
    )
    with pytest.raises(InspectionError, match="Missing per-useful-result"):
        view._check_budget_views(budget, row)


@seed(51301)
@settings(max_examples=2000 if os.getenv("MCPBUDGET_EXTENDED") == "1" else 300, deadline=None)
@given(
    primary=st.sampled_from(tuple(_RULES)),
    secondary=st.lists(st.sampled_from(tuple(_RULES)), max_size=4),
    delta=st.sampled_from((-10, 0, 10)),
    budget=st.sampled_from(_BUDGETS),
    empty=st.tuples(st.booleans(), st.booleans()),
)
def test_projection_coherence(
    primary: str,
    secondary: list[str],
    delta: int,
    budget: str,
    empty: tuple[bool, bool],
) -> None:
    """Independent expectations from fixture semantics, not from formatted summaries."""
    with TemporaryDirectory() as work:
        row = _scenario(Path(work), primary, secondary, delta, budget, empty)
    uncertain = _UNCERTAIN | ({"weak"} if any(empty) else set())
    for rule, proj in zip([primary, *secondary], row.projections, strict=True):
        assert proj.overall_state == ("insufficient_evidence" if rule in uncertain else "verified")
        if proj.overall_state == "verified":
            assert any(p.name != "extraction" and p.state == "verified" for p in proj.properties)
            assert all(p.state != "insufficient_evidence" for p in proj.properties)
    summary = row.secondary_summary
    assert summary and summary.total == len(secondary)
    assert summary.expected_empty == sum(r in ("zero", "zero_only") for r in secondary)
    assert summary.verified_nonempty == sum(r not in uncertain | {"zero_only"} for r in secondary)
    note = row.cost_note
    assert note
    if not row.passed:
        assert "No verified optimization" in note and "within configured budget" not in note
        return
    assert ("No token limits configured." in note) == (not budget)
    if summary.expected_empty:
        assert "expected zero count (no values observed)" in note
        assert "secondary projections verified" not in note
    if summary.insufficient_evidence:
        assert "insufficient evidence" in note
    if row.projections[0].empty_result:
        assert "at least one primary trial returned 0 records" in note
    if primary in ("count", "blank", "count_blank", "noop", "listed_blank"):
        assert "primary record values were NOT verified" in note
