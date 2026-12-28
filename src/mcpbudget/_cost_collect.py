"""Opt-in live collection, no retained content and no secondary RPC."""

from __future__ import annotations

from dataclasses import dataclass
from threading import Lock

from . import suite
from ._ab_decision import ABReport, Metrics, ProjectionObservation, RowReport, _reason, row_outcome
from ._ab_evidence import VerifiedPair, projection_codes
from ._ab_plan import PairPlan
from ._ab_profile import pending_profile
from ._cost_model import (
    MAX_BLOCKS,
    MAX_CALL_BYTES,
    MAX_CALLS,
    MAX_RAW_BYTES,
    MAX_ROWS,
    MAX_TOTAL_BLOCKS,
    Coordinate,
    DecisionReceipt,
    Encoding,
    Facts,
    Metric,
    Observation,
    ProjectionReceipt,
    ProjectionShape,
    Role,
    RowShape,
    SideFacts,
    TextBlock,
    TrialReceipt,
    coordinates,
    decision_reason,
    decision_row,
    p50,
    require,
    sdk_nontext_minimum_bytes,
)
from ._cost_observation import CallCapture, CallCoordinate
from .assertions import AssertionSpec, ExtractConfig
from .config import TokenizerConfig
from .inspection import canonical_json
from .models import InspectionError
from .tokenizers import Tiktoken, Tokenizer


def collection_error() -> InspectionError:
    return InspectionError(
        "ab_explain", "Cost observation is incomplete or internally inconsistent."
    )


def admitted_encoding(value: str) -> Encoding:
    if value == "o200k_base":
        return "o200k_base"
    if value == "cl100k_base":
        return "cl100k_base"
    raise collection_error()


def encoding_option(primary: str, compare: str | None) -> Encoding | None:
    if compare is None:
        return None
    if compare == primary or compare not in ("o200k_base", "cl100k_base"):
        raise InspectionError("ab_explain", "Specify a different supported comparison encoding.")
    return "o200k_base" if compare == "o200k_base" else "cl100k_base"


def _projection(extract: ExtractConfig, spec: AssertionSpec) -> ProjectionShape:
    if spec.exact_records is None:
        raise collection_error()
    expected_pages = (
        list(spec.expected_page_counts) if spec.expected_page_counts is not None else None
    )
    shape = ProjectionShape(
        adapter=extract.adapter,
        flattened=extract.flatten_children is not None,
        ordered=spec.ordered,
        expected_count=len(spec.exact_records),
        expected_page_counts=expected_pages,
    )
    # Verify the mapped anonymous receipt against the compiled contract, not
    # just against a second invocation of the same mapper during pair matching.
    if (
        shape.adapter != extract.adapter
        or shape.flattened != (extract.flatten_children is not None)
        or shape.ordered != spec.ordered
        or shape.expected_count != len(spec.exact_records)
        or shape.expected_page_counts != spec.expected_page_counts
    ):
        raise collection_error()
    return shape


def row_shapes(pair: PairPlan) -> list[RowShape]:
    shapes = []
    for i, sc in enumerate(pair.candidate.scenarios, 1):
        effective = pair.candidate.default_budget.merged_with(sc.budgets).model_dump()
        for row in sc.size_plans:
            budget = suite.WorkloadBudget.model_validate(effective)
            projections = (
                _projection(sc.extract, row.assertions),
                *(_projection(c.extract, c.assertions) for c in row.secondary_checks),
            )
            shape = RowShape(
                scenario=i,
                size=row.size,
                pages=row.call_count,
                projections=list(projections),
                parity_required=sc.require_text_structured_equivalence,
                candidate_budget=budget,
            )
            if (
                (shape.scenario, shape.size, shape.pages) != (i, row.size, row.call_count)
                or tuple(shape.projections) != projections
                or shape.parity_required != sc.require_text_structured_equivalence
                or canonical_json(shape.candidate_budget.model_dump()) != canonical_json(effective)
            ):
                raise collection_error()
            shapes.append(shape)
    return shapes


