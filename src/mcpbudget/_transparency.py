"""Shared verification-transparency presentation model for plan and check --explain.

Consumes the compiled WorkloadExecutionPlan, _plan_report check descriptors,
verified format-2 WorkloadBaseline evidence, and suite.compare_workloads results
without introducing a second assertion evaluator or budget calculator.

Privacy boundary: never renders server commands, URLs, resolved tool arguments,
manifest paths or contents, expected record/field values, or raw response bodies.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import Any, Literal

from . import _plan_report, suite
from ._coverage import OrderCoverage, order_coverage
from .assertions import AssertionSpec, ExtractConfig, _extract_id
from .models import InspectionError

PropertyState = Literal[
    "configured",
    "not_configured",
    "verified",
    "failed",
    "insufficient_evidence",
]

BudgetKey = Literal[
    "max_response_tokens",
    "max_growth_tokens",
    "max_growth_percent",
    "max_tokens_per_useful_result",
]

_KNOWN_RECORD_ERRORS = frozenset(
    {
        "count",
        "page_counts",
        "missing_ids",
        "duplicates",
        "ids_or_order",
        "missing_or_extra_ids",
        "missing_fields",
        "expected_values",
        "exact_records",
        "cross_page_duplicates",
        "cross_page_completeness",
    }
)


_PUBLIC_ERRORS = _KNOWN_RECORD_ERRORS | {
    "channel:missing_structured_content",
    "channel:missing_text_content",
    "channel:text_invalid_json",
    "channel:text_structured_divergence",
    "extract:expected_array",
    "extract:expected_object_records",
    "extract:invalid_json",
    "extract:invalid_tree",
    "extract:missing_path",
    "extract:missing_size_column",
    "extract:missing_structured_content",
    "extract:missing_text_content",
    "extract:tree_metadata_collision",
    "extract:unmatched_line",
}


def _public_error(code: str) -> str:
    return code if code in _PUBLIC_ERRORS else "unknown"


@dataclass(frozen=True, slots=True)
class _ValueCoverage:
    """Shared plan/check coverage of value, ordering and uniqueness rules without raw values."""

    expected_values_configured: bool
    expected_values_field_count: int
    exact_records_configured: bool
    exact_records_mode: Literal["listed_fields", "full"]
    exact_records_total: int
    exact_records_with_fields: int
    exact_records_empty: int
    exact_records_total_fields: int
    exact_id_slots: int
    exact_valid_id_slots: int
    constant_has_id: bool
    constant_valid_id: bool
    implicit_unique: bool
    order: OrderCoverage

    @property
    def has_expected_values_fields(self) -> bool:
        return self.expected_values_configured and self.expected_values_field_count > 0

    @property
    def has_exact_record_fields(self) -> bool:
        return self.exact_records_configured and self.exact_records_total_fields > 0

    @property
    def exact_records_all_empty_templates(self) -> bool:
        return (
            self.exact_records_configured
            and self.exact_records_total > 0
            and self.exact_records_with_fields == 0
        )

    @property
    def exact_records_partial_templates(self) -> bool:
        return (
            self.exact_records_configured
            and self.exact_records_with_fields > 0
            and self.exact_records_empty > 0
        )

    @property
    def checks_any_field_values(self) -> bool:
        return self.has_expected_values_fields or self.has_exact_record_fields


@dataclass(frozen=True, slots=True)
class PropertyView:
    name: str
    state: PropertyState
    detail: str
    baseline_state: PropertyState | None = None
    current_state: PropertyState | None = None
    error_codes: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class ProjectionView:
    role: suite.CheckRole
    name: str
    adapter: str
    channel_scope: str
    exact_records_mode: Literal["listed_fields", "full"]
    properties: tuple[PropertyView, ...]
    unchecked_properties: tuple[str, ...]
    boundary_notes: tuple[str, ...]
    baseline_records: str | None = None
    current_records: str | None = None
    overall_state: PropertyState | None = None
    empty_result: bool = False
    baseline_trial_counts: tuple[int, ...] = ()
    current_trial_counts: tuple[int, ...] = ()
    expected_count: int | None = None
    value_coverage: _ValueCoverage | None = None

    @property
    def verified_properties(self) -> frozenset[str]:
        return frozenset(p.name for p in self.properties if p.state == "verified")

    @property
    def scope_note(self) -> str | None:
        if self.overall_state in (None, "failed"):
            return None
        return _projection_note(self)

    @property
    def matched_expected_empty(self) -> bool:
        return (
            self.expected_count == 0
            and self.empty_result
            and any(p.name == "record_count" and p.state == "verified" for p in self.properties)
        )


@dataclass(frozen=True, slots=True)
class SecondarySummary:
    """Disjoint outcomes. Expected zero verifies the count, never unseen values."""

    verified_nonempty: int
    expected_empty: int
    insufficient_evidence: int
    failed: int

    @property
    def total(self) -> int:
        return (
            self.verified_nonempty + self.expected_empty + self.insufficient_evidence + self.failed
        )


@dataclass(frozen=True, slots=True)
class CatalogView:
    baseline_tokens: int
    current_tokens: int
    delta_tokens: int
    delta_percent: float | None
    identical: bool


@dataclass(frozen=True, slots=True)
class MethodView:
    revision: str | None
    synthetic: bool
    sdk_version: str
    protocol_version: str
    mcpbudget_version: str


ProjectionScope = Literal[
    "failed",
    "empty",
    "no_assertions",
    "structural",
    "constant",
    "listed",
    "listed_partial",
    "full",
    "full_partial",
    "empty_objects",
]


@dataclass(frozen=True, slots=True)
class BudgetItemView:
    name: BudgetKey
    state: PropertyState
    limit: int | float | None
    detail: str


@dataclass(frozen=True, slots=True)
class SizeView:
    size: int
    call_count: int
    projections: tuple[ProjectionView, ...]
    budgets: tuple[BudgetItemView, ...] = ()
    passed: bool | None = None
    baseline_correct: bool | None = None
    current_correct: bool | None = None
    budget_passed: bool | None = None
    failure_reasons: tuple[str, ...] = ()
    baseline_tokens: int | None = None
    current_tokens: int | None = None
    delta_tokens: int | None = None
    delta_percent: float | None = None
    baseline_bytes: int | None = None
    current_bytes: int | None = None
    delta_bytes: int | None = None
    baseline_per_useful: float | None = None
    current_per_useful: float | None = None
    delta_per_useful: float | None = None
    baseline_trials_summary: str | None = None
    current_trials_summary: str | None = None
    overall_passed: bool | None = None
    baseline_returned_count: int | None = None
    current_returned_count: int | None = None
    baseline_valid_count: int | None = None
    current_valid_count: int | None = None
    baseline_errors: tuple[str, ...] = ()
    current_errors: tuple[str, ...] = ()
    budget_violations: tuple[str, ...] = ()
    baseline_trial_errors: tuple[tuple[str, ...], ...] = ()
    current_trial_errors: tuple[tuple[str, ...], ...] = ()

    @property
    def primary_scope(self) -> ProjectionScope | None:
        return _projection_scope(self.projections[0]) if self.passed is not None else None

    @property
    def secondary_summary(self) -> SecondarySummary | None:
        return _secondary_summary(self.projections[1:]) if self.passed is not None else None

    @property
    def cost_note(self) -> str | None:
        return _cost_interpretation(self) if self.passed is not None else None


@dataclass(frozen=True, slots=True)
class ScenarioView:
    name: str
    tool: str
    budget_source: str
    configured_budgets: tuple[BudgetItemView, ...]
    sizes: tuple[SizeView, ...]


@dataclass(frozen=True, slots=True)
class VerificationExplanation:
    mode: Literal["plan", "check"]
    strict: bool
    valid: bool | None
    passed: bool | None
    server_id: str | None
    fixture_id: str | None
    transport: str | None
    encoding: str | None
    header_lines: tuple[str, ...]
    scenarios: tuple[ScenarioView, ...]
    issues: tuple[dict[str, Any], ...]
    boundaries: tuple[str, ...]
    catalog: CatalogView | None = None
    baseline_method: MethodView | None = None
    current_method: MethodView | None = None
    tokenizer: str | None = None

    @property
    def sdk_or_protocol_differs(self) -> bool | None:
        base, current = self.baseline_method, self.current_method
        return _methods_differ(base, current) if base and current else None


def _methods_differ(base: MethodView, current: MethodView) -> bool:
    return (
        base.sdk_version != current.sdk_version or base.protocol_version != current.protocol_version
    )


@dataclass(frozen=True, slots=True)
class _SideObservation:
    state: PropertyState
    detail: str
    error_codes: tuple[str, ...] = ()


def _value_coverage(spec: AssertionSpec) -> _ValueCoverage:
    ev_configured = spec.expected_values is not None
    ev_fields = len(spec.expected_values) if spec.expected_values is not None else 0
    er_configured = spec.exact_records is not None
    records = spec.exact_records or []
    with_fields = sum(1 for rec in records if rec)
    empty = len(records) - with_fields
    total_fields = sum(len(rec) for rec in records)

    return _ValueCoverage(
        implicit_unique=(
            not spec.unique_ids
            and spec.requires_unique_ids()
            and not spec.ordered
            and er_configured
        ),
        order=order_coverage(spec),
        expected_values_configured=ev_configured,
        expected_values_field_count=ev_fields,
        exact_records_configured=er_configured,
        exact_records_mode=spec.exact_records_mode,
        exact_records_total=len(records),
        exact_records_with_fields=with_fields,
        exact_records_empty=empty,
        exact_records_total_fields=total_fields,
        exact_id_slots=sum(spec.id_field in record for record in records),
        exact_valid_id_slots=sum(
            _extract_id(record, spec.id_field) is not None for record in records
        ),
        constant_has_id=spec.id_field in (spec.expected_values or {}),
        constant_valid_id=_extract_id(spec.expected_values or {}, spec.id_field) is not None,
    )


def _format_limit(value: int | float) -> str:
    """Losslessly format integer and binary64 float limits without 6-digit :g rounding.

    Matches suite.py, which compares exact integers directly and passes ``str(float_limit)``
    (shortest round-trip decimal representation) to ``Fraction``.
    """
    if isinstance(value, int) and not isinstance(value, bool):
        return str(value)
    return str(value)


def _format_optional_num(value: float | None) -> str:
    return _format_limit(value) if value is not None else "n/a"


def _format_observed_ratio(
    displayed: float, numerator: int, denominator: int, *, suffix: str = ""
) -> str:
    """Show exact numerator/denominator ratio and explicitly mark rounded 2-decimal displays."""
    scale = 10_000 if suffix == "%" else 100
    is_exact = denominator > 0 and (numerator * scale) % denominator == 0
    if suffix == "%":
        disp_text = f"{displayed:+.2f}%"
        ratio_text = f"{numerator:+d}/{denominator} exact"
    else:
        disp_text = _format_limit(displayed)
        ratio_text = f"{numerator}/{denominator} exact"
    if is_exact:
        return f"{disp_text} ({ratio_text})"
    return f"~{disp_text} rounded ({ratio_text})"


def _channel_scope(extract: ExtractConfig) -> str:
    if extract.adapter == "structured_json":
        return "structuredContent"
    if extract.adapter == "text_json":
        return "content[].text (JSON)"
    return "content[].text (lines)"


def _extraction_config_detail(extract: ExtractConfig) -> str:
    parts = [f"adapter={extract.adapter}", f"channel={_channel_scope(extract)}"]
    if extract.adapter in ("structured_json", "text_json"):
        if extract.path:
            parts.append(f"path={len(extract.path)} segment(s) (names omitted)")
        else:
            parts.append("path=<root>")
        if extract.flatten_children is not None:
            parts.append("flatten_children=configured (no-overwrite; name omitted)")
    else:
        parts.append(f"line_whitespace={extract.line_whitespace}")
        if extract.prefix_tags:
            parts.append(f"prefix_tags={len(extract.prefix_tags)}")
            parts.append(f"trailing_size={'active' if extract.trailing_size else 'off'}")
    return "; ".join(parts)


def _configured_budget_views(budget: suite.WorkloadBudget) -> tuple[BudgetItemView, ...]:
    items: list[BudgetItemView] = []
    specs: tuple[tuple[BudgetKey, int | float | None, str], ...] = (
        ("max_response_tokens", budget.max_response_tokens, "median response tokens cap"),
        ("max_growth_tokens", budget.max_growth_tokens, "token growth cap vs baseline"),
        ("max_growth_percent", budget.max_growth_percent, "percent growth cap vs baseline"),
        (
            "max_tokens_per_useful_result",
            budget.max_tokens_per_useful_result,
            "cap per valid record (fails closed if undefined)",
        ),
    )
    for key, limit, desc in specs:
        if limit is None:
            items.append(BudgetItemView(key, "not_configured", None, f"no limit set ({desc})"))
        else:
            unit = "%" if key == "max_growth_percent" else ""
            items.append(
                BudgetItemView(
                    key, "configured", limit, f"limit={_format_limit(limit)}{unit} ({desc})"
                )
            )
    return tuple(items)


def _budget_source_label(
    default_budget: suite.WorkloadBudget, override: suite.WorkloadBudget | None
) -> str:
    if override is not None and override.model_dump(exclude_none=True):
        return "scenario override merged with [budgets]"
    if not default_budget.model_dump(exclude_none=True):
        return "none configured"
    return "default [budgets]"


def _format_trial_counts(counts: list[int], *, valid: int | None = None) -> str:
    lo, hi = min(counts), max(counts)
    count_str = str(lo) if lo == hi else f"{lo}..{hi}"
    if valid is not None:
        return f"returned={count_str}, min_valid={valid} ({len(counts)} trial(s))"
    return f"observed={count_str} ({len(counts)} trial(s))"


def _format_trial_stability(row: suite._SizeResult) -> str:
    if row.deterministic_across_trials:
        stability = "deterministic"
    elif row.size_stable_across_trials:
        stability = "size-stable, content varied"
    else:
        stability = f"varied ({row.response_tokens_min}..{row.response_tokens_max} tok)"
    failing = sum(1 for trial in row.trials if trial.errors)
    return f"{row.sample_count}/{row.sample_count} measured ({stability}; {failing} failing)"


def _format_failing_trials(trial_hits: list[tuple[int, list[str]]], total_trials: int) -> str:
    codes = list(dict.fromkeys(_public_error(code) for _, errs in trial_hits for code in errs))
    if len(trial_hits) == total_trials:
        return f"{total_trials}/{total_trials} trials: {', '.join(codes)}"
    trials_str = ",".join(str(idx) for idx, _ in trial_hits)
    return f"{len(trial_hits)}/{total_trials} trials (trial {trials_str}): {', '.join(codes)}"


def _projection_boundary_notes(
    role: suite.CheckRole,
    extract: ExtractConfig,
    spec: AssertionSpec,
    coverage: _ValueCoverage,
    *,
    require_channel_eq: bool,
    empty_result: bool,
) -> tuple[str, ...]:
    notes: list[str] = []

    checks_ids = spec.expected_ids is not None or spec.expected_total_ids is not None
    if checks_ids:
        notes.append("Expected ID rules compare identifiers independently of other field values.")
    if not coverage.checks_any_field_values:
        if coverage.exact_records_all_empty_templates and coverage.exact_records_mode == "full":
            notes.append(
                f"exact_records uses mode=full with {coverage.exact_records_total} empty "
                "template(s) ({}): checks exact empty top-level key set (0 keys per record) "
                "with NO field values to compare; raw wire bytes, omitted _meta, and unchecked "
                "channels remain outside this check."
            )
        elif coverage.exact_records_all_empty_templates:
            notes.append(
                f"exact_records uses mode=listed_fields with {coverage.exact_records_total} empty "
                "template(s) ({}): checks record length only; field values and JSON types are "
                "NOT checked, so equal-size value or type substitutions (for example 1 -> 9 or "
                "1 -> true) are not detected."
            )
        elif coverage.expected_values_configured and coverage.expected_values_field_count == 0:
            notes.append(
                "expected_values is empty ({}): checks NO field values; field presence and unique "
                "IDs do not detect equal-size value or type substitutions (for example 1 -> 9 or "
                "1 -> true)."
            )
        elif checks_ids:
            notes.append("Non-ID field values and their JSON types are NOT checked.")
        else:
            notes.append(
                "Field values and JSON types are NOT checked on this projection; field presence "
                "and unique IDs do not detect equal-size value or type substitutions "
                "(for example 1 -> 9 or 1 -> true)."
            )
    else:
        if coverage.has_expected_values_fields and not coverage.has_exact_record_fields:
            notes.append(
                f"expected_values checks {coverage.expected_values_field_count} constant field "
                "rule(s) with strict JSON types across every record; other record fields are "
                "unchecked unless exact_records is also configured."
            )
        if coverage.exact_records_partial_templates:
            if coverage.exact_records_mode == "listed_fields":
                notes.append(
                    "exact_records has partial field coverage "
                    f"({coverage.exact_records_with_fields}/{coverage.exact_records_total} "
                    f"templates constrain fields; {coverage.exact_records_empty}/"
                    f"{coverage.exact_records_total} empty templates check no fields) in "
                    "mode=listed_fields, where extra top-level record fields are also allowed."
                )
            else:
                notes.append(
                    "exact_records uses mode=full with partial field-value coverage "
                    f"({coverage.exact_records_with_fields}/{coverage.exact_records_total} "
                    f"templates constrain keys and values; {coverage.exact_records_empty}/"
                    f"{coverage.exact_records_total} empty templates require exact empty key "
                    "sets); raw wire bytes, omitted _meta, and unchecked channels remain outside "
                    "this check."
                )
        elif coverage.has_exact_record_fields:
            if coverage.exact_records_mode == "listed_fields":
                notes.append(
                    f"exact_records uses mode=listed_fields: listed fields across "
                    f"{coverage.exact_records_with_fields}/{coverage.exact_records_total} "
                    "templates are compared recursively with strict JSON types, while extra "
                    "top-level record fields are allowed."
                )
            else:
                notes.append(
                    f"exact_records uses mode=full: the entire top-level key set and nested "
                    f"values across {coverage.exact_records_with_fields}/"
                    f"{coverage.exact_records_total} templates must match; raw wire bytes, "
                    "omitted _meta, and unchecked channels remain outside this check."
                )
        if coverage.expected_values_configured and coverage.expected_values_field_count == 0:
            notes.append("expected_values is empty ({}) and adds no constant-field checks.")

    if spec.expected_count is None:
        notes.append(
            "Completeness is NOT checked on this projection; an empty or truncated result "
            "can satisfy per-record rules."
        )
    if empty_result:
        notes.append(
            "Zero records observed in at least one trial: no record fields or values were "
            "observed for empty trials; per-record predicates without failures are marked "
            "insufficient_evidence rather than verified."
        )
    if role == "primary" and not require_channel_eq:
        notes.append(
            f"Only {_channel_scope(extract)} is inspected by this extractor; other response "
            "channels are unchecked unless require_text_structured_equivalence = true."
        )
    return tuple(notes)


def _plan_projection_view(
    role: suite.CheckRole,
    name: str,
    extract: ExtractConfig,
    spec: AssertionSpec,
    *,
    call_count: int,
    require_channel_eq: bool,
) -> ProjectionView:
    desc = _plan_report._check_description(role, name, extract, spec)
    active_set = set(desc["active"])
    if role == "primary" and require_channel_eq:
        active_set.add("text_structured_equivalence")

    coverage = _value_coverage(spec)
    id_label = "<name omitted>"
    props: list[PropertyView] = [
        PropertyView("extraction", "configured", _extraction_config_detail(extract))
    ]

    # record_count
    if "count" in active_set and spec.expected_count is not None:
        props.append(
            PropertyView("record_count", "configured", f"expected {spec.expected_count} record(s)")
        )
    else:
        props.append(
            PropertyView(
                "record_count",
                "not_configured",
                "no expected_count configured (completeness not verified; empty or partial "
                "output allowed)",
            )
        )

    # page_counts (applicable when multi-page or explicitly configured)
    if call_count > 1 or "expected_page_counts" in active_set:
        if spec.expected_page_counts is not None:
            props.append(
                PropertyView(
                    "page_counts",
                    "configured",
                    f"expected per-page counts {spec.expected_page_counts}",
                )
            )
        else:
            props.append(
                PropertyView(
                    "page_counts",
                    "not_configured",
                    f"no standalone expected_page_counts rule configured across {call_count} pages",
                )
            )

    # unique_ids
    if "unique_ids" in active_set:
        props.append(
            PropertyView(
                "unique_ids",
                "configured",
                f"unique non-empty identifiers on id_field={id_label}",
            )
        )
    elif coverage.implicit_unique:
        props.append(
            PropertyView(
                "unique_ids",
                "configured",
                f"enforced via unordered exact_records keyed by id_field={id_label}",
            )
        )
    else:
        props.append(
            PropertyView("unique_ids", "not_configured", "no standalone unique_ids rule configured")
        )

    # expected_ids
    if "expected_ids" in active_set and spec.expected_ids is not None:
        order_kind = "ordered sequence" if spec.ordered else "unordered multiset"
        props.append(
            PropertyView(
                "expected_ids",
                "configured",
                f"{len(spec.expected_ids)} expected ID(s) on id_field={id_label} "
                f"({order_kind}; values omitted)",
            )
        )
    else:
        props.append(
            PropertyView(
                "expected_ids", "not_configured", "no standalone expected_ids rule configured"
            )
        )

    # required_fields
    if "required_fields" in active_set:
        props.append(
            PropertyView(
                "required_fields",
                "configured",
                f"non-null presence of {len(spec.required_fields)} required field(s) "
                "(names omitted) "
                "(presence only; values not checked by this rule)",
            )
        )
    else:
        props.append(
            PropertyView(
                "required_fields", "not_configured", "no standalone required_fields rule configured"
            )
        )

    # expected_values
    if "expected_values" in active_set and spec.expected_values is not None:
        if coverage.expected_values_field_count == 0:
            ev_detail = "0 constant field rule(s) (empty mapping {}; checks NO field values)"
        else:
            ev_detail = (
                f"{coverage.expected_values_field_count} constant field rule(s), "
                "strict typed JSON (values omitted)"
            )
        props.append(PropertyView("expected_values", "configured", ev_detail))
    else:
        props.append(
            PropertyView(
                "expected_values", "not_configured", "no standalone expected_values rule configured"
            )
        )

    # exact_records
    if "exact_records" in active_set and spec.exact_records is not None:
        match_order = "ordered" if spec.ordered else f"unordered keyed by id_field={id_label}"
        if coverage.exact_records_all_empty_templates:
            if coverage.exact_records_mode == "listed_fields":
                er_detail = (
                    f"{coverage.exact_records_total} empty template(s), mode=listed_fields "
                    f"({match_order}; 0/{coverage.exact_records_total} templates constrain fields; "
                    "checks length only, NO field values or order)"
                )
            else:
                er_detail = (
                    f"{coverage.exact_records_total} empty-object template(s), mode=full "
                    f"({match_order}; exact empty top-level key set required, 0 field values "
                    "compared)"
                )
        elif coverage.exact_records_partial_templates:
            mode_note = (
                "extra top-level fields allowed"
                if coverage.exact_records_mode == "listed_fields"
                else "exact top-level key set required; empty templates require {}"
            )
            er_detail = (
                f"{coverage.exact_records_total} record(s), mode={coverage.exact_records_mode} "
                f"({match_order}; partial coverage: {coverage.exact_records_with_fields}/"
                f"{coverage.exact_records_total} templates constrain fields, "
                f"{coverage.exact_records_empty}/{coverage.exact_records_total} empty; "
                f"{mode_note}; values omitted)"
            )
        else:
            mode_note = (
                "extra top-level fields allowed"
                if coverage.exact_records_mode == "listed_fields"
                else "exact top-level key set required"
            )
            er_detail = (
                f"{coverage.exact_records_total} record(s), mode={coverage.exact_records_mode} "
                f"({match_order}; {coverage.exact_records_with_fields}/"
                f"{coverage.exact_records_total} templates constrain fields; "
                f"{mode_note}; values omitted)"
            )
        props.append(PropertyView("exact_records", "configured", er_detail))
    else:
        props.append(
            PropertyView(
                "exact_records", "not_configured", "no standalone exact_records rule configured"
            )
        )

    # record_order: a contract certificate, not evidence from observed trials.
    order = coverage.order
    if order.has_positional_evidence:
        qualification = {
            "full": "all positions distinguished by checked rules",
            "id_sequence": (
                "expected ID sequence with repeats; equal-ID positions may not be distinguished"
            ),
            "partial": "only some position constraints; full order not established",
        }[order.kind]
        if order.closed_row_sequence:
            qualification = (
                "full row-content sequence fixed; "
                "identical full rows (if any) are indistinguishable"
            )
        if call_count > 1:
            qualification += "; across concatenated pages in call order"
            if spec.expected_page_counts is None:
                qualification += "; page assignment not checked by order alone"
        props.append(
            PropertyView(
                "record_order",
                "configured",
                f"positional constraints from {' + '.join(order.sources)} ({qualification})",
            )
        )
    elif order.kind in ("indistinguishable", "vacuous"):
        detail = (
            "no relative order to check (zero or one blank position)"
            if order.kind == "vacuous"
            else "effective expectations cannot distinguish permutations after composition"
        )
        props.append(PropertyView("record_order", "configured", detail))
    elif order.kind == "single":
        props.append(
            PropertyView(
                "record_order", "not_configured", "a single position has no relative order to check"
            )
        )
    else:
        props.append(
            PropertyView(
                "record_order",
                "not_configured",
                "no ordered list rule configured (record order not enforced)",
            )
        )

    # cross-page assertions (applicable when multi-page or explicitly configured)
    if call_count > 1 or "cross_page_unique" in active_set:
        if "cross_page_unique" in active_set:
            props.append(
                PropertyView(
                    "cross_page_unique",
                    "configured",
                    f"no duplicate IDs across pages on id_field={id_label}",
                )
            )
        else:
            props.append(
                PropertyView(
                    "cross_page_unique",
                    "not_configured",
                    "no standalone cross_page_unique rule configured",
                )
            )

    if call_count > 1 or "expected_total_ids" in active_set:
        if "expected_total_ids" in active_set and spec.expected_total_ids is not None:
            props.append(
                PropertyView(
                    "expected_total_ids",
                    "configured",
                    f"{len(spec.expected_total_ids)} expected union ID(s) across pages "
                    f"on id_field={id_label} (values omitted)",
                )
            )
        else:
            props.append(
                PropertyView(
                    "expected_total_ids",
                    "not_configured",
                    "no standalone expected_total_ids rule configured",
                )
            )

    # text_structured_equivalence (primary projection only)
    if role == "primary":
        if "text_structured_equivalence" in active_set:
            props.append(
                PropertyView(
                    "text_structured_equivalence",
                    "configured",
                    "content[].text strict JSON must equal structuredContent",
                )
            )
        else:
            props.append(
                PropertyView(
                    "text_structured_equivalence",
                    "not_configured",
                    "no text_structured_equivalence rule configured (cross-channel parity not "
                    "checked)",
                )
            )

    unchecked = tuple(p.name for p in props if p.state == "not_configured")
    notes = _projection_boundary_notes(
        role,
        extract,
        spec,
        coverage,
        require_channel_eq=require_channel_eq,
        empty_result=False,
    )
    return ProjectionView(
        role=role,
        name=name,
        adapter=extract.adapter,
        channel_scope=_channel_scope(extract),
        exact_records_mode=spec.exact_records_mode,
        properties=tuple(props),
        unchecked_properties=unchecked,
        boundary_notes=notes,
        value_coverage=coverage,
    )


def _extract_side_projection_trials(
    trials: list[suite._Trial], role: suite.CheckRole, name: str
) -> tuple[
    list[int],
    list[list[int] | None],
    list[list[str]],
    list[list[str]],
]:
    counts: list[int] = []
    pages: list[list[int] | None] = []
    record_errs: list[list[str]] = []
    channel_errs: list[list[str]] = []
    prefix = f"check:{name}:"
    for trial in trials:
        if role == "primary":
            counts.append(trial.returned_record_count)
            pages.append(trial.page_record_counts)
            record_errs.append(
                [
                    err
                    for err in trial.errors
                    if not err.startswith("check:") and not err.startswith("channel:")
                ]
            )
            channel_errs.append([err for err in trial.errors if err.startswith("channel:")])
        else:
            counts.append(trial.secondary_counts[name])
            pages.append((trial.secondary_page_record_counts or {}).get(name))
            record_errs.append(
                [err[len(prefix) :] for err in trial.errors if err.startswith(prefix)]
            )
            channel_errs.append([])
    return counts, pages, record_errs, channel_errs


def _evaluate_side_properties(
    role: suite.CheckRole,
    name: str,
    extract: ExtractConfig,
    spec: AssertionSpec,
    coverage: _ValueCoverage,
    trials: list[suite._Trial],
    *,
    call_count: int,
    require_channel_eq: bool,
) -> tuple[dict[str, _SideObservation], bool, list[int]]:
    counts, pages, record_errs, channel_errs = _extract_side_projection_trials(trials, role, name)
    total_trials = len(trials)

    # Classify each trial independently (F4): clean extraction trials preserve proven failures
    # even if a different trial failed extraction, while extraction-failed trials stay
    # indeterminate so side-effect count/predicate errors are not misattributed.
    extract_flags = [any(e.startswith("extract:") for e in errs) for errs in record_errs]
    extract_hits = [
        (idx + 1, [e for e in errs if e.startswith("extract:")])
        for idx, errs in enumerate(record_errs)
        if extract_flags[idx]
    ]
    extract_fail_indices = [idx for idx, _ in extract_hits]
    clean_indices = [idx for idx in range(total_trials) if not extract_flags[idx]]

    unknown_hits = [
        (
            idx + 1,
            [e for e in errs if not e.startswith("extract:") and e not in _KNOWN_RECORD_ERRORS],
        )
        for idx, errs in enumerate(record_errs)
        if any(not e.startswith("extract:") and e not in _KNOWN_RECORD_ERRORS for e in errs)
    ]
    clean_unknown_hits = [(idx, codes) for idx, codes in unknown_hits if not extract_flags[idx - 1]]

    has_extract_err = bool(extract_hits)
    has_unknown_err = bool(unknown_hits)
    any_zero_clean = any(counts[idx] == 0 for idx in clean_indices)
    zero_detail = (
        "0 records observed in at least one trial (no values or identifiers in empty trials)"
        if any(counts[idx] > 0 for idx in clean_indices)
        else "0 records observed (no field values or identifiers observed)"
    )

    def clean_code_hits(targets: tuple[str, ...]) -> list[tuple[int, list[str]]]:
        return [
            (idx + 1, [e for e in record_errs[idx] if e in targets])
            for idx in clean_indices
            if any(e in targets for e in record_errs[idx])
        ]

    clean_count_hits = clean_code_hits(("count",))
    has_clean_count_err = bool(clean_count_hits)

    def _indeterminate_suffix() -> str:
        if not extract_fail_indices:
            return ""
        trials_str = ",".join(str(idx) for idx in extract_fail_indices)
        return f"; trial(s) {trials_str} indeterminate due to extraction failure"

    def per_record_obs(
        configured: bool,
        targets: tuple[str, ...],
        *,
        verified_detail: str = "all trials satisfied",
    ) -> _SideObservation:
        if not configured:
            return _SideObservation("not_configured", "not configured")
        hits = clean_code_hits(targets)
        if hits:
            codes = tuple(dict.fromkeys(c for _, cs in hits for c in cs))
            return _SideObservation(
                "failed",
                _format_failing_trials(hits, total_trials) + _indeterminate_suffix(),
                error_codes=codes,
            )
        if clean_unknown_hits:
            return _SideObservation(
                "insufficient_evidence",
                "unrecognized projection error prevented predicate attribution"
                + _indeterminate_suffix(),
            )
        if has_extract_err:
            if clean_indices:
                ok_str = ",".join(str(idx + 1) for idx in clean_indices)
                fail_str = ",".join(str(idx) for idx in extract_fail_indices)
                return _SideObservation(
                    "insufficient_evidence",
                    f"no failure in trial(s) {ok_str}, but trial(s) {fail_str} failed extraction",
                )
            return _SideObservation(
                "insufficient_evidence",
                "extraction failed; record predicate cannot be established reliably",
            )
        if any_zero_clean:
            return _SideObservation(
                "insufficient_evidence",
                zero_detail,
            )
        detail = verified_detail
        if has_clean_count_err:
            lo, hi = min(counts), max(counts)
            obs_str = str(lo) if lo == hi else f"{lo}..{hi}"
            detail = f"checked on {obs_str} observed record(s) only (record_count failed)"
        return _SideObservation("verified", detail)

    obs: dict[str, _SideObservation] = {}

    # 1. extraction
    if has_extract_err:
        ex_codes = tuple(dict.fromkeys(c for _, cs in extract_hits for c in cs))
        obs["extraction"] = _SideObservation(
            "failed",
            _format_failing_trials(extract_hits, total_trials),
            error_codes=tuple(
                dict.fromkeys([*ex_codes, *(c for _, cs in unknown_hits for c in cs)])
            ),
        )
    elif has_unknown_err:
        unk_codes = tuple(dict.fromkeys(c for _, cs in unknown_hits for c in cs))
        obs["extraction"] = _SideObservation(
            "insufficient_evidence",
            "unrecognized projection error",
            error_codes=unk_codes,
        )
    else:
        obs["extraction"] = _SideObservation(
            "verified", f"extracted in {total_trials}/{total_trials}"
        )

    # 2. record_count (never promotes side-effect count from an extract-failed trial)
    if spec.expected_count is None:
        obs["record_count"] = _SideObservation("not_configured", "not configured")
    elif has_clean_count_err:
        clean_counts = [counts[idx] for idx in clean_indices]
        lo, hi = min(clean_counts), max(clean_counts)
        seen = str(lo) if lo == hi else f"{lo}..{hi}"
        obs["record_count"] = _SideObservation(
            "failed",
            f"expected {spec.expected_count}, observed {seen} "
            f"({_format_failing_trials(clean_count_hits, total_trials)})" + _indeterminate_suffix(),
            error_codes=("count",),
        )
    elif clean_unknown_hits:
        obs["record_count"] = _SideObservation(
            "insufficient_evidence", "unrecognized projection error" + _indeterminate_suffix()
        )
    elif has_extract_err:
        if clean_indices:
            ok_str = ",".join(str(idx + 1) for idx in clean_indices)
            fail_str = ",".join(str(idx) for idx in extract_fail_indices)
            obs["record_count"] = _SideObservation(
                "insufficient_evidence",
                f"trial(s) {ok_str} matched expected {spec.expected_count}; "
                f"trial(s) {fail_str} indeterminate due to extraction failure",
            )
        else:
            obs["record_count"] = _SideObservation(
                "insufficient_evidence", "extraction failed; count unreliable"
            )
    else:
        obs["record_count"] = _SideObservation(
            "verified", f"observed {counts[0]} == expected {spec.expected_count}"
        )

    # 3. page_counts
    if call_count > 1 or spec.expected_page_counts is not None:
        if spec.expected_page_counts is None:
            obs["page_counts"] = _SideObservation("not_configured", "not configured")
        else:
            p_hits = clean_code_hits(("page_counts",))
            if p_hits:
                seen_vectors = [pages[idx - 1] for idx, _ in p_hits if pages[idx - 1] is not None]
                obs_text = str(seen_vectors[0]) if seen_vectors else "missing"
                obs["page_counts"] = _SideObservation(
                    "failed",
                    f"expected {spec.expected_page_counts}, observed {obs_text} "
                    f"({_format_failing_trials(p_hits, total_trials)})" + _indeterminate_suffix(),
                    error_codes=("page_counts",),
                )
            elif has_extract_err:
                obs["page_counts"] = _SideObservation(
                    "insufficient_evidence",
                    "extraction failed in at least one trial; page counts unreliable",
                )
            elif any(vec is None for vec in pages):
                obs["page_counts"] = _SideObservation(
                    "insufficient_evidence", "per-page record counts unavailable"
                )
            elif has_unknown_err:
                obs["page_counts"] = _SideObservation(
                    "insufficient_evidence", "unrecognized projection error"
                )
            else:
                obs["page_counts"] = _SideObservation(
                    "verified", f"observed {pages[0]} == expected {spec.expected_page_counts}"
                )

    # 4. unique_ids
    if spec.unique_ids:
        obs["unique_ids"] = per_record_obs(True, ("missing_ids", "duplicates"))
    elif coverage.implicit_unique:
        if clean_code_hits(("exact_records",)):
            obs["unique_ids"] = _SideObservation(
                "insufficient_evidence",
                "unordered exact_records failed; format 2 cannot isolate ID uniqueness "
                "from field mismatch" + _indeterminate_suffix(),
            )
        elif has_extract_err:
            obs["unique_ids"] = _SideObservation(
                "insufficient_evidence", "extraction failed; ID uniqueness unreliable"
            )
        elif any_zero_clean:
            obs["unique_ids"] = _SideObservation("insufficient_evidence", zero_detail)
        elif has_unknown_err:
            obs["unique_ids"] = _SideObservation(
                "insufficient_evidence", "unrecognized projection error"
            )
        else:
            obs["unique_ids"] = _SideObservation(
                "verified", "verified via unordered ID-keyed exact_records"
            )
    else:
        obs["unique_ids"] = _SideObservation("not_configured", "not configured")

    # 5-6. expected_ids, required_fields
    obs["expected_ids"] = per_record_obs(
        spec.expected_ids is not None, ("ids_or_order", "missing_or_extra_ids")
    )
    obs["required_fields"] = per_record_obs(bool(spec.required_fields), ("missing_fields",))

    # 7. expected_values (F1: empty {} NEVER marked verified)
    if spec.expected_values is None:
        obs["expected_values"] = _SideObservation("not_configured", "not configured")
    elif coverage.expected_values_field_count == 0:
        obs["expected_values"] = _SideObservation(
            "insufficient_evidence",
            "empty expected_values {} specifies 0 fields; no field values were checked",
        )
    else:
        obs["expected_values"] = per_record_obs(True, ("expected_values",))

    # 8. exact_records (F1: all-empty listed_fields templates NEVER marked verified for values)
    if spec.exact_records is None:
        obs["exact_records"] = _SideObservation("not_configured", "not configured")
    elif (
        coverage.exact_records_all_empty_templates
        and coverage.exact_records_mode == "listed_fields"
    ):
        er_hits = clean_code_hits(("exact_records",))
        if er_hits:
            obs["exact_records"] = _SideObservation(
                "failed",
                _format_failing_trials(er_hits, total_trials) + _indeterminate_suffix(),
                error_codes=("exact_records",),
            )
        else:
            obs["exact_records"] = _SideObservation(
                "insufficient_evidence",
                f"{coverage.exact_records_total} empty template(s) in mode=listed_fields "
                "specify 0 fields; verifies record count only, NO field values verified"
                + _indeterminate_suffix(),
            )
    elif coverage.exact_records_all_empty_templates and coverage.exact_records_mode == "full":
        obs["exact_records"] = per_record_obs(
            True,
            ("exact_records",),
            verified_detail="exact empty top-level key set ({}) verified; 0 field values compared",
        )
    elif coverage.exact_records_partial_templates:
        obs["exact_records"] = per_record_obs(
            True,
            ("exact_records",),
            verified_detail=(
                f"partial coverage satisfied ({coverage.exact_records_with_fields}/"
                f"{coverage.exact_records_total} templates constrain fields)"
            ),
        )
    else:
        obs["exact_records"] = per_record_obs(True, ("exact_records",))

    # 9. record_order. Format 2 never stores which actual rows could be
    # exchanged. Verify only the certificate of configured scope from successful
    # nonempty trials, and do not infer a particular order failure from the
    # combined IDs/value diagnostic.
    order = coverage.order
    if order.kind in ("absent", "single"):
        obs["record_order"] = _SideObservation("not_configured", "no relative order to check")
    elif not order.has_positional_evidence:
        obs["record_order"] = _SideObservation(
            "insufficient_evidence", "no distinguishable record positions"
        )
    elif clean_code_hits(("ids_or_order", "exact_records")):
        obs["record_order"] = _SideObservation(
            "insufficient_evidence",
            "combined failure (ids_or_order/exact_records); format 2 cannot isolate "
            "order mismatch from ID or value mismatch" + _indeterminate_suffix(),
        )
    elif has_extract_err:
        obs["record_order"] = _SideObservation(
            "insufficient_evidence", "extraction failed; order cannot be established"
        )
    elif any_zero_clean:
        obs["record_order"] = _SideObservation("insufficient_evidence", zero_detail)
    elif has_unknown_err:
        obs["record_order"] = _SideObservation(
            "insufficient_evidence", "unrecognized projection error"
        )
    elif any(record_errs):
        obs["record_order"] = _SideObservation(
            "insufficient_evidence", "another configured record requirement failed in a trial"
        )
    else:
        detail = {
            "full": "all constrained positions matched in every trial",
            "id_sequence": (
                "expected ID sequence matched in every trial; repeated IDs may hide permutations"
            ),
            "partial": ("constrained positions matched in every trial; full order not established"),
        }[order.kind]
        obs["record_order"] = _SideObservation("verified", detail)

    # 10-11. cross-page checks
    if call_count > 1 or spec.cross_page_unique:
        obs["cross_page_unique"] = per_record_obs(
            spec.cross_page_unique, ("cross_page_duplicates",)
        )
    if call_count > 1 or spec.expected_total_ids is not None:
        obs["expected_total_ids"] = per_record_obs(
            spec.expected_total_ids is not None, ("cross_page_completeness",)
        )

    # 12. text_structured_equivalence (primary only; evaluated independently of record extraction)
    if role == "primary":
        if not require_channel_eq:
            obs["text_structured_equivalence"] = _SideObservation(
                "not_configured", "not configured"
            )
        else:
            ch_hits = [(idx + 1, errs) for idx, errs in enumerate(channel_errs) if errs]
            if ch_hits:
                ch_codes = tuple(dict.fromkeys(c for _, cs in ch_hits for c in cs))
                obs["text_structured_equivalence"] = _SideObservation(
                    "failed",
                    _format_failing_trials(ch_hits, total_trials),
                    error_codes=ch_codes,
                )
            elif has_unknown_err:
                obs["text_structured_equivalence"] = _SideObservation(
                    "insufficient_evidence", "unrecognized projection error"
                )
            else:
                obs["text_structured_equivalence"] = _SideObservation(
                    "verified", f"channels matched in {total_trials}/{total_trials} trials"
                )

    return obs, any_zero_clean, counts


def _projection_state(
    properties: tuple[PropertyView, ...], *, unexpected_empty: bool
) -> PropertyState:
    """Summarize evidence only. Extraction alone cannot verify the contract."""
    if any(p.state == "failed" or p.error_codes for p in properties):
        return "failed"
    if unexpected_empty or any(p.state == "insufficient_evidence" for p in properties):
        return "insufficient_evidence"
    if any(p.name != "extraction" and p.state == "verified" for p in properties):
        return "verified"
    return "insufficient_evidence"


def _combine_side_observations(
    plan_prop: PropertyView,
    base_obs: _SideObservation,
    cur_obs: _SideObservation,
) -> PropertyView:
    if plan_prop.state == "not_configured":
        return PropertyView(
            name=plan_prop.name,
            state="not_configured",
            detail=plan_prop.detail,
            baseline_state="not_configured",
            current_state="not_configured",
        )

    codes = tuple(dict.fromkeys([*base_obs.error_codes, *cur_obs.error_codes]))
    if base_obs.state == "failed" or cur_obs.state == "failed":
        state: PropertyState = "failed"
    elif base_obs.state == "insufficient_evidence" or cur_obs.state == "insufficient_evidence":
        state = "insufficient_evidence"
    else:
        state = "verified"

    if base_obs.state == cur_obs.state == "verified":
        if base_obs.detail == cur_obs.detail:
            obs_summary = base_obs.detail
        else:
            obs_summary = f"baseline: {base_obs.detail}; current: {cur_obs.detail}"
    else:
        obs_summary = (
            f"baseline={base_obs.state} ({base_obs.detail}); "
            f"current={cur_obs.state} ({cur_obs.detail})"
        )

    return PropertyView(
        name=plan_prop.name,
        state=state,
        detail=f"{plan_prop.detail} | {obs_summary}",
        baseline_state=base_obs.state,
        current_state=cur_obs.state,
        error_codes=codes,
    )


def _check_projection_view(
    role: suite.CheckRole,
    name: str,
    extract: ExtractConfig,
    spec: AssertionSpec,
    base_row: suite._SizeResult,
    cur_row: suite._SizeResult,
    *,
    call_count: int,
    require_channel_eq: bool,
) -> ProjectionView:
    plan_view = _plan_projection_view(
        role,
        name,
        extract,
        spec,
        call_count=call_count,
        require_channel_eq=require_channel_eq,
    )
    coverage = plan_view.value_coverage or _value_coverage(spec)
    base_map, base_empty, base_counts = _evaluate_side_properties(
        role,
        name,
        extract,
        spec,
        coverage,
        base_row.trials,
        call_count=call_count,
        require_channel_eq=require_channel_eq,
    )
    cur_map, cur_empty, cur_counts = _evaluate_side_properties(
        role,
        name,
        extract,
        spec,
        coverage,
        cur_row.trials,
        call_count=call_count,
        require_channel_eq=require_channel_eq,
    )
    combined_props = tuple(
        _combine_side_observations(prop, base_map[prop.name], cur_map[prop.name])
        for prop in plan_view.properties
    )
    empty_result = base_empty or cur_empty
    notes = _projection_boundary_notes(
        role,
        extract,
        spec,
        coverage,
        require_channel_eq=require_channel_eq,
        empty_result=empty_result,
    )
    if role == "primary":
        base_rec = _format_trial_counts(base_counts, valid=base_row.valid_record_count)
        cur_rec = _format_trial_counts(cur_counts, valid=cur_row.valid_record_count)
    else:
        base_rec = _format_trial_counts(base_counts)
        cur_rec = _format_trial_counts(cur_counts)

    return ProjectionView(
        role=role,
        name=name,
        adapter=extract.adapter,
        channel_scope=_channel_scope(extract),
        exact_records_mode=spec.exact_records_mode,
        properties=combined_props,
        unchecked_properties=plan_view.unchecked_properties,
        boundary_notes=notes,
        baseline_records=base_rec,
        current_records=cur_rec,
        overall_state=_projection_state(
            combined_props, unexpected_empty=empty_result and spec.expected_count is None
        ),
        baseline_trial_counts=tuple(base_counts),
        current_trial_counts=tuple(cur_counts),
        expected_count=spec.expected_count,
        empty_result=empty_result,
        value_coverage=coverage,
    )


def _check_budget_views(
    budget: suite.WorkloadBudget, row: dict[str, Any]
) -> tuple[BudgetItemView, ...]:
    violations = set(row["budget_violations"])
    base_tok: int = row["baseline_tokens"]
    cur_tok: int = row["current_tokens"]
    delta_tok: int = row["delta_tokens"]
    delta_pct: float | None = row["delta_percent"]
    per_useful: float | None = row["current_tokens_per_useful_result"]
    valid_count: int = row["valid_record_count"]

    items: list[BudgetItemView] = []

    # 1. max_response_tokens
    if budget.max_response_tokens is None:
        items.append(BudgetItemView("max_response_tokens", "not_configured", None, "no limit set"))
    elif "max_response_tokens" in violations:
        lim_str = _format_limit(budget.max_response_tokens)
        items.append(
            BudgetItemView(
                "max_response_tokens",
                "failed",
                budget.max_response_tokens,
                f"observed {cur_tok} > limit {lim_str}",
            )
        )
    else:
        lim_str = _format_limit(budget.max_response_tokens)
        items.append(
            BudgetItemView(
                "max_response_tokens",
                "verified",
                budget.max_response_tokens,
                f"observed {cur_tok} <= limit {lim_str}",
            )
        )

    # 2. max_growth_tokens
    if budget.max_growth_tokens is None:
        items.append(BudgetItemView("max_growth_tokens", "not_configured", None, "no limit set"))
    elif "max_growth_tokens" in violations:
        lim_str = _format_limit(budget.max_growth_tokens)
        items.append(
            BudgetItemView(
                "max_growth_tokens",
                "failed",
                budget.max_growth_tokens,
                f"observed {delta_tok:+d} > limit +{lim_str}",
            )
        )
    else:
        lim_str = _format_limit(budget.max_growth_tokens)
        qual = " (no growth)" if delta_tok <= 0 else ""
        items.append(
            BudgetItemView(
                "max_growth_tokens",
                "verified",
                budget.max_growth_tokens,
                f"observed {delta_tok:+d}{qual} <= limit +{lim_str}",
            )
        )

    # 3. max_growth_percent (F2: lossless limit + exact ratio on growth)
    if budget.max_growth_percent is None:
        items.append(BudgetItemView("max_growth_percent", "not_configured", None, "no limit set"))
    else:
        pct_lim = _format_limit(budget.max_growth_percent)
        if "max_growth_percent" in violations:
            if delta_pct is not None and base_tok > 0:
                actual = _format_observed_ratio(delta_pct, delta_tok, base_tok, suffix="%")
            else:
                actual = f"growth from zero ({base_tok} -> {cur_tok})"
            items.append(
                BudgetItemView(
                    "max_growth_percent",
                    "failed",
                    budget.max_growth_percent,
                    f"observed {actual} > limit {pct_lim}%",
                )
            )
        else:
            if delta_tok <= 0:
                disp = f"{delta_pct:+.2f}%" if delta_pct is not None else "n/a"
                actual = f"{disp} (no growth)"
            elif delta_pct is not None and base_tok > 0:
                actual = _format_observed_ratio(delta_pct, delta_tok, base_tok, suffix="%")
            else:
                actual = "n/a"
            items.append(
                BudgetItemView(
                    "max_growth_percent",
                    "verified",
                    budget.max_growth_percent,
                    f"observed {actual} <= limit {pct_lim}%",
                )
            )

    # 4. max_tokens_per_useful_result (F2: lossless limit + exact ratio on both pass & fail)
    if budget.max_tokens_per_useful_result is None:
        items.append(
            BudgetItemView("max_tokens_per_useful_result", "not_configured", None, "no limit set")
        )
    else:
        cap_lim = _format_limit(budget.max_tokens_per_useful_result)
        if "max_tokens_per_useful_result" in violations:
            if per_useful is None:
                reason = (
                    "observed n/a (undefined: correctness failed or 0 valid records; "
                    f"cap fails closed at {cap_lim})"
                )
            else:
                obs_ratio = _format_observed_ratio(per_useful, cur_tok, valid_count)
                reason = f"observed {obs_ratio} > limit {cap_lim}"
            items.append(
                BudgetItemView(
                    "max_tokens_per_useful_result",
                    "failed",
                    budget.max_tokens_per_useful_result,
                    reason,
                )
            )
        else:
            if per_useful is None:
                raise InspectionError(
                    "baseline", "Missing per-useful-result metric for a satisfied limit."
                )
            obs_ratio = _format_observed_ratio(per_useful, cur_tok, valid_count)
            items.append(
                BudgetItemView(
                    "max_tokens_per_useful_result",
                    "verified",
                    budget.max_tokens_per_useful_result,
                    f"observed {obs_ratio} <= limit {cap_lim}",
                )
            )

    return tuple(items)


def _secondary_summary(checks: tuple[ProjectionView, ...]) -> SecondarySummary:
    verified = empty = uncertain = failed = 0
    for check in checks:
        if check.overall_state == "failed":
            failed += 1
        elif check.matched_expected_empty:
            empty += 1
        elif check.overall_state == "verified" and not check.empty_result:
            verified += 1
        else:
            uncertain += 1
    return SecondarySummary(verified, empty, uncertain, failed)


def _secondary_text(summary: SecondarySummary) -> str:
    if not summary.total:
        return ""
    if summary.total == 1:
        if summary.expected_empty:
            return " Secondary projection matched the expected zero count (no values observed)."
        if summary.insufficient_evidence:
            return " Secondary projection has insufficient evidence."
        if summary.failed:
            return " Secondary projection failed."
        return ""  # The scope below specifies what was actually checked.

    details = []
    if summary.expected_empty:
        details.append(
            f"{summary.expected_empty} matched the expected zero count (no values observed)"
        )
    if summary.insufficient_evidence:
        details.append(f"{summary.insufficient_evidence} with insufficient evidence")
    if summary.failed:
        details.append(f"{summary.failed} failed")
    if summary.expected_empty:
        # Count-only empty projections can themselves be verified. A fraction
        # of nonempty successes over all projections would understate those.
        return (
            f" Secondary projections ({summary.total} total): "
            f"{summary.verified_nonempty} verified with records, {', '.join(details)}."
        )
    suffix = f" ({', '.join(details)})" if details else ""
    return (
        f" For configured rules only, {summary.verified_nonempty}/{summary.total} "
        f"secondary projections verified{suffix}."
    )


def _projection_scope(proj: ProjectionView) -> ProjectionScope:
    if proj.overall_state == "failed":
        return "failed"
    if proj.empty_result:
        return "empty"
    verified = proj.verified_properties
    coverage = proj.value_coverage
    if coverage is not None and "exact_records" in verified:
        if coverage.exact_records_mode == "full":
            if coverage.exact_records_all_empty_templates:
                return "empty_objects"
            return "full_partial" if coverage.exact_records_partial_templates else "full"
        if coverage.has_exact_record_fields:
            return "listed_partial" if coverage.exact_records_partial_templates else "listed"
    if "expected_values" in verified:
        return "constant"
    return "structural" if verified - {"extraction"} else "no_assertions"


@dataclass(frozen=True, slots=True)
class _VerifiedFields:
    """Only field constraints backed by successful checks on both sides."""

    id_slots: int
    valid_id_slots: int
    listed_payload: bool
    constant_id: bool
    constant_valid_id: bool
    constant_payload: bool
    expected_ids: bool

    @classmethod
    def from_projection(cls, proj: ProjectionView) -> _VerifiedFields:
        verified = proj.verified_properties
        coverage = proj.value_coverage
        exact = coverage if "exact_records" in verified else None
        constants = coverage if "expected_values" in verified else None
        return cls(
            id_slots=exact.exact_id_slots if exact else 0,
            valid_id_slots=exact.exact_valid_id_slots if exact else 0,
            listed_payload=bool(exact and exact.exact_records_total_fields > exact.exact_id_slots),
            constant_id=bool(constants and constants.constant_has_id),
            constant_valid_id=bool(constants and constants.constant_valid_id),
            constant_payload=bool(
                constants and constants.expected_values_field_count > int(constants.constant_has_id)
            ),
            expected_ids=bool(verified.intersection({"expected_ids", "expected_total_ids"})),
        )

    @property
    def has_id_rule(self) -> bool:
        return bool(self.valid_id_slots or self.constant_valid_id or self.expected_ids)

    @property
    def has_payload_rule(self) -> bool:
        return self.listed_payload or self.constant_payload


def _value_text(proj: ProjectionView, scope: ProjectionScope, fields: _VerifiedFields) -> str:
    """Describe only predicates verified on both sides. No labels or expected values."""
    coverage = proj.value_coverage
    role = proj.role
    if scope == "empty":
        count = "matched expected zero count, " if proj.matched_expected_empty else ""
        return (
            f"{count}at least one {role} trial returned 0 records "
            "(no values observed in empty trials)"
        )
    if scope == "no_assertions":
        return f"no {role} assertions verified, {role} record values were NOT verified"
    if scope == "structural":
        if fields.expected_ids:
            return "non-ID field values were NOT verified"
        return f"{role} record values were NOT verified by this contract"
    if scope == "empty_objects":
        return (
            f"full empty-object key-set matching verified on {role} projection "
            "(0 field values compared)"
        )
    if scope == "full":
        return f"full extracted record key sets and values verified on {role} projection"
    if scope == "listed":
        if fields.id_slots and not fields.listed_payload:
            label = (
                "listed IDs verified"
                if fields.valid_id_slots == fields.id_slots
                else "listed identifier-field values verified (not all are valid IDs)"
            )
            return label + " (extra fields allowed)"
        return (
            f"configured listed fields/values verified on {role} projection (extra fields allowed)"
        )
    if scope == "constant" and coverage:
        if not fields.constant_payload:
            label = (
                "constant ID verified"
                if fields.constant_valid_id
                else "constant identifier-field value verified (not a valid ID)"
            )
            return label + " (other fields unchecked)"
        return (
            f"configured constant field rule(s) verified "
            f"({coverage.expected_values_field_count} field(s)) on {role} projection "
            "(other fields unchecked)"
        )
    if scope in ("listed_partial", "full_partial") and coverage:
        kind = (
            "partial listed-field verification only"
            if scope == "listed_partial"
            else "full key-set matching with partial field-value coverage"
        )
        return (
            f"{kind} ({coverage.exact_records_with_fields}/{coverage.exact_records_total} "
            "exact_records templates constrain fields)"
            + (" (extra fields allowed)" if scope == "listed_partial" else "")
        )
    raise InspectionError("baseline", "Inconsistent successful projection evidence.")


def _observed_counts(proj: ProjectionView) -> str:
    # Trials are independent. Compare ranges, never pair samples or infer which IDs vanished.
    def span(counts: tuple[int, ...]) -> str:
        low, high = min(counts), max(counts)
        return str(low) if low == high else f"{low}..{high}"

    before, after = proj.baseline_trial_counts, proj.current_trial_counts
    if not before or not after:
        return "completeness NOT checked"
    change = "fewer records" if max(after) < min(before) else "records by trial"
    return f"completeness NOT checked ({change} {span(before)} → {span(after)})"


def _projection_note(proj: ProjectionView) -> str:
    verified = proj.verified_properties
    scope = _projection_scope(proj)
    facts: list[str] = []
    if "record_count" in verified and proj.expected_count is not None:
        if not proj.matched_expected_empty:
            facts.append(f"count {proj.expected_count} verified")
    elif proj.expected_count is None:
        facts.append(_observed_counts(proj))
    else:
        facts.append("count unconfirmed")
    if "page_counts" in verified:
        facts.append("page counts verified")
    if "expected_ids" in verified:
        facts.append("expected IDs verified")
    if "expected_total_ids" in verified:
        facts.append("expected total IDs verified")
    fields = _VerifiedFields.from_projection(proj)
    if scope in ("structural", "constant", "listed", "listed_partial"):
        if not fields.has_id_rule:
            facts.append("ID membership NOT checked")
        elif (
            proj.value_coverage
            and not fields.expected_ids
            and not fields.constant_valid_id
            and 0 < fields.valid_id_slots < proj.value_coverage.exact_records_total
        ):
            facts.append("ID membership only partly constrained")
    if scope == "structural":
        if "required_fields" in verified:
            facts.append("required fields present")
        if "unique_ids" in verified:
            facts.append("IDs unique")
        if "cross_page_unique" in verified:
            facts.append("IDs unique across pages")
        if "text_structured_equivalence" in verified:
            facts.append("text and structured JSON agree")
    facts.append(_value_text(proj, scope, fields))
    if scope == "listed_partial" and fields.id_slots and not fields.listed_payload:
        facts.append(
            "populated templates constrain only IDs"
            if fields.valid_id_slots == fields.id_slots
            else "populated templates constrain only identifier-field values"
        )
    if scope not in ("constant", "empty") and "exact_records" in verified:
        if fields.constant_payload:
            detail = "configured constant field rules verified"
            if scope in ("listed", "listed_partial", "structural"):
                detail += " (other fields unchecked)"
            facts.append(detail)
        elif fields.constant_id:
            facts.append(
                "constant ID verified"
                if fields.constant_valid_id
                else "constant identifier-field value verified (not a valid ID)"
            )
    if (
        scope in ("listed", "listed_partial", "constant")
        and (fields.has_id_rule or fields.id_slots or fields.constant_id)
        and not fields.has_payload_rule
    ):
        facts.append("non-ID field values were NOT verified")
    # A single typed certificate is shared with plan and property evidence.
    # Never promote ordering from the presence/count of any configured fields.
    if "record_order" in verified and proj.value_coverage:
        order = proj.value_coverage.order
        if order.kind == "full":
            qualifier = (
                " (identical full rows, if any, indistinguishable)"
                if order.closed_row_sequence
                else ""
            )
            facts.append("record order verified" + qualifier)
        elif order.kind == "id_sequence":
            facts.append("expected ID sequence verified (equal-ID records may be interchangeable)")
            if order.partial_in_equal_id_group:
                facts.append("constrained record positions verified (full order not established)")
        elif order.kind == "partial":
            facts.append("constrained record positions verified (full order not established)")
    if (
        proj.value_coverage
        and not proj.empty_result
        and proj.value_coverage.order.kind == "indistinguishable"
    ):
        facts.append(
            "relative record order not established (effective expectations indistinguishable)"
        )
    if proj.overall_state == "insufficient_evidence" and proj.role == "primary":
        facts.append("insufficient evidence for the full primary check")
    return ", ".join(facts)


def _secondary_scopes(checks: tuple[ProjectionView, ...]) -> str:
    # Keep the high-level note permutation independent. The detailed projection
    # list associates each scope with its own public label, even for equal counts.
    groups = Counter(note for check in checks if (note := check.scope_note))
    if not groups:
        return ""
    return (
        " Secondary scope: "
        + ". ".join((f"{n} × " if n > 1 else "") + note for note, n in sorted(groups.items()))
        + "."
    )


def _row_scope_text(row: SizeView, summary: SecondarySummary) -> str:
    qualification = row.projections[0].scope_note
    if qualification is None:
        raise InspectionError("baseline", "Missing successful primary projection evidence.")
    return (
        f" Primary scope: {qualification}."
        f"{_secondary_text(summary)}{_secondary_scopes(row.projections[1:])}"
    )


def _cost_interpretation(row: SizeView) -> str:
    delta = row.delta_tokens
    summary = row.secondary_summary
    if delta is None or summary is None:
        raise InspectionError("baseline", "Incomplete workload comparison.")
    pct = f"{row.delta_percent:+.2f}%" if row.delta_percent is not None else "n/a"
    reasons = ", ".join(row.failure_reasons)
    if not row.passed:
        if delta < 0 and (not row.baseline_correct or not row.current_correct):
            return (
                f"Token reduction ({delta:+d}, {pct}) is NOT a valid optimization: "
                f"check failed ({reasons}). Fewer tokens with failed assertions or an invalid "
                "baseline is not verified savings."
            )
        failure = f"No verified optimization: check failed ({reasons})."
        if row.baseline_correct and row.current_correct:
            # Even a budget-only failure can hide a change in unconstrained counts.
            return failure + _row_scope_text(row, summary)
        return failure

    # The sign only chooses the measurement label. All passing rows share
    # the same qualification, including a passing row in a failed comparison.
    prefix = "Row-only (overall check FAILED): " if not row.overall_passed else ""
    change = (
        "No estimated serialized token change"
        if delta == 0
        else "Estimated serialized token growth"
        if delta > 0
        else "Estimated serialized token reduction"
    )
    limits = {item.name for item in row.budgets if item.limit is not None}
    budget = " within configured budget" if limits else ""
    if (
        delta > 0
        and limits
        and not limits.intersection({"max_growth_tokens", "max_growth_percent"})
    ):
        budget = ". Configured absolute limits satisfied (no growth limit configured)"
    limit_note = "" if limits else " No token limits configured."
    return (
        f"{prefix}{change} ({delta:+d}, {pct}){budget}.{_row_scope_text(row, summary)}{limit_note}"
    )


def _common_boundaries(encoding: str | None, *, mode: Literal["plan", "check"]) -> tuple[str, ...]:
    enc = encoding or "configured tokenizer"
    lines = [
        f"Measurement scope: estimated local {enc} tokens of canonical compact SDK "
        "CallToolResult JSON without _meta. Text and structured counts are overlapping views "
        "and must not be added.",
        "Client boundary: MCPBudget checks the MCP server response only; it does not verify "
        "what an LLM client forwards to a model, prompt caching, provider billing tokens, "
        "or end-user intent.",
    ]
    if mode == "plan":
        lines.append(
            "Planning boundary: local validation checks necessary conditions only; it does not "
            "prove universal constraint satisfiability or actual server behavior."
        )
    else:
        lines.append(
            "Evidence boundary: format 2 validates recorded trial counts, invariants, and error "
            "codes against the active plan without storing or reconstructing raw response bodies. "
            "Offline replay re-evaluates budget policy from recorded facts."
        )
    return tuple(lines)


def build_plan_explanation(
    plan: suite.WorkloadExecutionPlan | None, plan_report: dict[str, Any]
) -> VerificationExplanation:
    """Build the shared verification-transparency view for `workload plan --explain`."""
    valid = bool(plan_report["valid"])
    strict = bool(plan_report["strict"])
    state_label = "ACCEPTED" if valid else "REJECTED"
    strict_label = " (strict)" if strict else ""

    if plan is None:
        failed_header: tuple[str, ...] = (
            f"WORKLOAD PLAN EXPLANATION: {state_label}{strict_label}",
            "Intent only: MCP server not contacted or verified. Configuration failed validation; "
            "no executable plan produced.",
        )
        return VerificationExplanation(
            mode="plan",
            strict=strict,
            valid=valid,
            passed=None,
            server_id=None,
            fixture_id=None,
            transport=None,
            encoding=None,
            header_lines=failed_header,
            scenarios=(),
            issues=tuple(plan_report.get("issues", ())),
            boundaries=_common_boundaries(None, mode="plan"),
        )

    totals = plan_report["estimated_calls"]
    limits = plan_report["limits"]
    call_cap = limits["max_total_calls"]
    dur_cap = limits["max_total_duration_seconds"]
    limit_parts = [
        f"max_response_bytes={_format_limit(limits['max_response_bytes'])}",
        f"request_timeout={_format_limit(limits['request_timeout_seconds'])}s",
        f"max_total_calls={_format_limit(call_cap) if call_cap is not None else 'unbounded'}",
        "max_total_duration="
        + (f"{_format_limit(dur_cap)}s" if dur_cap is not None else "unbounded"),
    ]
    header: tuple[str, ...] = (
        f"WORKLOAD PLAN EXPLANATION: {state_label}{strict_label}",
        "Intent only: MCP server not contacted or verified. Local acceptance is not a policy PASS.",
        f"Server / Fixture: {plan.server_id} | fixture={plan.fixture_id} | "
        f"transport={plan.transport} | encoding={plan.encoding}",
        f"Scope: {plan_report['scenario_count']} scenario(s), {plan_report['workload_sizes']} "
        f"size(s), {plan_report['pages']} page(s), {plan_report['active_assertions']} active "
        f"assertion(s); repetitions={plan.repetitions}, warmup_runs={plan.warmup_runs}",
        f"Planned tools/call: {totals['measured']} measured + {totals['warmup']} warmup "
        f"= {totals['total']} total (excludes startup/discovery).",
        f"Execution limits: {'; '.join(limit_parts)}",
    )

    scenarios: list[ScenarioView] = []
    for sc_plan in plan.scenarios:
        eff_budget = plan.default_budget.merged_with(sc_plan.budgets)
        size_views: list[SizeView] = []
        for sz_plan in sc_plan.size_plans:
            projections = [
                _plan_projection_view(
                    "primary",
                    "primary",
                    sc_plan.extract,
                    sz_plan.assertions,
                    call_count=sz_plan.call_count,
                    require_channel_eq=sc_plan.require_text_structured_equivalence,
                ),
                *(
                    _plan_projection_view(
                        "secondary",
                        chk.name,
                        chk.extract,
                        chk.assertions,
                        call_count=sz_plan.call_count,
                        require_channel_eq=False,
                    )
                    for chk in sz_plan.secondary_checks
                ),
            ]
            size_views.append(
                SizeView(
                    size=sz_plan.size,
                    call_count=sz_plan.call_count,
                    projections=tuple(projections),
                )
            )
        scenarios.append(
            ScenarioView(
                name=sc_plan.name,
                tool=sc_plan.tool,
                budget_source=_budget_source_label(plan.default_budget, sc_plan.budgets),
                configured_budgets=_configured_budget_views(eff_budget),
                sizes=tuple(size_views),
            )
        )

    return VerificationExplanation(
        mode="plan",
        strict=strict,
        valid=valid,
        passed=None,
        server_id=plan.server_id,
        fixture_id=plan.fixture_id,
        transport=plan.transport,
        encoding=plan.encoding,
        header_lines=header,
        scenarios=tuple(scenarios),
        issues=tuple(plan_report.get("issues", ())),
        boundaries=_common_boundaries(plan.encoding, mode="plan"),
    )


def build_check_explanation(
    plan: suite.WorkloadExecutionPlan,
    baseline: suite.WorkloadBaseline,
    current: suite.WorkloadBaseline,
    comparison: dict[str, Any],
) -> VerificationExplanation:
    """Build the shared verification-transparency view for `workload check --explain`."""
    passed = comparison.get("passed")
    if not isinstance(passed, bool):
        raise InspectionError(
            "config", "Verification explanation requires an enforced workload check comparison."
        )

    all_reasons = list(
        dict.fromkeys(
            reason
            for sc in comparison["scenarios"]
            for row in sc["results"]
            for reason in row["failure_reasons"]
        )
    )
    verdict_line = (
        "VERDICT: PASS (all configured correctness assertions and budget policies satisfied)"
        if passed
        else f"VERDICT: FAIL (workload regression detected: {', '.join(all_reasons)})"
    )
    cat = comparison["catalog"]
    b_meth = comparison["baseline_method"]
    c_meth = comparison["current_method"]
    catalog = CatalogView(
        cat["baseline_tokens"],
        cat["current_tokens"],
        cat["delta_tokens"],
        cat["delta_percent"],
        cat["identical"],
    )
    cat_pct = f"{catalog.delta_percent:+.2f}%" if catalog.delta_percent is not None else "n/a"
    baseline_method = MethodView(
        comparison["baseline_revision"],
        comparison["baseline_synthetic"],
        b_meth["sdk_version"],
        b_meth["protocol_version"],
        b_meth["mcpbudget_version"],
    )
    current_method = MethodView(
        comparison["current_revision"],
        comparison["current_synthetic"],
        c_meth["sdk_version"],
        c_meth["protocol_version"],
        c_meth["mcpbudget_version"],
    )
    header: list[str] = [
        verdict_line,
        f"Server / Fixture: {plan.server_id} | fixture={plan.fixture_id} | "
        f"transport={plan.transport} | encoding={plan.encoding}",
        f"Revisions: {baseline_method.revision or '-'} -> "
        f"{current_method.revision or '-'} | "
        f"Synthetic: baseline={baseline_method.synthetic}, "
        f"current={current_method.synthetic}",
        f"Catalog: {catalog.baseline_tokens} -> {catalog.current_tokens} "
        f"({catalog.delta_tokens:+d}, {cat_pct}; identical={catalog.identical})",
        f"Evidence: format {comparison['benchmark_version']} compatible and verified against "
        f"active plan ({len(plan.scenarios)} scenario(s), "
        f"{sum(len(sc.size_plans) for sc in plan.scenarios)} size(s), "
        f"{plan.repetitions} measured trial(s)/size, {plan.warmup_runs} warmup run(s))",
        f"Methods: baseline(sdk={baseline_method.sdk_version}, "
        f"protocol={baseline_method.protocol_version}, "
        f"mcpbudget={baseline_method.mcpbudget_version}) -> "
        f"current(sdk={current_method.sdk_version}, protocol={current_method.protocol_version}, "
        f"mcpbudget={current_method.mcpbudget_version})",
    ]
    if _methods_differ(baseline_method, current_method):
        header.append(
            "Method note: SDK or protocol version differs between baseline and current; "
            "serialization differences may reflect SDK changes."
        )

    scenarios: list[ScenarioView] = []
    for sc_plan, base_sc, cur_sc, cmp_sc in zip(
        plan.scenarios,
        baseline.scenarios,
        current.scenarios,
        comparison["scenarios"],
        strict=True,
    ):
        eff_budget = plan.default_budget.merged_with(sc_plan.budgets)
        size_views: list[SizeView] = []
        for sz_plan, base_row, cur_row, cmp_row in zip(
            sc_plan.size_plans,
            base_sc.results,
            cur_sc.results,
            cmp_sc["results"],
            strict=True,
        ):
            projections = (
                _check_projection_view(
                    "primary",
                    "primary",
                    sc_plan.extract,
                    sz_plan.assertions,
                    base_row,
                    cur_row,
                    call_count=sz_plan.call_count,
                    require_channel_eq=sc_plan.require_text_structured_equivalence,
                ),
                *(
                    _check_projection_view(
                        "secondary",
                        chk.name,
                        chk.extract,
                        chk.assertions,
                        base_row,
                        cur_row,
                        call_count=sz_plan.call_count,
                        require_channel_eq=False,
                    )
                    for chk in sz_plan.secondary_checks
                ),
            )
            budgets = _check_budget_views(eff_budget, cmp_row)
            size_views.append(
                SizeView(
                    size=sz_plan.size,
                    call_count=sz_plan.call_count,
                    projections=projections,
                    budgets=budgets,
                    passed=cmp_row["passed"],
                    baseline_correct=cmp_row["baseline_correct"],
                    current_correct=cmp_row["current_correct"],
                    budget_passed=cmp_row["budget_passed"],
                    failure_reasons=tuple(cmp_row["failure_reasons"]),
                    baseline_tokens=cmp_row["baseline_tokens"],
                    current_tokens=cmp_row["current_tokens"],
                    delta_tokens=cmp_row["delta_tokens"],
                    delta_percent=cmp_row["delta_percent"],
                    baseline_bytes=cmp_row["baseline_bytes"],
                    current_bytes=cmp_row["current_bytes"],
                    delta_bytes=cmp_row["delta_bytes"],
                    baseline_per_useful=cmp_row["baseline_tokens_per_useful_result"],
                    current_per_useful=cmp_row["current_tokens_per_useful_result"],
                    delta_per_useful=cmp_row["delta_tokens_per_useful_result"],
                    baseline_trials_summary=_format_trial_stability(base_row),
                    current_trials_summary=_format_trial_stability(cur_row),
                    overall_passed=passed,
                    baseline_returned_count=base_row.returned_record_count,
                    current_returned_count=cmp_row["returned_record_count"],
                    baseline_valid_count=base_row.valid_record_count,
                    current_valid_count=cmp_row["valid_record_count"],
                    baseline_trial_errors=tuple(tuple(t.errors) for t in base_row.trials),
                    current_trial_errors=tuple(tuple(t.errors) for t in cur_row.trials),
                    baseline_errors=tuple(cmp_row["baseline_errors"]),
                    current_errors=tuple(cmp_row["errors"]),
                    budget_violations=tuple(cmp_row["budget_violations"]),
                )
            )
        scenarios.append(
            ScenarioView(
                name=sc_plan.name,
                tool=sc_plan.tool,
                budget_source=_budget_source_label(plan.default_budget, sc_plan.budgets),
                configured_budgets=_configured_budget_views(eff_budget),
                sizes=tuple(size_views),
            )
        )

    return VerificationExplanation(
        mode="check",
        catalog=catalog,
        baseline_method=baseline_method,
        current_method=current_method,
        tokenizer=current.tokenizer,
        strict=False,
        valid=None,
        passed=passed,
        server_id=plan.server_id,
        fixture_id=plan.fixture_id,
        transport=plan.transport,
        encoding=plan.encoding,
        header_lines=tuple(header),
        scenarios=tuple(scenarios),
        issues=(),
        boundaries=_common_boundaries(plan.encoding, mode="check"),
    )


def render_explanation(explanation: VerificationExplanation) -> str:
    """Render deterministic, human-readable verification transparency text."""
    lines = list(explanation.header_lines)

    for scenario in explanation.scenarios:
        lines.append("")
        lines.append(f"Scenario: {scenario.name} (tool={scenario.tool})")
        if explanation.mode == "plan":
            lines.append(f"  Effective budgets ({scenario.budget_source}):")
            if scenario.budget_source == "none configured":
                lines.append("    none configured (correctness only; no token caps)")
            else:
                for item in scenario.configured_budgets:
                    lines.append(f"    - {item.name}: [{item.state}] {item.detail}")

        for sz in scenario.sizes:
            if explanation.mode == "plan":
                lines.append(f"  Size {sz.size} (pages={sz.call_count}):")
            else:
                row_status = "PASS" if sz.passed else f"FAIL ({', '.join(sz.failure_reasons)})"
                pct = f"{sz.delta_percent:+.2f}%" if sz.delta_percent is not None else "n/a"
                lines.append(
                    f"  Size {sz.size} (pages={sz.call_count}) — {row_status} | "
                    f"Tokens: {sz.baseline_tokens} -> {sz.current_tokens} "
                    f"({sz.delta_tokens:+d}, {pct}) | "
                    f"Bytes: {sz.baseline_bytes} -> {sz.current_bytes} ({sz.delta_bytes:+d}) | "
                    f"Per useful result: {_format_optional_num(sz.baseline_per_useful)} -> "
                    f"{_format_optional_num(sz.current_per_useful)}"
                )
                lines.append(
                    f"    Trials: baseline={sz.baseline_trials_summary}; "
                    f"current={sz.current_trials_summary}"
                )
                if (note := sz.cost_note) is not None:
                    lines.append(f"    Cost note: {note}")
                lines.append(
                    f"    Budgets ({scenario.budget_source}; "
                    f"budget_passed={str(sz.budget_passed).lower()}):"
                )
                if scenario.budget_source == "none configured":
                    lines.append(
                        "      none configured (no token caps enforced; budget_passed=true)"
                    )
                else:
                    for item in sz.budgets:
                        lines.append(f"      - {item.name}: [{item.state}] {item.detail}")

            for proj in sz.projections:
                label = _plan_report._check_label(proj.role, proj.name)
                if explanation.mode == "plan":
                    lines.append(
                        f"    Projection: {label} (adapter={proj.adapter}, "
                        f"channel={proj.channel_scope})"
                    )
                else:
                    lines.append(
                        f"    Projection: {label} [{proj.overall_state}] "
                        f"(adapter={proj.adapter}, channel={proj.channel_scope})"
                    )
                    lines.append(
                        f"      Records: baseline({proj.baseline_records}); "
                        f"current({proj.current_records})"
                    )
                    if len(sz.projections) > 2 and proj.role == "secondary" and proj.scope_note:
                        lines.append(f"      Scope: {proj.scope_note}.")
                for prop in proj.properties:
                    lines.append(f"      - {prop.name}: [{prop.state}] {prop.detail}")
                if proj.unchecked_properties:
                    lines.append(f"      Unchecked: {', '.join(proj.unchecked_properties)}")
                for note in proj.boundary_notes:
                    lines.append(f"      Note: {note}")

    if explanation.issues:
        lines.append("")
        lines.append("Plan diagnostics:")
        ordered = sorted(
            explanation.issues,
            key=lambda item: {"error": 0, "warning": 1, "info": 2}[item["severity"]],
        )
        for issue in ordered[:16]:
            where = f" {issue['scenario']}" if issue["scenario"] is not None else ""
            if issue["size"] is not None:
                where += f"@{issue['size']}"
            if issue["role"] is not None:
                where += " " + _plan_report._check_label(issue["role"], issue["check"])
            lines.append(
                f"  {issue['severity'].upper()} {issue['code']}{where}: "
                f"{issue['message']} {issue['hint']}"
            )
        if len(ordered) > 16:
            lines.append(f"  {len(ordered) - 16} more issues; use --json for the complete list.")

    lines.append("")
    lines.append("Boundaries:")
    for boundary in explanation.boundaries:
        lines.append(f"  - {boundary}")

    return "\n".join(lines)
