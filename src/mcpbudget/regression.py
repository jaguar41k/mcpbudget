"""Pure catalog comparisons and budget decisions. No transport, filesystem or UI."""

from dataclasses import dataclass
from fractions import Fraction
from typing import Literal

from .config import Budgets, ToolBudget
from .models import InspectionError
from .snapshots import Snapshot

Status = Literal["added", "removed", "changed", "unchanged"]


@dataclass(frozen=True)
class Delta:
    baseline: int | None
    current: int | None
    delta: int
    percent: float | None

    @classmethod
    def between(cls, before: int | None, after: int | None) -> "Delta":
        change = (after or 0) - (before or 0)
        relative = 100 * change / before if before and after is not None else None
        return cls(before, after, change, relative)


@dataclass(frozen=True)
class ToolChange:
    name: str
    status: Status
    definition: Delta
    input_schema: Delta
    output_schema: Delta


@dataclass(frozen=True)
class Violation:
    tool: str | None
    metric: str
    policy: str
    limit: int | float | None
    actual: int | float | None


@dataclass(frozen=True)
class Comparison:
    server_id: str
    baseline_revision: str | None
    current_revision: str | None
    encoding: str
    catalog: Delta
    tools: list[ToolChange]
    violations: list[Violation]
    passed: bool


def ensure_compatible(before: Snapshot, after: Snapshot) -> None:
    for key in (
        "snapshot_version",
        "server_id",
        "fixture_id",
        "protocol_version",
        "transport",
        "tokenizer",
        "encoding",
        "serialization",
        "measurement",
        "sdk_version",
    ):
        if getattr(before, key) != getattr(after, key):
            raise InspectionError(
                "incompatible", f"Snapshots differ in {key}. Regenerate with matching settings."
            )
    if before.server_name and after.server_name and before.server_name != after.server_name:
        raise InspectionError("incompatible", "Snapshots identify different MCP server names.")


def _growth(change: Delta, limits: ToolBudget, metric: str, tool: str | None) -> list[Violation]:
    failures: list[Violation] = []
    if change.delta <= 0 or change.baseline is None:
        return failures
    absolute = limits.max_growth_tokens
    if absolute is not None and change.delta > absolute:
        failures.append(Violation(tool, metric, "max_growth_tokens", absolute, change.delta))
    percent = limits.max_growth_percent
    # Compare before rounding. Positive growth from zero exceeds any finite relative cap.
    if percent is not None and 100 * change.delta > change.baseline * Fraction(str(percent)):
        failures.append(Violation(tool, metric, "max_growth_percent", percent, change.percent))
    return failures


def _allowed(rule: bool | list[str], name: str) -> bool:
    return rule if isinstance(rule, bool) else name in rule


def _evaluate(catalog: Delta, changes: list[ToolChange], policy: Budgets) -> list[Violation]:
    policy.require_policy()
    if policy.tools.keys() - {row.name for row in changes}:
        raise InspectionError("config", "A tool override matches neither catalog. Check its name.")
    failures: list[Violation] = []
    limit = policy.total_schema_tokens
    if limit is not None and catalog.current is not None and catalog.current > limit:
        failures.append(Violation(None, "catalog", "total_schema_tokens", limit, catalog.current))
    failures.extend(_growth(catalog, policy, "catalog", None))
    for row in changes:
        name = row.name
        if row.status == "removed":
            if not _allowed(policy.allow_removals, name):
                failures.append(Violation(name, "removed", "allow_removals", None, None))
            continue
        limits = policy.limits_for(name)
        cost = row.definition.current
        if limits.tool_tokens is not None and cost is not None and cost > limits.tool_tokens:
            failures.append(Violation(name, "definition", "tool_tokens", limits.tool_tokens, cost))
        if row.status == "added":
            if not _allowed(policy.allow_additions, name):
                failures.append(Violation(name, "added", "allow_additions", None, None))
            continue
        failures.extend(_growth(row.definition, limits, "definition", name))
        failures.extend(_growth(row.input_schema, limits, "input_schema", name))
        failures.extend(_growth(row.output_schema, limits, "output_schema", name))
    return failures


def compare(before: Snapshot, after: Snapshot, policy: Budgets | None = None) -> Comparison:
    """Compare by exact name. Missing tools have no measured value on the absent side."""
    ensure_compatible(before, after)
    catalog = Delta.between(before.total_schema_tokens, after.total_schema_tokens)
    old = {tool.name: tool for tool in before.tools}
    new = {tool.name: tool for tool in after.tools}
    changes = []
    for name in sorted(old.keys() | new.keys()):
        left, right = old.get(name), new.get(name)
        status: Status
        if left is None:
            status = "added"
        elif right is None:
            status = "removed"
        else:
            status = "unchanged" if left == right else "changed"
        changes.append(
            ToolChange(
                name,
                status,
                Delta.between(left.tokens if left else None, right.tokens if right else None),
                Delta.between(
                    left.input_schema_tokens if left else None,
                    right.input_schema_tokens if right else None,
                ),
                Delta.between(
                    left.output_schema_tokens if left else None,
                    right.output_schema_tokens if right else None,
                ),
            )
        )
    failures = _evaluate(catalog, changes, policy) if policy is not None else []
    return Comparison(
        before.server_id,
        before.revision or before.server_version,
        after.revision or after.server_version,
        before.encoding,
        catalog,
        changes,
        failures,
        not failures,
    )