def prepare_shapes(pair: PairPlan) -> list[RowShape]:
    """Fail before any vocabulary download or server startup for known limit mismatches."""
    if (
        pair.total_calls > MAX_CALLS
        or sum(len(sc.size_plans) for sc in pair.candidate.scenarios) > MAX_ROWS
        or any(
            not len('{"content":[]}') <= plan.max_response_bytes <= MAX_CALL_BYTES
            or any(
                len(row.canonical_arguments.encode("utf-8")) > MAX_CALL_BYTES
                for sc in plan.scenarios
                for row in sc.size_plans
            )
            for plan in (pair.reference, pair.candidate)
        )
    ):
        raise InspectionError(
            "ab_explain_limit",
            "Cost diagnostics exceed the planned call, row, argument or response limits.",
        )
    # The offline bound and live preflight use the same schema admission.
    try:
        sdk_nontext_minimum_bytes()
    except (ValueError, TypeError, IndexError, AttributeError):
        raise InspectionError("ab_explain", "Unsupported SDK content shape.") from None
    return row_shapes(pair)


def load_comparison(encoding: Encoding | None) -> Tokenizer | None:
    if encoding is None:
        return None
    pending_profile(encoding)
    return Tiktoken(TokenizerConfig(encoding=encoding))


@dataclass(slots=True)
class CollectionLimits:
    """One pair's counters, shared only by its explicit sequential side observers."""

    raw_bytes: int = 0
    content_blocks: int = 0

    def charge(self, byte_count: int, content_count: int) -> None:
        if (
            type(byte_count) is not int
            or type(content_count) is not int
            or not 0 <= byte_count <= MAX_CALL_BYTES
            or not 0 <= content_count <= MAX_BLOCKS
            or self.raw_bytes + byte_count > MAX_RAW_BYTES
            or self.content_blocks + content_count > MAX_TOTAL_BLOCKS
        ):
            raise InspectionError(
                "ab_explain_limit", "Cost diagnostics exceeded their response or block limits."
            )
        self.raw_bytes += byte_count
        self.content_blocks += content_count

    def check_totals(self, *sides: SideFacts) -> None:
        if self.raw_bytes != sum(
            o.raw.utf8_bytes for side in sides for o in side.observations
        ) or self.content_blocks != sum(
            o.content_count for side in sides for o in side.observations
        ):
            raise collection_error()


def _projection_fields(receipt: ProjectionReceipt) -> tuple[int, tuple[int, ...] | None, bool]:
    return (
        receipt.records,
        tuple(receipt.page_counts) if receipt.page_counts is not None else None,
        receipt.failed,
    )


def _projection_receipt(
    records: int, page_counts: list[int] | None, failed: bool
) -> ProjectionReceipt:
    expected = records, tuple(page_counts) if page_counts is not None else None, failed
    result = ProjectionReceipt(
        records=records,
        page_counts=list(expected[1]) if expected[1] is not None else None,
        failed=failed,
    )
    require(_projection_fields(result) == expected, "Mapped projection receipt differs.")
    return result


def _trial_receipt(trial: suite._Trial, planned: suite.PlannedSize) -> TrialReceipt:
    receipts = [
        _projection_receipt(
            trial.returned_record_count,
            trial.page_record_counts,
            bool(projection_codes(trial, None)),
        )
    ]
    for check in planned.secondary_checks:
        receipts.append(
            _projection_receipt(
                trial.secondary_counts[check.name],
                (trial.secondary_page_record_counts or {}).get(check.name),
                bool(projection_codes(trial, check.name)),
            )
        )
    expected = tuple(_projection_fields(p) for p in receipts)
    parity_failed = any(code.startswith("channel:") for code in trial.errors)
    receipt = TrialReceipt(
        response_tokens=trial.response_tokens,
        response_bytes=trial.response_bytes,
        structured_tokens=trial.structured_tokens,
        structured_bytes=trial.structured_bytes,
        text_tokens=trial.text_tokens,
        valid_primary_records=trial.valid_record_count,
        projections=receipts,
        parity_failed=parity_failed,
        content_group=trial.content_group,
    )
    require(
        receipt.response_tokens == trial.response_tokens
        and receipt.response_bytes == trial.response_bytes
        and receipt.structured_tokens == trial.structured_tokens
        and receipt.structured_bytes == trial.structured_bytes
        and receipt.text_tokens == trial.text_tokens
        and receipt.valid_primary_records == trial.valid_record_count
        and tuple(_projection_fields(p) for p in receipt.projections) == expected
        and receipt.parity_failed == parity_failed
        and receipt.content_group == trial.content_group
        and receipt.correct == (not trial.errors),
        "Mapped original trial receipt differs.",
    )
    return receipt


