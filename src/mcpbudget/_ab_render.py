"""Value-free human and machine views of the same already-validated A/B report."""

from __future__ import annotations

from typing import Any

from ._ab_decision import ABReport, Projection, RowReport
from ._ab_plan import PairPlan, side_conditions
from ._ab_profile import pending_profile


def plan_report(pair: PairPlan) -> dict[str, Any]:
    rows = [
        {
            "scenario_index": i,
            "size": row.size,
            "calls_per_trial": row.call_count,
            "primary_adapter": sc.extract.adapter,
            "primary_expected_records": len(row.assertions.exact_records or []),
            "secondary_adapters": [c.extract.adapter for c in row.secondary_checks],
            "secondary_expected_records": [
                len(c.assertions.exact_records or []) for c in row.secondary_checks
            ],
            "secondary_expected_page_counts": [
                c.assertions.expected_page_counts for c in row.secondary_checks
            ],
            "parity_configured": sc.require_text_structured_equivalence,
            "expected_page_counts": row.assertions.expected_page_counts,
        }
        for i, sc in enumerate(pair.reference.scenarios, 1)
        for row in sc.size_plans
    ]
    return {
        "kind": "workload_ab_plan",
        "ab_plan_version": 1,
        "valid": True,
        "state": "eligible_not_measured",
        "profile": pending_profile(pair.reference.encoding),
        "profile_state": "pending_protocol",
        "reference": side_conditions(pair.reference),
        "candidate": side_conditions(pair.candidate),
        "synthetic": pair.reference.synthetic,
        "common_manifest": True,
        "allowed_tool_count": len(pair.reference.allowed_tools),
        "total_planned_calls": pair.total_calls,
        "pair_call_limit": 10_000,
        "rows": rows,
        "pending_checks": [
            "server_name",
            "protocol_version",
            "discovered_allowlist",
            "measurements",
            "correctness",
            "candidate_policy",
        ],
        "private_evidence_includes_configured_arguments": True,
    }


def render_plan(report: dict[str, Any]) -> str:
    a, b = report["reference"], report["candidate"]
    lines = [
        "Eligible A/B plan · not measured yet",
        f"A: {a['planned_calls']:,} calls; B: {b['planned_calls']:,} calls; "
        f"total: {report['total_planned_calls']:,}/{report['pair_call_limit']:,} "
        "(including warmups).",
        f"{a['repetitions']} measured trial(s), {a['warmup_runs']} warmup(s) per side; "
        f"{report['allowed_tool_count']} allowed tool(s).",
    ]
    for row in report["rows"]:
        lines.append(
            f"Scenario {row['scenario_index']}, size {row['size']}: "
            f"{row['calls_per_trial']} call(s), {row['primary_adapter']}, "
            f"{len(row['secondary_adapters'])} secondary check(s); "
            f"parity {'configured' if row['parity_configured'] else 'not configured'}."
        )
    for role, conditions in (("A", a), ("B", b)):
        lines.append(
            f"{role} limits: {conditions['max_response_bytes']:,} bytes/response, "
            f"{conditions['request_timeout_seconds']}s/request, "
            f"{conditions['max_total_calls']} total calls, "
            f"{conditions['max_total_duration_seconds']}s total duration (None = not configured)."
        )
    lines.extend(
        [
            "Common manifest and full extracted record contracts validated locally (synthetic).",
            "Protocol, discovery, correctness and policy remain pending. No server contacted.",
        ]
    )
    return "\n".join(lines) + "\n"


def _label(report: ABReport) -> str:
    titles = {
        "invalid": "Fixed correctness contract failed",
        "inconclusive": "Inconclusive reduction: observed trials varied",
        "mixed": "Mixed estimated response token changes",
        "reduced": "Lower estimated response tokens on the checked fixture",
        "increased": "Higher estimated response tokens on the checked fixture",
        "unchanged": "Unchanged estimated response tokens on the checked fixture",
    }
    return f"{report.decision.upper()} · {titles[report.outcome]}"


def _delta(row: RowReport) -> str:
    if row.delta_percent is None:
        return "n/a (zero reference)"
    return f"{row.delta_percent:+.2f}%"


def _projection(projection: Projection) -> str:
    adapter = projection.adapter + (" flattened tree" if projection.flattened_tree else "")
    name = "Primary" if projection.role == "primary" else f"Secondary {projection.index}"
    expected = projection.expected_records
    if projection.reference.state == projection.candidate.state == "passed":
        state = "both matched" if expected else "both matched expected empty collection"
    else:
        state = f"A {projection.reference.state}, B {projection.candidate.state}"
    result = (
        f"{name}: {expected:,} expected records "
        f"({projection.expected_field_slots:,} top-level field slots), {adapter}: {state}."
    )
    if not projection.expected_field_slots:
        result += " No field values claimed."
    if projection.concatenated_order == "checked":
        result += " Concatenated order checked."
    if projection.expected_page_counts is not None:
        result += " Page counts checked, not page membership."
    if projection.line_whitespace is not None:
        result += f" Line whitespace: {projection.line_whitespace}."
    return result


