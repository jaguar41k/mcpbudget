"""Offline, argument-redacted presentation of the compiled workload plan."""

from dataclasses import asdict
from pathlib import Path
from typing import Any

from . import suite
from .assertions import AssertionSpec, ExtractConfig
from .models import InspectionError


def _check_description(
    role: suite.CheckRole, name: str, extract: ExtractConfig, spec: AssertionSpec
) -> dict[str, Any]:
    active = {
        "count": spec.expected_count is not None,
        "unique_ids": spec.unique_ids,
        "required_fields": bool(spec.required_fields),
        "expected_ids": spec.expected_ids is not None,
        "expected_values": spec.expected_values is not None,
        "exact_records": spec.exact_records is not None,
        "cross_page_unique": spec.cross_page_unique,
        "expected_total_ids": spec.expected_total_ids is not None,
        "expected_page_counts": spec.expected_page_counts is not None,
    }
    return {
        "name": name,
        "role": role,
        "adapter": extract.adapter,
        "active": [check for check, enabled in active.items() if enabled],
        "expected_count": spec.expected_count,
        "expected_page_counts": spec.expected_page_counts,
        "line_whitespace": extract.line_whitespace if extract.adapter == "text_lines" else None,
        "trailing_size_active": bool(extract.prefix_tags) and extract.trailing_size,
        "exact_records_mode": spec.exact_records_mode,
    }


def _scope(
    plan: suite.WorkloadExecutionPlan, scenario: suite.PlannedScenario, show_arguments: bool
) -> dict[str, Any]:
    sizes: list[dict[str, Any]] = []
    primary = scenario.extract
    pages = 0
    checks = 0
    for size in scenario.size_plans:
        descriptions = [
            _check_description("primary", "primary", primary, size.assertions),
            *(
                _check_description("secondary", check.name, check.extract, check.assertions)
                for check in size.secondary_checks
            ),
        ]
        if scenario.require_text_structured_equivalence:
            descriptions[0]["active"].append("text_structured_equivalence")
        checks += sum(len(description["active"]) for description in descriptions)
        pages += size.call_count
        data = {"size": size.size, "pages": size.call_count, "checks": descriptions}
        if show_arguments:
            data["ordered_arguments"] = list(size.materialize_calls())
        sizes.append(data)
    return {
        "scenario": scenario.name,
        "tool": scenario.tool,
        "extract_fingerprint": scenario.extract_fingerprint,
        "assert_fingerprint": scenario.assert_fingerprint,
        "workload_sizes": len(sizes),
        "pages": pages,
        "estimated_calls": _calls(pages, plan),
        "active_assertions": checks,
        "sizes": sizes,
    }


def _calls(pages: int, plan: suite.WorkloadExecutionPlan) -> dict[str, int]:
    return {
        "measured": pages * plan.repetitions,
        "warmup": pages * plan.warmup_runs,
        "total": pages * (plan.repetitions + plan.warmup_runs),
    }


def compile_report(
    path: Path, *, strict: bool, show_arguments: bool
) -> tuple[dict[str, Any], suite.WorkloadExecutionPlan | None]:
    result: dict[str, Any] = {
        "kind": "workload_plan",
        "plan_version": 1,
        "strict": strict,
        "server_verified": False,
        "call_kind": "tools/call",
        "arguments_included": False,
    }
    try:
        plan, _ = suite.prepare_workload(path)
    except InspectionError as error:
        issue = (
            error.issue
            if isinstance(error, suite.PlanRejected)
            else suite.PlanIssue(
                "config.invalid",
                "error",
                error.message,
                "Check the local TOML and its referenced manifest.",
            )
        )
        result.update(
            valid=False,
            issues=[asdict(issue)],
            error={"code": error.code, "message": error.message},
        )
        return result, None

    scopes = [_scope(plan, scenario, show_arguments) for scenario in plan.scenarios]
    pages = sum(scope["pages"] for scope in scopes)
    problems = suite.blocking_plan_issues(plan, strict=strict)
    connection = plan.connection.thaw()
    result.update(
        valid=not problems,
        arguments_included=show_arguments,
        fixture_id=plan.fixture_id,
        fixture_fingerprint=plan.fixture_fingerprint,
        transport=plan.transport,
        tokenizer_encoding=plan.encoding,
        scenario_count=len(scopes),
        workload_sizes=sum(scope["workload_sizes"] for scope in scopes),
        pages=pages,
        repetitions=plan.repetitions,
        warmup_runs=plan.warmup_runs,
        estimated_calls=_calls(pages, plan),
        active_assertions=sum(scope["active_assertions"] for scope in scopes),
        limits={
            "server_timeout_seconds": connection.timeout_seconds,
            "discovery_max_pages": connection.max_pages,
            "request_timeout_seconds": plan.request_timeout_seconds,
            "max_response_bytes": plan.max_response_bytes,
            "max_total_calls": plan.max_total_calls,
            "max_total_duration_seconds": plan.max_total_duration_seconds,
        },
        scenarios=scopes,
        issues=[asdict(issue) for issue in plan.issues],
    )
    return result, plan


def report(path: Path, *, strict: bool, show_arguments: bool) -> dict[str, Any]:
    return compile_report(path, strict=strict, show_arguments=show_arguments)[0]


def _check_label(role: str, name: str) -> str:
    return "primary check" if role == "primary" else f"secondary check '{name}'"


def render(result: dict[str, Any]) -> str:
    state = "accepted" if result["valid"] else "rejected"
    strict = " (strict)" if result["strict"] else ""
    lines = [f"Local workload plan {state}{strict}. MCP server not contacted or verified."]
    if "estimated_calls" in result:
        totals = result["estimated_calls"]
        lines.append(
            f"{result['scenario_count']} scenarios, {result['workload_sizes']} sizes, "
            f"{result['pages']} pages, {result['active_assertions']} active assertions."
        )
        lines.append(
            f"Planned tools/call: {totals['measured']} measured + {totals['warmup']} warmup "
            f"= {totals['total']} total (excludes startup/discovery)."
        )
        limits = result["limits"]
        if limits["max_total_calls"] is not None:
            lines.append(f"Call budget: {limits['max_total_calls']}.")
        if limits["max_total_duration_seconds"] is not None:
            lines.append(f"Duration budget: {limits['max_total_duration_seconds']} seconds.")
        for item in result["scenarios"]:
            lines.append(
                f"  {item['scenario']} ({item['tool']}): sizes "
                f"{', '.join(str(row['size']) for row in item['sizes'])}; "
                f"{item['pages']} pages, {item['estimated_calls']['total']} calls"
            )
            checks = item["sizes"][0]["checks"]
            if len(checks) > 1:
                lines.append("    " + ", ".join(_check_label(c["role"], c["name"]) for c in checks))
    issues = sorted(
        result["issues"], key=lambda item: {"error": 0, "warning": 1, "info": 2}[item["severity"]]
    )
    for issue in issues[:16]:
        where = f" {issue['scenario']}" if issue["scenario"] is not None else ""
        if issue["size"] is not None:
            where += f"@{issue['size']}"
        if issue["role"] is not None:
            where += " " + _check_label(issue["role"], issue["check"])
        lines.append(
            f"{issue['severity'].upper()} {issue['code']}{where}: "
            f"{issue['message']} {issue['hint']}"
        )
    if len(issues) > 16:
        lines.append(f"{len(issues) - 16} more issues; use --json for the complete list.")
    return "\n".join(lines)