def trial_receipts(
    side: suite.WorkloadBaseline, plan: suite.WorkloadExecutionPlan
) -> list[list[TrialReceipt]]:
    return [
        [_trial_receipt(t, planned_row) for t in result.trials]
        for scenario, planned_sc in zip(side.scenarios, plan.scenarios, strict=True)
        for result, planned_row in zip(scenario.results, planned_sc.size_plans, strict=True)
    ]


class SideCollector:
    """An explicitly single-use observer for one compiled side."""

    def __init__(
        self,
        role: Role,
        plan: suite.WorkloadExecutionPlan,
        rows: list[RowShape],
        comparison: Tokenizer | None,
        limits: CollectionLimits,
    ) -> None:
        self.role = role
        self.plan = plan
        self.rows = rows
        self.comparison = comparison
        self.limits = limits
        self.expected = list(coordinates(rows, plan.repetitions, plan.warmup_runs))
        self.expected_arguments = [(r.scenario, r.size) for r in rows]
        self.started = 0
        self.pending: CallCoordinate | None = None
        self.observations: list[Observation] = []
        self.argument_metrics: list[Metric] = []
        self.catalog_metric: Metric | None = None
        self.catalog_tools = 0
        self.closed = False
        self.opened = False
        self.reserved: tuple[int, int] | None = None
        self.reserved_raw_bytes = 0
        self.reserved_blocks = 0
        self.limit_start: tuple[int, int] | None = None
        self._use_lock = Lock()

    def start(self) -> None:
        with self._use_lock:
            if self.opened or self.closed:
                raise collection_error()
            self.opened = True
            self.limit_start = (self.limits.raw_bytes, self.limits.content_blocks)

    def abort(self) -> None:
        self.closed = True
        self.pending = None
        self.reserved = None

    def reserve(self, coordinate: CallCoordinate, raw_bytes: int, content_count: int) -> None:
        if self.closed or self.pending != coordinate or self.reserved is not None:
            raise collection_error()
        self.limits.charge(raw_bytes, content_count)
        self.reserved = (raw_bytes, content_count)
        self.reserved_raw_bytes += raw_bytes
        self.reserved_blocks += content_count

    def _metric(self, serialized: str, primary: int) -> Metric:
        byte_count = len(serialized.encode("utf-8"))
        comparison = self.comparison.count(serialized) if self.comparison is not None else None
        metric = Metric(utf8_bytes=byte_count, primary_tokens=primary, compare_tokens=comparison)
        if (metric.utf8_bytes, metric.primary_tokens, metric.compare_tokens) != (
            byte_count,
            primary,
            comparison,
        ):
            raise collection_error()
        return metric

    def catalog(self, serialized: str, tokens: int, tool_count: int) -> None:
        if not self.opened or self.closed or self.catalog_metric is not None or self.started:
            raise collection_error()
        try:
            self.catalog_metric = self._metric(serialized, tokens)
            self.catalog_tools = tool_count
        except Exception:
            raise collection_error() from None

    def arguments(self, scenario: int, size: int, serialized: str, tokens: int) -> None:
        index = len(self.argument_metrics)
        if (
            not self.opened
            or self.closed
            or self.catalog_metric is None
            or self.pending is not None
            or index >= len(self.expected_arguments)
            or self.expected_arguments[index] != (scenario, size)
            or self.started >= len(self.expected)
            or (self.expected[self.started].scenario, self.expected[self.started].size)
            != (scenario, size)
        ):
            raise collection_error()
        try:
            self.argument_metrics.append(self._metric(serialized, tokens))
        except Exception:
            raise collection_error() from None

    def begin(self, coordinate: CallCoordinate) -> None:
        if (
            not self.opened
            or self.closed
            or self.catalog_metric is None
            or self.pending is not None
            or self.started >= len(self.expected)
            or self.expected[self.started] != coordinate
            or not self.argument_metrics
            or self.expected_arguments[len(self.argument_metrics) - 1]
            != (coordinate.scenario, coordinate.size)
        ):
            raise collection_error()
        self.started += 1
        self.pending = coordinate

    def complete(
        self, coordinate: CallCoordinate, capture: CallCapture, tokenizer: Tokenizer
    ) -> None:
        if (
            not self.opened
            or self.closed
            or self.pending != coordinate
            or tokenizer.encoding != self.plan.encoding
            or self.reserved != (len(capture.raw_serialized.encode("utf-8")), capture.content_count)
        ):
            raise collection_error()
        try:
            response = self._metric(capture.measured_serialized, capture.response_tokens)
            raw = (
                self._metric(capture.raw_serialized, tokenizer.count(capture.raw_serialized))
                if capture.top_meta
                else response
            )
            if not capture.top_meta and capture.raw_serialized != capture.measured_serialized:
                raise collection_error()
            structured = (
                self._metric(capture.structured_serialized, capture.structured_tokens)
                if capture.structured_serialized is not None
                else None
            )
            if structured is None and capture.structured_tokens != 0:
                raise collection_error()
            blocks = []
            for source in capture.text:
                value = self._metric(source.text, source.primary_tokens)
                block = TextBlock(index=source.index, metric=value)
                if block.index != source.index or block.metric != value:
                    raise collection_error()
                blocks.append(block)
            joined: Metric | None = None
            if len(blocks) == 1:
                joined = blocks[0].metric
            elif blocks:
                text = "\n".join(b.text for b in capture.text)
                joined = self._metric(text, tokenizer.count(text))
            expected_blocks = tuple(blocks)
            observation = Observation(
                coordinate=Coordinate(
                    scenario=coordinate.scenario,
                    size=coordinate.size,
                    phase=coordinate.phase,
                    trial=coordinate.trial,
                    page=coordinate.page,
                ),
                raw=raw,
                response=response,
                top_meta=capture.top_meta,
                content_present=capture.content_present,
                content_count=capture.content_count,
                structured_state=capture.structured_state,
                structured=structured,
                text_blocks=blocks,
                text_joined=joined,
            )
            # A constructed observation can be internally feasible while still
            # disagreeing with this actual call. Compare every mapped field to
            # the ephemeral measurement before dropping the source strings.
            if (
                observation.coordinate.key() != coordinate
                or observation.raw != raw
                or observation.response != response
                or observation.top_meta != capture.top_meta
                or observation.content_present != capture.content_present
                or observation.content_count != capture.content_count
                or observation.structured_state != capture.structured_state
                or observation.structured != structured
                or tuple(observation.text_blocks) != expected_blocks
                or observation.text_joined != joined
                or self.reserved != (observation.raw.utf8_bytes, observation.content_count)
            ):
                raise collection_error()
            observation.check_encoding(self.comparison is not None)
        except InspectionError:
            raise
        except Exception:
            raise collection_error() from None
        self.observations.append(observation)
        self.pending = None
        self.reserved = None

    def finish(self, side: suite.WorkloadBaseline) -> SideFacts:
        # A failed/aborted instance cannot be reused or finished a second time.
        if not self.opened or self.closed:
            raise collection_error()
        self.closed = True
        if (
            self.pending is not None
            or self.reserved is not None
            or self.catalog_metric is None
            or self.started != len(self.expected)
            or len(self.observations) != self.started
            or self.limit_start is None
            or self.reserved_raw_bytes != sum(o.raw.utf8_bytes for o in self.observations)
            or self.reserved_blocks != sum(o.content_count for o in self.observations)
            or self.limits.raw_bytes - self.limit_start[0] != self.reserved_raw_bytes
            or self.limits.content_blocks - self.limit_start[1] != self.reserved_blocks
        ):
            raise collection_error()
        try:
            facts = SideFacts(
                role=self.role,
                primary_encoding=admitted_encoding(side.encoding),
                compare_encoding=(
                    admitted_encoding(self.comparison.encoding)
                    if self.comparison is not None
                    else None
                ),
                planned=self.plan.total_calls,
                started=self.started,
                completed=len(self.observations),
                response_limit=self.plan.max_response_bytes,
                catalog=self.catalog_metric,
                catalog_tools=self.catalog_tools,
                arguments=self.argument_metrics,
                observations=self.observations,
                trials=trial_receipts(side, self.plan),
            )
            facts.check_side(
                self.rows,
                self.plan.repetitions,
                self.plan.warmup_runs,
                dual=self.comparison is not None,
            )
            verify_side_link(facts, side, self.plan)
            return facts
        except InspectionError:
            raise
        except Exception:
            raise collection_error() from None