def _row_summary(row: RowReport) -> str:
    label = "Diagnostic estimate only: " if row.deltas_diagnostic_only else ""
    return (
        f"{label}{row.reference.response_tokens:,} → {row.candidate.response_tokens:,} "
        f"tokens ({_delta(row)}); {row.reference.response_bytes:,} → "
        f"{row.candidate.response_bytes:,} bytes."
    )


def render(report: ABReport, *, markdown: bool = False) -> str:
    heading = _label(report)
    lines = [f"# {heading}" if markdown else heading, report.reason]
    if len(report.rows) == 1:
        lines.append(_row_summary(report.rows[0]))
    if len(report.rows) > 1 or markdown:
        if len(report.rows) > 1 and any(row.deltas_diagnostic_only for row in report.rows):
            lines.append("Invalid or inconclusive comparisons are diagnostic estimates only.")
        lines += [
            "",
            "| Scenario | Size | A tokens | B tokens | Delta | A/B bytes | Outcome |",
            "|---:|---:|---:|---:|---:|---:|---|",
        ]
        lines.extend(
            f"| {r.scenario_index} | {r.size} | {r.reference.response_tokens:,} | "
            f"{r.candidate.response_tokens:,} | {r.delta_tokens:+,} ({_delta(r)}) | "
            f"{r.reference.response_bytes:,}/{r.candidate.response_bytes:,} | {r.outcome} |"
            for r in report.rows
        )
        if markdown:
            # GFM/commonmark table extensions consume subsequent nonblank
            # lines as body rows, even when they have no pipe separators.
            lines.append("")
    for r in report.rows:
        prefix = f"Scenario {r.scenario_index}, size {r.size}: " if len(report.rows) > 1 else ""
        lines.extend(prefix + _projection(projection) for projection in r.projections)
        if r.parity_reference.state == "not_configured":
            if all(p.adapter != "structured_json" for p in r.projections):
                lines.append(prefix + "Structured channel not independently verified.")
            else:
                lines.append(prefix + "Text/structured parity not configured.")
        else:
            lines.append(
                prefix + f"Text/structured parity: A {r.parity_reference.state}, "
                f"B {r.parity_candidate.state}."
            )
        if r.outcome == "inconclusive":
            lines.append(
                prefix + f"A token range {r.reference.response_tokens_min:,}–"
                f"{r.reference.response_tokens_max:,}; B {r.candidate.response_tokens_min:,}–"
                f"{r.candidate.response_tokens_max:,}. Content or size varied within a side."
            )
        for projection in r.projections:
            for role, obs in (("A", projection.reference), ("B", projection.candidate)):
                if obs.errors:
                    name = (
                        "primary"
                        if projection.role == "primary"
                        else f"secondary {projection.index}"
                    )
                    lines.append(prefix + f"{role} {name}: {', '.join(obs.errors)}.")
        for role, parity in (("A", r.parity_reference), ("B", r.parity_candidate)):
            if parity.errors:
                lines.append(prefix + f"{role} parity: {', '.join(parity.errors)}.")
        configured = [
            f"{budget.name}={budget.limit} ({budget.source}, {budget.state})"
            for budget in r.policy
            if budget.state != "not_configured"
        ]
        if configured:
            lines.append(prefix + "B policy: " + "; ".join(configured) + ".")
        if not r.reference.historical_absolute_budget_passed:
            lines.append(
                prefix
                + "A historical absolute budget failed; not decisive: "
                + ", ".join(r.reference.historical_absolute_budget_violations)
                + "."
            )
    trials = report.rows[0].reference.trials
    if trials == 1:
        lines.append("One observation per side; not evidence of repeatability.")
    else:
        lines.append(
            f"{trials} measured trial(s) per side; stability is within each observed side only."
        )
    if (
        not report.conditions["server_version_identical"]
        or not report.conditions["catalog_identical"]
    ):
        lines.append("Server version or catalog differed; catalog estimates are separate.")
    a, b = report.conditions["reference"], report.conditions["candidate"]
    if a != b:
        lines.append("Operational limits differ between sides; see their separate JSON conditions.")
    if any(
        side["recorded_max_response_bytes"] != side["max_response_bytes"]
        or side["recorded_request_timeout_seconds"] != side["request_timeout_seconds"]
        for side in (a, b)
    ):
        lines.append("Current operational limits differ from recorded measurement limits.")
    lines += [
        "Local estimated serialized SDK response tokens. Only selected extracted records are "
        "checked; provider usage and full response equality are unknown.",
        f"Profile: {report.profile['profile_id']}; {report.profile['encoding']}; "
        f"SDK {report.profile['sdk_version']}; protocol {report.profile['protocol_version']}.",
        f"Current B policy: {report.candidate_policy_state}; requested reduction: "
        f"{report.reduction_goal_state}. Private evidence includes configured arguments; "
        "synthetic fixtures only.",
    ]
    return "\n".join(lines) + "\n"
