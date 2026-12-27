"""PR report from the enforced check view. Never render raw CLI or artifact text."""

import re
from collections import defaultdict

from ._transparency import (
    _PUBLIC_ERRORS,
    ProjectionView,
    SizeView,
    VerificationExplanation,
)
from .models import InspectionError


def _label(text: str) -> str:
    # Match the entire public config label. Never repair arbitrary values into labels.
    return text if re.fullmatch(r"[a-zA-Z0-9._-]{1,80}", text) else "redacted"


def _errors(trials: tuple[tuple[str, ...], ...], row: SizeView) -> str:
    def public(code: str) -> str:
        prefix = ""
        if code.startswith("check:"):
            name, _, code = code[6:].partition(":")
            if not any(p.role == "secondary" and p.name == name for p in row.projections):
                return "unknown"
            prefix = f"check:{_label(name)}:"
        return prefix + (code if code in _PUBLIC_ERRORS else "unknown")

    by_code: dict[str, list[int]] = defaultdict(list)
    for index, errors in enumerate(trials, 1):
        for diagnostic in dict.fromkeys(map(public, errors)):
            by_code[diagnostic].append(index)
    return (
        ", ".join(
            f"`{code}` (trial {', '.join(map(str, indices))})" for code, indices in by_code.items()
        )
        or "none"
    )


def _number(value: float | None) -> str:
    return str(value) if value is not None else "n/a"


def _row(row: SizeView) -> str:
    delta = f"{row.delta_tokens:+d}" if row.delta_tokens is not None else "n/a"
    pct = f"{row.delta_percent:+.2f}%" if row.delta_percent is not None else "n/a"
    verdict = "PASS" if row.passed else "FAIL · " + ", ".join(row.failure_reasons)
    return (
        f"| {row.size} | {verdict} | "
        f"{_number(row.baseline_tokens)} → {_number(row.current_tokens)} "
        f"| {delta} ({pct}) | {_number(row.baseline_returned_count)} → "
        f"{_number(row.current_returned_count)} | {_number(row.baseline_valid_count)} → "
        f"{_number(row.current_valid_count)} | {_number(row.baseline_per_useful)} → "
        f"{_number(row.current_per_useful)} |"
    )


def _projection(proj: ProjectionView) -> list[str]:
    def counts(values: tuple[int, ...]) -> str:
        if not values:
            return "n/a"
        if min(values) == max(values):
            return f"{values[0]} × {len(values)}" if len(values) > 1 else str(values[0])
        return ", ".join(map(str, values))

    role = "Primary" if proj.role == "primary" else f"Secondary `{_label(proj.name)}`"
    lines = [
        f"- **{role}** · `{proj.adapter}` · `{proj.overall_state}` · records by trial "
        f"{counts(proj.baseline_trial_counts)} → {counts(proj.current_trial_counts)}"
    ]
    groups: dict[str, list[str]] = defaultdict(list)
    for prop in proj.properties:
        state = prop.state
        if prop.baseline_state != prop.current_state:
            key = f"{prop.baseline_state} → {prop.current_state}"
        else:
            key = state
        name = prop.name
        if name == "exact_records" and state != "not_configured":
            name += f" ({proj.exact_records_mode})"
        groups[key].append(f"`{name}`")
    for key, names in groups.items():
        lines.append(f"  - {key} · {', '.join(names)}")
    return lines


def _details(row: SizeView) -> list[str]:
    # Only the cost interpretation and numeric budget descriptions are generated
    # exclusively from engine constants and numbers. Property detail, tool names,
    # revision strings and method headers may contain private configuration.
    lines = [
        f"{row.call_count} call(s) per trial",
        "",
    ]
    limits = [f"`{b.name}` · {b.state} · `{b.detail}`" for b in row.budgets if b.limit is not None]
    lines.extend(f"- {limit}" for limit in limits or ["No token limits configured."])
    lines.append(f"- Baseline errors · {_errors(row.baseline_trial_errors, row)}")
    lines.append(f"- Current errors · {_errors(row.current_trial_errors, row)}")
    for proj in row.projections:
        lines.extend(_projection(proj))
        if len(row.projections) > 2 and proj.role == "secondary" and proj.scope_note:
            lines.append(f"  - Scope · {proj.scope_note}.")
    return [*lines, ""]


def render(view: VerificationExplanation) -> str:
    """Render a complete decision only. No decisions or deltas are recomputed here."""
    if view.mode != "check" or view.passed is None:
        raise InspectionError("config", "Markdown requires a completed workload check.")
    verdict = "PASS (exit 0)" if view.passed else "FAIL (exit 1)"
    reasons = dict.fromkeys(
        code for sc in view.scenarios for row in sc.sizes for code in row.failure_reasons
    )
    reason = (
        "All configured assertions and budget policies passed."
        if view.passed
        else ", ".join(f"`{code}`" for code in reasons)
    )
    lines = [
        f"## MCPBudget · {verdict}",
        "",
        reason,
        "",
        "Baseline → current · median tokens and returned records · minimum valid records.",
        "",
    ]
    for sc in view.scenarios:
        lines.extend(
            [
                f"### `{_label(sc.name)}`",
                "",
                "| Size | Check | Tokens | Δ (%) | Returned | Valid | Tokens / useful |",
                "| ---: | :--- | ---: | ---: | ---: | ---: | ---: |",
                *(_row(row) for row in sc.sizes),
                "",
            ]
        )
        for row in sc.sizes:
            # Always visible, including reductions with unchecked completeness.
            lines.extend([f"**Size {row.size}** · {row.cost_note}", ""])
            if row.passed:
                lines.extend(
                    ["<details>", f"<summary>Size {row.size} · checks and limits</summary>", ""]
                )
            lines.extend(_details(row))
            if row.passed:
                lines.extend(["</details>", ""])
    tokenizer = view.tokenizer or ""
    if not re.fullmatch(r"tiktoken/[a-zA-Z0-9.+-]+", tokenizer):
        tokenizer = "n/a"
    lines.extend(
        ["### Measurement", "", f"- Tokenizer · `{tokenizer}` · `{_label(view.encoding or '')}`"]
    )
    if view.sdk_or_protocol_differs:
        lines.append("- SDK or protocol versions differ. Serialization may differ.")
    if any(m and m.synthetic for m in (view.baseline_method, view.current_method)):
        lines.append("- Includes synthetic measurements.")
    lines.extend(f"- {note}" for note in view.boundaries)
    return "\n".join([*lines, "", "<!-- mcpbudget:complete -->", ""])