def verify_side_link(
    facts: SideFacts, side: suite.WorkloadBaseline, plan: suite.WorkloadExecutionPlan
) -> None:
    """Compare only safe coordinates/counts/metrics, never save a private digest."""
    require(
        facts.response_limit == side.max_response_bytes
        and facts.primary_encoding == side.encoding
        and facts.catalog_tools == side.catalog.tool_count
        and facts.catalog.utf8_bytes == side.catalog.total_schema_bytes
        and facts.catalog.primary_tokens == side.catalog.total_schema_tokens
        and facts.planned == plan.total_calls,
        "Original side receipt differs.",
    )
    rows = [r for s in side.scenarios for r in s.results]
    require(len(rows) == len(facts.arguments), "Original row coverage differs.")
    for row, metric in zip(rows, facts.arguments, strict=True):
        require(
            metric.utf8_bytes == len(row.canonical_arguments.encode("utf-8"))
            and metric.primary_tokens == row.argument_tokens,
            "Original argument metric differs.",
        )
    require(facts.trials == trial_receipts(side, plan), "Original trial receipts differ.")


def original_receipt(report: ABReport, rc: int) -> DecisionReceipt:
    require(rc in (0, 1), "Original comparison is incomplete.")
    require(
        report.reason
        == _reason(report.outcome, report.candidate_policy_passed, report.require_reduction),
        "Original comparison reason differs.",
    )
    return DecisionReceipt(
        decision=report.decision,
        outcome=report.outcome,
        exit_code=1 if rc else 0,
        reason=decision_reason(
            report.outcome, report.candidate_policy_state, report.require_reduction
        ),
        candidate_policy_passed=report.candidate_policy_passed,
        candidate_policy_state=report.candidate_policy_state,
        reduction_goal_state=report.reduction_goal_state,
    )


