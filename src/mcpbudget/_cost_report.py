"""One pure diagnostic aggregation and rendering path for live and replay."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from . import suite
from ._ab_decision import Outcome, Stability, State, row_outcome
from ._cost_model import (
    MAX_DETAILS,
    MAX_ROWS,
    ByteCount,
    Closed,
    Count,
    DecisionReceipt,
    Encoding,
    Facts,
    Index,
    Metric,
    Observation,
    Page,
    Positive,
    RowShape,
    SideFacts,
    TrialReceipt,
    decision_row,
    p50,
    policy_state,
)

Channel = Literal[
    "response", "raw", "structured", "text_separate", "text_joined", "arguments", "catalog"
]
Direction = Literal["decreased", "equal", "increased"]
Relation = Literal[
    "not_requested",
    "unavailable",
    "opposite",
    "equal_primary_only",
    "equal_compare_only",
    "equal_both",
    "same_direction",
]
Parity = Literal["not_configured", "passed", "failed"]
BudgetKey = Literal[
    "max_response_tokens", "max_tokens_per_useful_result", "max_growth_tokens", "max_growth_percent"
]
CHANNELS: tuple[Channel, ...] = ("response", "raw", "structured", "text_separate", "text_joined")
BUDGET_KEYS: tuple[BudgetKey, ...] = (
    "max_response_tokens",
    "max_tokens_per_useful_result",
    "max_growth_tokens",
    "max_growth_percent",
)

SCOPE = (
    "Local SDK serialization estimates, not model input, provider billing, or client forwarding.",
    "Only the specific full-record contract and configured predicates were checked; "
    "parity is local.",
    "Overlapping views are not additive and measured channel changes do not "
    "prove causal contribution.",
    "Rows sum pages within each measured trial, then take independent lower nearest-rank p50s.",
    "Page details take independent per-page p50s; do not sum them to obtain a row median.",
    "A channel missing on any measured page of either side has no comparative delta; "
    "coverage is shown.",
    "Warmups are checked but excluded from p50. One trial is not evidence of repeatability.",
    "Invalid, inconclusive or mixed results and failed budgets are not verified savings.",
    "Numeric traces are private by default. Offline consistency and optional pair matching "
    "are not authentication.",
)


class Delta(Closed):
    difference: int
    direction: Direction
    relative_percent_rounded: float | None


class Comparison(Closed):
    channel: Channel
    required_per_side: Positive
    observed_a: Count
    observed_b: Count
    a: Metric | None
    b: Metric | None
    bytes_delta: Delta | None
    primary_delta: Delta | None
    compare_delta: Delta | None
    direction_relation: Relation


class ContractSummary(Closed):
    correct_a: bool
    correct_b: bool
    stability_a: Stability
    stability_b: Stability
    expected_primary_records: Positive
    projections: int = Field(ge=1, le=11)
    primary_records_p50_a: Count
    primary_records_p50_b: Count
    valid_primary_min_a: Count
    valid_primary_min_b: Count
    parity_a: Parity
    parity_b: Parity
    candidate_policy_passed: bool
    candidate_policy_state: State
    candidate_budget: suite.WorkloadBudget
    candidate_budget_violations: list[BudgetKey] = Field(max_length=4)


class RowSummary(Closed):
    scenario: Index
    size: Positive
    pages: Page
    outcome: Outcome
    contract: ContractSummary
    arguments: Comparison
    channels: list[Comparison] = Field(min_length=5, max_length=5)


class Detail(Closed):
    scenario: Index
    size: Positive
    page: Page
    comparison: Comparison


class Report(Closed):
    kind: Literal["workload_ab_cost"] = "workload_ab_cost"
    report_version: Literal[1] = 1
    original: DecisionReceipt
    primary_encoding: Encoding
    compare_encoding: Encoding | None
    require_reduction: bool
    repetitions: Positive
    warmups: Count
    measured_calls: Positive
    warmup_calls: Count
    raw_response_bytes_observed: ByteCount
    catalog_tools_a: Positive
    catalog_tools_b: Positive
    catalog: Comparison
    rows: list[RowSummary] = Field(min_length=1, max_length=MAX_ROWS)
    detail_total: Count
    detail_comparable: Count
    detail_shown: Count
    page_details: list[Detail] = Field(max_length=MAX_DETAILS)
    limitations: list[str] = Field(max_length=len(SCOPE))


def delta(a: int, b: int) -> Delta:
    diff = b - a
    return Delta(
        difference=diff,
        direction="decreased" if diff < 0 else "increased" if diff > 0 else "equal",
        relative_percent_rounded=round(100 * diff / a, 2) if a else None,
    )


def relation(primary: Delta | None, compare: Delta | None, dual: bool) -> Relation:
    if not dual:
        return "not_requested"
    if primary is None or compare is None:
        return "unavailable"
    if primary.difference == compare.difference == 0:
        return "equal_both"
    if primary.difference == 0:
        return "equal_primary_only"
    if compare.difference == 0:
        return "equal_compare_only"
    if primary.direction != compare.direction:
        return "opposite"
    return "same_direction"


def comparison(
    channel: Channel,
    a: Metric | None,
    b: Metric | None,
    observed_a: int,
    observed_b: int,
    required: int,
    dual: bool,
) -> Comparison:
    byte_delta, primary, secondary = None, None, None
    if a is not None and b is not None:
        byte_delta = delta(a.utf8_bytes, b.utf8_bytes)
        primary = delta(a.primary_tokens, b.primary_tokens)
        if a.compare_tokens is not None and b.compare_tokens is not None:
            secondary = delta(a.compare_tokens, b.compare_tokens)
    return Comparison(
        channel=channel,
        required_per_side=required,
        observed_a=observed_a,
        observed_b=observed_b,
        a=a,
        b=b,
        bytes_delta=byte_delta,
        primary_delta=primary,
        compare_delta=secondary,
        direction_relation=relation(primary, secondary, dual),
    )


def observation_metric(obs: Observation, channel: Channel) -> Metric | None:
    if channel == "response":
        return obs.response
    if channel == "raw":
        return obs.raw
    if channel == "structured":
        return obs.structured
    if channel == "text_separate":
        return obs.separate()
    if channel == "text_joined":
        return obs.text_joined
    raise ValueError("Not a per-call channel.")


def trial_median(
    trials: list[list[Observation]], channel: Channel, dual: bool
) -> tuple[Metric | None, int]:
    """Sum actual pages per trial, then independently take medians of each metric."""
    observed = 0
    byte_totals: list[int] = []
    primary_totals: list[int] = []
    compare_totals: list[int] = []
    complete = True
    for pages in trials:
        metrics = [observation_metric(p, channel) for p in pages]
        available = [m for m in metrics if m is not None]
        observed += len(available)
        if len(available) != len(pages):
            complete = False
            continue
        byte_totals.append(sum(m.utf8_bytes for m in available))
        primary_totals.append(sum(m.primary_tokens for m in available))
        if dual:
            counts = [m.compare_tokens for m in available]
            if any(c is None for c in counts):
                raise ValueError("Incomplete comparison encoding.")
            compare_totals.append(sum(c for c in counts if c is not None))
    if not complete:
        return None, observed
    return (
        Metric(
            utf8_bytes=p50(byte_totals),
            primary_tokens=p50(primary_totals),
            compare_tokens=p50(compare_totals) if dual else None,
        ),
        observed,
    )


def _compare_trials(
    a: list[list[Observation]], b: list[list[Observation]], channel: Channel, dual: bool
) -> Comparison:
    before, count_a = trial_median(a, channel, dual)
    after, count_b = trial_median(b, channel, dual)
    return comparison(channel, before, after, count_a, count_b, sum(map(len, a)), dual)


def _measured_rows(side: SideFacts, facts: Facts) -> list[list[list[Observation]]]:
    offset = 0
    result = []
    for row in facts.rows:
        offset += row.pages * facts.warmups
        trials = []
        for _ in range(facts.repetitions):
            trials.append(side.observations[offset : offset + row.pages])
            offset += row.pages
        result.append(trials)
    return result


def _parity(row: RowShape, trials: list[TrialReceipt]) -> Parity:
    if not row.parity_required:
        return "not_configured"
    return "failed" if any(t.parity_failed for t in trials) else "passed"


def _detail_key(detail: Detail) -> tuple[bool, int, int, int, int, int]:
    d = detail.comparison.primary_delta
    return (
        d is None,
        -abs(d.difference) if d is not None else 0,
        detail.scenario,
        detail.size,
        detail.page,
        CHANNELS.index(detail.comparison.channel),
    )


def build_report(facts: Facts) -> Report:
    dual = facts.compare_encoding is not None
    rows: list[RowSummary] = []
    details: list[Detail] = []
    for i, (shape, a, b, ar, br) in enumerate(
        zip(
            facts.rows,
            _measured_rows(facts.a, facts),
            _measured_rows(facts.b, facts),
            facts.a.trials,
            facts.b.trials,
            strict=True,
        )
    ):
        decision, violations = decision_row(shape, ar, br)
        rows.append(
            RowSummary(
                scenario=shape.scenario,
                size=shape.size,
                pages=shape.pages,
                outcome=row_outcome(decision),
                contract=ContractSummary(
                    correct_a=decision.reference_correct,
                    correct_b=decision.candidate_correct,
                    stability_a=(
                        "single_observation_only"
                        if facts.repetitions == 1
                        else "stable_in_observed_trials"
                        if decision.reference_stable
                        else "varied"
                    ),
                    stability_b=(
                        "single_observation_only"
                        if facts.repetitions == 1
                        else "stable_in_observed_trials"
                        if decision.candidate_stable
                        else "varied"
                    ),
                    expected_primary_records=shape.projections[0].expected_count,
                    projections=len(shape.projections),
                    primary_records_p50_a=p50([t.projections[0].records for t in ar]),
                    primary_records_p50_b=p50([t.projections[0].records for t in br]),
                    valid_primary_min_a=min(t.valid_primary_records for t in ar),
                    valid_primary_min_b=min(t.valid_primary_records for t in br),
                    parity_a=_parity(shape, ar),
                    parity_b=_parity(shape, br),
                    candidate_policy_passed=decision.policy_passed,
                    candidate_policy_state=policy_state(
                        iter((shape.candidate_budget,)), decision.policy_passed
                    ),
                    candidate_budget=shape.candidate_budget,
                    candidate_budget_violations=[key for key in BUDGET_KEYS if key in violations],
                ),
                arguments=comparison(
                    "arguments", facts.a.arguments[i], facts.b.arguments[i], 1, 1, 1, dual
                ),
                channels=[_compare_trials(a, b, c, dual) for c in CHANNELS],
            )
        )
        for j in range(shape.pages):
            for channel in CHANNELS:
                details.append(
                    Detail(
                        scenario=shape.scenario,
                        size=shape.size,
                        page=j + 1,
                        comparison=_compare_trials(
                            [[pages[j]] for pages in a], [[pages[j]] for pages in b], channel, dual
                        ),
                    )
                )
    details.sort(key=_detail_key)
    pages = 2 * sum(row.pages for row in facts.rows)
    return Report(
        original=facts.original,
        primary_encoding=facts.profile.encoding,
        compare_encoding=facts.compare_encoding,
        require_reduction=facts.require_reduction,
        repetitions=facts.repetitions,
        warmups=facts.warmups,
        measured_calls=pages * facts.repetitions,
        warmup_calls=pages * facts.warmups,
        raw_response_bytes_observed=sum(
            p.raw.utf8_bytes for p in (*facts.a.observations, *facts.b.observations)
        ),
        catalog_tools_a=facts.a.catalog_tools,
        catalog_tools_b=facts.b.catalog_tools,
        catalog=comparison("catalog", facts.a.catalog, facts.b.catalog, 1, 1, 1, dual),
        rows=rows,
        detail_total=len(details),
        detail_comparable=sum(d.comparison.primary_delta is not None for d in details),
        detail_shown=min(len(details), MAX_DETAILS),
        page_details=details[:MAX_DETAILS],
        limitations=list(SCOPE),
    )


def _display_value(a: int | None, b: int | None, change: Delta | None) -> str:
    if a is None:
        before = "n/a"
    else:
        before = str(a)
    if b is None:
        after = "n/a"
    else:
        after = str(b)
    if change is None:
        return f"{before} → {after}; delta n/a"
    relative = (
        "n/a"
        if change.relative_percent_rounded is None
        else f"{change.relative_percent_rounded:+.2f}%"
    )
    return f"{before} → {after}; {change.difference:+d} ({relative})"


def _cells(c: Comparison) -> list[str]:
    return [
        c.channel,
        f"{c.observed_a}/{c.required_per_side}; {c.observed_b}/{c.required_per_side}",
        _display_value(
            c.a.utf8_bytes if c.a is not None else None,
            c.b.utf8_bytes if c.b is not None else None,
            c.bytes_delta,
        ),
        _display_value(
            c.a.primary_tokens if c.a is not None else None,
            c.b.primary_tokens if c.b is not None else None,
            c.primary_delta,
        ),
        _display_value(
            c.a.compare_tokens if c.a is not None else None,
            c.b.compare_tokens if c.b is not None else None,
            c.compare_delta,
        ),
        c.direction_relation,
    ]


def _table(head: list[str], rows: list[list[str]]) -> list[str]:
    # Only local enumerations, fixed words and numeric fields are rendered.
    if any(len(row) != len(head) or any("|" in c or "\n" in c for c in row) for row in rows):
        raise ValueError("Unsafe diagnostic table.")
    return [
        "| " + " | ".join(head) + " |",
        "| " + " | ".join("---" for _ in head) + " |",
        *("| " + " | ".join(row) + " |" for row in rows),
    ]


def _policy_text(contract: ContractSummary) -> str:
    if contract.candidate_policy_state == "not_configured":
        return "not configured"
    # Preserve the exact configured numeric limits; displayed percentages of
    # measured change are rounded, but policy limits are not.
    limits = ", ".join(
        f"{key}={value}"
        for key in BUDGET_KEYS
        if (value := getattr(contract.candidate_budget, key)) is not None
    )
    if contract.candidate_policy_passed:
        return f"passed; {limits}"
    return f"failed: {', '.join(contract.candidate_budget_violations)}; {limits}"


def render_report(report: Report) -> str:
    o = report.original
    lines = [
        f"**Verified A/B: {o.decision.upper()}; outcome {o.outcome}; exit {o.exit_code}.**",
        "",
        f"Original reason: {o.reason}. Candidate policy: "
        f"{o.candidate_policy_state.replace('_', ' ')}. "
        f"Reduction goal: {o.reduction_goal_state.replace('_', ' ')}.",
        "",
        "These are diagnostic measurements of the same SDK calls; not a new verdict.",
        f"Primary encoding: {report.primary_encoding}; "
        f"comparison: {report.compare_encoding or 'not requested'}.",
        f"Measured calls: {report.measured_calls}; warmups: {report.warmup_calls}.",
        "",
    ]
    first = report.page_details[0] if report.page_details else None
    if first is not None and first.comparison.primary_delta is not None:
        change = first.comparison.primary_delta
        lines += [
            "## Largest measured primary-token page/channel change",
            "",
            f"Scenario {first.scenario}, size {first.size}, page {first.page}, "
            f"{first.comparison.channel}: {change.difference:+d} tokens (B−A).",
            "Sorted by absolute primary-token delta, then scenario, size, page and channel order. "
            "This is not a causal contribution.",
            "",
        ]
    lines += ["## Original contract and policy", ""]
    lines += _table(
        [
            "Scenario",
            "Size",
            "Outcome",
            "Contract A/B",
            "Primary records p50 A→B",
            "Parity A/B",
            "Observed stability A/B",
            "Policy B",
        ],
        [
            [
                str(row.scenario),
                str(row.size),
                row.outcome,
                f"{'pass' if row.contract.correct_a else 'fail'} / "
                f"{'pass' if row.contract.correct_b else 'fail'}",
                f"{row.contract.primary_records_p50_a} → {row.contract.primary_records_p50_b} "
                f"(expected {row.contract.expected_primary_records})",
                f"{row.contract.parity_a} / {row.contract.parity_b}",
                f"{row.contract.stability_a} / {row.contract.stability_b}",
                _policy_text(row.contract),
            ]
            for row in report.rows
        ],
    )
    head = [
        "Channel",
        "Coverage A; B",
        "UTF-8 bytes A→B",
        "Primary tokens A→B",
        "Comparison tokens A→B",
        "Direction",
    ]
    lines += [
        "",
        "## Separate catalog estimate (once per side)",
        "",
        f"Catalog tool counts: {report.catalog_tools_a} → {report.catalog_tools_b}.",
        "",
    ]
    lines += _table(head, [_cells(report.catalog)])
    lines += [
        "",
        "## Row measurements",
        "",
        "Each view has its own p50. Arguments are the canonical effective argument plan "
        "once per row; "
        "they are not request envelopes or response costs.",
        "",
    ]
    lines += _table(
        ["Scenario", "Size", *head],
        [
            [str(row.scenario), str(row.size), *_cells(c)]
            for row in report.rows
            for c in [*row.channels, row.arguments]
        ],
    )
    lines += [
        "",
        "## Page details",
        "",
        f"Shown {report.detail_shown} of {report.detail_total}; "
        f"{report.detail_comparable} comparable. Incomparable rows sort last.",
        "",
    ]
    lines += _table(
        ["Scenario", "Size", "Page", *head],
        [
            [str(d.scenario), str(d.size), str(d.page), *_cells(d.comparison)]
            for d in report.page_details
        ],
    )
    lines += ["", "## Interpretation", ""]
    lines.extend(f"- {item}" for item in report.limitations)
    return "\n".join(lines) + "\n"
