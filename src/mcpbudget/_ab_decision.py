"""One typed Verified A/B report and outcome, after evidence validation.

The existing compare_workloads is the source of correctness and exact budget
comparisons. No second assertion evaluator or rounded policy calculator.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, replace
from typing import Any, Literal

from . import suite
from ._ab_evidence import VerifiedPair, projection_codes
from ._ab_plan import PairPlan, side_conditions
from .assertions import AssertionSpec, ExtractConfig
from .models import InspectionError

Outcome = Literal["invalid", "inconclusive", "mixed", "reduced", "increased", "unchanged"]
State = Literal["passed", "failed", "not_configured"]
Stability = Literal["single_observation_only", "stable_in_observed_trials", "varied"]
_BUDGET_KEYS = (
    "max_response_tokens",
    "max_growth_tokens",
    "max_growth_percent",
    "max_tokens_per_useful_result",
)


@dataclass(frozen=True, slots=True)
class DecisionFacts:
    reference_correct: bool
    candidate_correct: bool
    reference_stable: bool
    candidate_stable: bool
    reference_tokens: int
    candidate_tokens: int
    policy_passed: bool


def row_outcome(facts: DecisionFacts) -> Outcome:
    if not (facts.reference_correct and facts.candidate_correct):
        return "invalid"
    if not (facts.reference_stable and facts.candidate_stable):
        return "inconclusive"
    if facts.candidate_tokens < facts.reference_tokens:
        return "reduced"
    if facts.candidate_tokens > facts.reference_tokens:
        return "increased"
    return "unchanged"


def resolve_decision(
    facts: tuple[DecisionFacts, ...], require_reduction: bool
) -> tuple[Outcome, int]:
    if not facts:
        raise InspectionError("ab_evidence", "No measured rows in the pair.")
    outcomes = {row_outcome(row) for row in facts}
    outcome: Outcome
    if "invalid" in outcomes:
        outcome = "invalid"
    elif "inconclusive" in outcomes:
        outcome = "inconclusive"
    elif {"reduced", "increased"} <= outcomes:
        outcome = "mixed"
    elif "reduced" in outcomes:
        outcome = "reduced"
    elif "increased" in outcomes:
        outcome = "increased"
    else:
        outcome = "unchanged"
    failed = (
        outcome == "invalid"
        or any(not row.policy_passed for row in facts)
        or (require_reduction and outcome != "reduced")
    )
    return outcome, int(failed)


@dataclass(frozen=True, slots=True)
class Metrics:
    response_tokens: int
    response_bytes: int
    structured_tokens: int
    structured_bytes: int
    text_tokens: int
    returned_record_count: int
    valid_record_count: int
    tokens_per_useful_result: float | None
    useful_ratio_unavailable_reason: str | None
    response_tokens_min: int
    response_tokens_max: int
    response_bytes_min: int
    response_bytes_max: int
    trials: int
    warmup_runs: int
    stability: Stability
    size_stable_in_observed_trials: bool | None
    content_stable_in_observed_trials: bool | None
    correct: bool
    historical_absolute_budget_passed: bool
    historical_absolute_budget_violations: tuple[str, ...]


def _metrics(row: suite._SizeResult) -> Metrics:
    stability: Stability = (
        "single_observation_only"
        if row.sample_count == 1
        else "stable_in_observed_trials"
        if row.deterministic_across_trials
        else "varied"
    )
    return Metrics(
        response_tokens=row.response_tokens,
        response_bytes=row.response_bytes,
        structured_tokens=row.structured_tokens,
        structured_bytes=row.structured_bytes,
        text_tokens=row.text_tokens,
        returned_record_count=row.returned_record_count,
        valid_record_count=row.valid_record_count,
        tokens_per_useful_result=row.tokens_per_useful_result,
        useful_ratio_unavailable_reason=(
            "correctness_failed"
            if not row.correct
            else "no_useful_records"
            if row.valid_record_count == 0
            else None
        ),
        response_tokens_min=row.response_tokens_min,
        response_tokens_max=row.response_tokens_max,
        response_bytes_min=min(t.response_bytes for t in row.trials),
        response_bytes_max=max(t.response_bytes for t in row.trials),
        trials=row.sample_count,
        warmup_runs=row.warmup_runs,
        stability=stability,
        size_stable_in_observed_trials=(
            row.size_stable_across_trials if row.sample_count > 1 else None
        ),
        content_stable_in_observed_trials=(
            row.content_stable_across_trials if row.sample_count > 1 else None
        ),
        correct=row.correct,
        historical_absolute_budget_passed=row.budget_passed,
        historical_absolute_budget_violations=tuple(row.budget_violations),
    )


@dataclass(frozen=True, slots=True)
class ProjectionObservation:
    state: State
    matching_nonempty_records: bool
    expected_empty_matched: bool
    returned_counts: tuple[int, ...]
    page_counts: tuple[tuple[int, ...], ...] | None
    errors: tuple[str, ...]


def _projection_observation(
    row: suite._SizeResult, name: str | None, expected_count: int, page_vector: bool
) -> ProjectionObservation:
    errors = tuple(sorted({e for trial in row.trials for e in projection_codes(trial, name)}))
    counts = tuple(
        t.returned_record_count if name is None else t.secondary_counts[name] for t in row.trials
    )
    vectors = (
        tuple(
            tuple(t.page_record_counts or ())
            if name is None
            else tuple((t.secondary_page_record_counts or {}).get(name, ()))
            for t in row.trials
        )
        if page_vector
        else None
    )
    passed = not errors
    return ProjectionObservation(
        state="passed" if passed else "failed",
        matching_nonempty_records=passed and expected_count > 0,
        expected_empty_matched=passed and expected_count == 0,
        returned_counts=counts,
        page_counts=vectors,
        errors=errors,
    )


@dataclass(frozen=True, slots=True)
class Projection:
    role: Literal["primary", "secondary"]
    index: int
    adapter: Literal["structured_json", "text_json", "text_lines"]
    flattened_tree: bool
    full_record_projection: Literal[True]
    expected_records: int
    expected_field_slots: int
    distinct_expected_field_names_count: int
    expected_empty_record_objects: int
    concatenated_order: Literal["checked", "not_configured", "no_relative_order"]
    expected_page_counts: tuple[int, ...] | None
    page_membership_verified: Literal[False]
    line_whitespace: str | None
    outside_projection_verified: Literal[False]
    reference: ProjectionObservation
    candidate: ProjectionObservation


def _projection(
    name: str | None,
    index: int,
    extract: ExtractConfig,
    spec: AssertionSpec,
    a: suite._SizeResult,
    b: suite._SizeResult,
) -> Projection:
    records = spec.exact_records
    if records is None:
        raise InspectionError("ab_evidence", "Missing full record contract.")
    n = len(records)
    pages = tuple(spec.expected_page_counts) if spec.expected_page_counts is not None else None
    return Projection(
        role="primary" if name is None else "secondary",
        index=index,
        adapter=extract.adapter,
        flattened_tree=extract.flatten_children is not None,
        full_record_projection=True,
        expected_records=n,
        expected_field_slots=sum(len(rec) for rec in records),
        distinct_expected_field_names_count=len({k for rec in records for k in rec}),
        expected_empty_record_objects=sum(not rec for rec in records),
        concatenated_order=(
            "no_relative_order" if n < 2 else "checked" if spec.ordered else "not_configured"
        ),
        expected_page_counts=pages,
        page_membership_verified=False,
        line_whitespace=extract.line_whitespace if extract.adapter == "text_lines" else None,
        outside_projection_verified=False,
        reference=_projection_observation(a, name, n, pages is not None),
        candidate=_projection_observation(b, name, n, pages is not None),
    )


@dataclass(frozen=True, slots=True)
class ParityObservation:
    state: State
    errors: tuple[str, ...]


def _parity(row: suite._SizeResult, configured: bool) -> ParityObservation:
    errors = tuple(
        sorted({e for trial in row.trials for e in trial.errors if e.startswith("channel:")})
    )
    return ParityObservation(
        "not_configured" if not configured else "failed" if errors else "passed", errors
    )


@dataclass(frozen=True, slots=True)
class PolicyCheck:
    name: str
    limit: int | float | None
    source: Literal["default", "scenario", "not_configured"]
    state: State


def _policy_checks(
    plan: suite.WorkloadExecutionPlan, scenario: suite.PlannedScenario, violations: list[str]
) -> tuple[PolicyCheck, ...]:
    override = scenario.budgets
    effective = plan.default_budget.merged_with(override)
    return tuple(
        PolicyCheck(
            name=key,
            limit=getattr(effective, key),
            source="not_configured"
            if getattr(effective, key) is None
            else "scenario"
            if override is not None and getattr(override, key) is not None
            else "default",
            state="not_configured"
            if getattr(effective, key) is None
            else "failed"
            if key in violations
            else "passed",
        )
        for key in _BUDGET_KEYS
    )


@dataclass(frozen=True, slots=True)
class RowReport:
    scenario_index: int
    size: int
    calls_per_trial: int
    outcome: Outcome
    reference: Metrics
    candidate: Metrics
    delta_tokens: int
    delta_bytes: int
    delta_percent: float | None
    delta_percent_unavailable_reason: str | None
    deltas_diagnostic_only: bool
    projections: tuple[Projection, ...]
    parity_reference: ParityObservation
    parity_candidate: ParityObservation
    reference_correct: bool
    candidate_correct: bool
    policy_passed: bool
    policy: tuple[PolicyCheck, ...]
    failure_reasons: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ABReport:
    kind: Literal["workload_ab"]
    ab_report_version: Literal[1]
    decision: Literal["pass", "fail"]
    outcome: Outcome
    profile: dict[str, Any]
    conditions: dict[str, Any]
    require_reduction: bool
    reference_correct: bool
    candidate_correct: bool
    candidate_policy_passed: bool
    candidate_policy_state: State
    reduction_goal_state: State
    reason: str
    rows: tuple[RowReport, ...]
    limits: tuple[str, ...]

    def to_payload(self) -> dict[str, Any]:
        return asdict(self)


LIMITS = (
    "Local serialized SDK response estimates, not model input or provider billing.",
    "Only selected extracted records and configured predicates are checked.",
    "Primary full records come from the manifest; secondary full records may be inline.",
    "Fixture and revision identity are trusted declarations; the binding is not authentication.",
    "Page counts do not prove page membership; order, when checked, is concatenated order.",
    "Structured and text diagnostics overlap with the response; they are not additive.",
    "No claim about causal savings, unselected fields, full equality or universal equivalence.",
    "A single observation per side is not evidence of repeatability.",
    "Private paired evidence includes configured arguments; use only non-sensitive synthetic data.",
)


def _reason(outcome: Outcome, policy: bool, required: bool) -> str:
    if outcome == "invalid":
        return "At least one measured side failed the fixed correctness contract."
    if not policy:
        return "The candidate violates one or more current policy limits."
    if required and outcome != "reduced":
        return "The requested reduction was not established across all measured rows."
    if outcome == "inconclusive":
        return "The contract passed, but size or content varied between measured trials."
    if outcome == "mixed":
        return "The contract and policy passed; some rows decreased and others increased."
    if outcome == "reduced":
        return "Both sides matched the checked contract and the candidate meets its current policy."
    return "Both sides matched the checked contract and the candidate meets its current policy."


def build_report(
    pair: PairPlan, evidence: VerifiedPair, *, require_reduction: bool
) -> tuple[ABReport, int]:
    a, b = evidence.reference, evidence.candidate
    comparison = suite.compare_workloads(a, b, enforce_budgets=True, plan=pair.candidate)
    facts: list[DecisionFacts] = []
    rows: list[RowReport] = []
    for index, (asc, bsc, plan_sc, compared) in enumerate(
        zip(
            a.scenarios, b.scenarios, pair.candidate.scenarios, comparison["scenarios"], strict=True
        ),
        1,
    ):
        for before, after, plan_row, comp in zip(
            asc.results, bsc.results, plan_sc.size_plans, compared["results"], strict=True
        ):
            fact = DecisionFacts(
                comp["baseline_correct"],
                comp["current_correct"],
                before.deterministic_across_trials,
                after.deterministic_across_trials,
                before.response_tokens,
                after.response_tokens,
                comp["budget_passed"],
            )
            facts.append(fact)
            projections = [
                _projection(None, 0, plan_sc.extract, plan_row.assertions, before, after),
                *(
                    _projection(c.name, i, c.extract, c.assertions, before, after)
                    for i, c in enumerate(plan_row.secondary_checks, 1)
                ),
            ]
            row_kind = row_outcome(fact)
            rows.append(
                RowReport(
                    scenario_index=index,
                    size=after.size,
                    calls_per_trial=after.call_count,
                    outcome=row_kind,
                    reference=_metrics(before),
                    candidate=_metrics(after),
                    delta_tokens=comp["delta_tokens"],
                    delta_bytes=comp["delta_bytes"],
                    delta_percent=comp["delta_percent"],
                    delta_percent_unavailable_reason=(
                        "zero_reference_tokens" if before.response_tokens == 0 else None
                    ),
                    deltas_diagnostic_only=row_kind in ("invalid", "inconclusive"),
                    projections=tuple(projections),
                    parity_reference=_parity(before, plan_sc.require_text_structured_equivalence),
                    parity_candidate=_parity(after, plan_sc.require_text_structured_equivalence),
                    reference_correct=fact.reference_correct,
                    candidate_correct=fact.candidate_correct,
                    policy_passed=fact.policy_passed,
                    policy=_policy_checks(pair.candidate, plan_sc, comp["budget_violations"]),
                    failure_reasons=tuple(comp["failure_reasons"]),
                )
            )
    outcome, rc = resolve_decision(tuple(facts), require_reduction)
    # Any invalid row makes all numeric changes diagnostic in the context of the whole pair,
    # although stable row direction remains visible for diagnosis.
    if outcome == "invalid":
        rows = [replace(row, deltas_diagnostic_only=True) for row in rows]
    policy = all(f.policy_passed for f in facts)
    configured = any(p.state != "not_configured" for row in rows for p in row.policy)
    conditions: dict[str, Any] = {
        "synthetic": a.synthetic,
        "common_manifest": True,
        "same_logical_contract": True,
        "distinct_revision_roles": True,
        "same_server_name": True,
        "total_planned_calls": pair.total_calls,
        "pair_call_limit": 10_000,
        "allowed_tool_count": len(a.allowed_tools),
        "reference": {
            **side_conditions(pair.reference),
            "recorded_max_response_bytes": a.max_response_bytes,
            "recorded_request_timeout_seconds": a.request_timeout_seconds,
        },
        "candidate": {
            **side_conditions(pair.candidate),
            "recorded_max_response_bytes": b.max_response_bytes,
            "recorded_request_timeout_seconds": b.request_timeout_seconds,
        },
        "server_version_identical": a.server_version == b.server_version,
        "reference_server_version_present": a.server_version is not None,
        "candidate_server_version_present": b.server_version is not None,
        "catalog_identical": a.catalog.catalog_sha256 == b.catalog.catalog_sha256,
        "allowed_tool_definitions_identical": a.catalog.allowed_tool_definitions
        == b.catalog.allowed_tool_definitions,
        "reference_catalog_tool_count": a.catalog.tool_count,
        "candidate_catalog_tool_count": b.catalog.tool_count,
        "reference_catalog_tokens_separate": a.catalog.total_schema_tokens,
        "candidate_catalog_tokens_separate": b.catalog.total_schema_tokens,
        "catalog_tokens_in_response_estimate": False,
        "reference_historical_budget_controls_decision": False,
    }
    return ABReport(
        kind="workload_ab",
        ab_report_version=1,
        decision="fail" if rc else "pass",
        outcome=outcome,
        profile=evidence.profile.model_dump(),
        conditions=conditions,
        require_reduction=require_reduction,
        reference_correct=all(f.reference_correct for f in facts),
        candidate_correct=all(f.candidate_correct for f in facts),
        candidate_policy_passed=policy,
        candidate_policy_state="not_configured"
        if not configured
        else "passed"
        if policy
        else "failed",
        reduction_goal_state="not_configured"
        if not require_reduction
        else "passed"
        if outcome == "reduced"
        else "failed",
        reason=_reason(outcome, policy, require_reduction),
        rows=tuple(rows),
        limits=LIMITS,
    ), rc