def _verify_projection_receipts(
    trials: list[TrialReceipt], index: int, reported: ProjectionObservation
) -> None:
    projected = [t.projections[index] for t in trials]
    require(
        reported.returned_counts == tuple(p.records for p in projected)
        and reported.page_counts
        == (
            None
            if projected[0].page_counts is None
            else tuple(tuple(p.page_counts or ()) for p in projected)
        )
        and reported.state == ("failed" if any(p.failed for p in projected) else "passed"),
        "Original projection receipts differ.",
    )


def _verify_report_metrics(trials: list[TrialReceipt], reported: Metrics) -> None:
    tokens = [t.response_tokens for t in trials]
    byte_counts = [t.response_bytes for t in trials]
    valid = min(t.valid_primary_records for t in trials)
    correct = all(t.correct for t in trials)
    size_stable = len({(t.response_tokens, t.response_bytes, t.correct) for t in trials}) == 1
    content_stable = len({t.content_group for t in trials}) == 1
    single = len(trials) == 1
    require(
        reported.response_tokens == p50(tokens)
        and reported.response_bytes == p50(byte_counts)
        and reported.structured_tokens == p50([t.structured_tokens for t in trials])
        and reported.structured_bytes == p50([t.structured_bytes for t in trials])
        and reported.text_tokens == p50([t.text_tokens for t in trials])
        and reported.returned_record_count == p50([t.projections[0].records for t in trials])
        and reported.valid_record_count == valid
        and reported.correct == correct
        and reported.response_tokens_min == min(tokens)
        and reported.response_tokens_max == max(tokens)
        and reported.response_bytes_min == min(byte_counts)
        and reported.response_bytes_max == max(byte_counts)
        and reported.trials == len(trials)
        and reported.size_stable_in_observed_trials == (None if single else size_stable)
        and reported.content_stable_in_observed_trials == (None if single else content_stable)
        and reported.stability
        == (
            "single_observation_only"
            if single
            else "stable_in_observed_trials"
            if size_stable and content_stable
            else "varied"
        ),
        "Original measured trial summaries differ.",
    )


def _verify_report_row(
    row: RowShape, a: list[TrialReceipt], b: list[TrialReceipt], reported: RowReport
) -> None:
    # The ordinary report uses its own compiled plan and actual per-trial
    # outcomes. It is an independent mapping witness, not a second invocation
    # of row_shapes()/trial_receipts() which could repeat the same mapping bug.
    _verify_report_metrics(a, reported.reference)
    _verify_report_metrics(b, reported.candidate)
    for trials, parity in ((a, reported.parity_reference), (b, reported.parity_candidate)):
        require(
            parity.state
            == (
                "not_configured"
                if not row.parity_required
                else "failed"
                if any(t.parity_failed for t in trials)
                else "passed"
            ),
            "Original parity receipt differs.",
        )
    require(
        len(row.projections) == len(reported.projections), "Original projection coverage differs."
    )
    for index, (shape, projection) in enumerate(
        zip(row.projections, reported.projections, strict=True)
    ):
        require(
            (shape.adapter, shape.flattened, shape.expected_count)
            == (projection.adapter, projection.flattened_tree, projection.expected_records)
            and (
                tuple(shape.expected_page_counts)
                if shape.expected_page_counts is not None
                else None
            )
            == projection.expected_page_counts
            and projection.concatenated_order
            == (
                "no_relative_order"
                if shape.expected_count < 2
                else "checked"
                if shape.ordered
                else "not_configured"
            ),
            "Original projection shape differs.",
        )
        _verify_projection_receipts(a, index, projection.reference)
        _verify_projection_receipts(b, index, projection.candidate)
    decision, violations = decision_row(row, a, b)
    effective = row.candidate_budget.model_dump()
    require(
        len(reported.policy) == len(effective)
        and {check.name for check in reported.policy} == set(effective),
        "Original effective policy coverage differs.",
    )
    for check in reported.policy:
        limit = effective[check.name]
        require(
            canonical_json(check.limit) == canonical_json(limit)
            and check.state
            == (
                "not_configured"
                if limit is None
                else "failed"
                if check.name in violations
                else "passed"
            ),
            "Original effective policy differs.",
        )
    require(
        (row.scenario, row.size, row.pages)
        == (reported.scenario_index, reported.size, reported.calls_per_trial)
        and reported.reference.response_tokens == decision.reference_tokens
        and reported.candidate.response_tokens == decision.candidate_tokens
        and reported.reference_correct == decision.reference_correct
        and reported.candidate_correct == decision.candidate_correct
        and reported.policy_passed == decision.policy_passed
        and reported.outcome == row_outcome(decision),
        "Original row decision differs.",
    )


def verify_pair_link(
    facts: Facts,
    pair: PairPlan,
    evidence: VerifiedPair,
    report: ABReport,
    rc: int,
) -> None:
    try:
        # The same ordinary validation + comparison has run with the trusted
        # reviewed configs. No pair fields, names, hashes or values are copied.
        require(
            facts.profile == evidence.profile
            and facts.rows == prepare_shapes(pair)
            and facts.repetitions == pair.reference.repetitions
            and facts.warmups == pair.reference.warmup_runs
            and facts.require_reduction == report.require_reduction
            and facts.original == original_receipt(report, rc),
            "Original pair coordinates, policy, profile or decision differ.",
        )
        verify_side_link(facts.a, evidence.reference, pair.reference)
        verify_side_link(facts.b, evidence.candidate, pair.candidate)
        require(len(facts.rows) == len(report.rows), "Original report coverage differs.")
        for row, a, b, reported in zip(
            facts.rows, facts.a.trials, facts.b.trials, report.rows, strict=True
        ):
            _verify_report_row(row, a, b, reported)
    except InspectionError:
        raise
    except Exception:
        raise InspectionError(
            "ab_explain", "Cost evidence does not match the reviewed A/B pair and policy."
        ) from None
