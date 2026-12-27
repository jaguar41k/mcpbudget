"""Versioned, strict catalog-stability reporting and one policy decision.

This module performs no MCP requests. Its validator is reusable by the local CI
adapter and validates consistency, not the truth of observations made by a peer.
"""

from __future__ import annotations

import json
import math
from collections import Counter
from collections.abc import Sequence
from importlib.metadata import version
from typing import Annotated, Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from . import package_version
from ._stability_analysis import CounterState, DimensionState, Example, Status
from ._stability_collect import Series
from ._stability_model import (
    BLOCKING,
    CATALOG_BYTES,
    DIMENSIONS,
    EXAMPLES,
    FIELD_DIMENSIONS,
    FIELD_PATH,
    MODERN,
    SCOPES,
    SERIES_BYTES,
    SERIES_RECORDS,
    Blocking,
    Dimension,
    FieldPath,
    Profile,
    Protocol,
    Reason,
    Scope,
    detection_probability,
)

Count = Annotated[int, Field(ge=0)]
Positive = Annotated[int, Field(ge=1)]
Version = Annotated[
    str, Field(pattern=r"^\d{1,5}\.\d{1,5}\.\d{1,5}(?:[a-zA-Z0-9.+-]{1,30})?$", max_length=50)
]
Decision = Literal["pass", "fail", "inconclusive"]
ObservationFact = Literal["change_observed", "no_change_observed", "insufficient_evidence"]
ExitCode = Literal[0, 1, 2]
MAX_REPORT_BYTES = 1024 * 1024
MARKDOWN_SENTINEL = "<!-- mcpbudget:stability-complete -->"


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False, frozen=True)


class PointReport(Strict):
    process: Positive
    traversal: Positive


class Witness(Strict):
    scope: Scope
    left: PointReport
    right: PointReport
    tool_ids: Annotated[list[Positive], Field(max_length=2)]
    field: FieldPath

    @classmethod
    def from_example(cls, value: Example) -> Witness:
        return cls(
            scope=value.scope,
            left=PointReport(process=value.left.process, traversal=value.left.traversal),
            right=PointReport(process=value.right.process, traversal=value.right.traversal),
            tool_ids=list(value.tool_ids),
            field=value.field,
        )


def expected_scope_status(
    changed: int,
    count_complete: bool,
    considered: int,
    comparable: int,
    fully_comparable: int,
    unavailable: int,
) -> Status:
    if changed:
        return "changed"
    if not count_complete or not considered:
        return "not_assessed"
    if comparable:
        return "unchanged" if fully_comparable == comparable else "not_assessed"
    return "not_assessed" if unavailable else "not_applicable"


class ScopeReport(Strict):
    status: Status
    considered_pairs: Count
    evaluated_pairs: Count
    partial_pairs: Annotated[int, Field(ge=0, le=1)]
    comparable_pairs: Count
    fully_comparable_pairs: Count
    unavailable_pairs: Count
    changed_pairs: Count
    affected_count: Count
    witness_count: Count
    count_complete: bool

    @classmethod
    def from_counter(cls, value: CounterState) -> ScopeReport:
        return cls(
            status=value.status,
            considered_pairs=value.considered_pairs,
            evaluated_pairs=value.evaluated_pairs,
            partial_pairs=value.partial_pairs,
            comparable_pairs=value.comparable_pairs,
            fully_comparable_pairs=value.fully_comparable_pairs,
            unavailable_pairs=value.unavailable_pairs,
            changed_pairs=value.changed_pairs,
            affected_count=len(value.affected),
            witness_count=value.witness_count,
            count_complete=value.count_complete,
        )

    @model_validator(mode="after")
    def coherent(self) -> Self:
        if (
            self.evaluated_pairs + self.partial_pairs > self.considered_pairs
            or self.comparable_pairs + self.unavailable_pairs
            > self.evaluated_pairs + self.partial_pairs
            or self.changed_pairs > self.comparable_pairs
            or self.fully_comparable_pairs > min(self.comparable_pairs, self.evaluated_pairs)
            or self.changed_pairs > self.witness_count
            or self.affected_count > self.witness_count
            or bool(self.witness_count) != bool(self.changed_pairs)
            or self.count_complete
            != (self.evaluated_pairs == self.considered_pairs and not self.partial_pairs)
            or self.status
            != expected_scope_status(
                self.changed_pairs,
                self.count_complete,
                self.considered_pairs,
                self.comparable_pairs,
                self.fully_comparable_pairs,
                self.unavailable_pairs,
            )
        ):
            raise ValueError("inconsistent scope counters")
        return self


def aggregate_status(a: ScopeReport, b: ScopeReport) -> Status:
    if a.changed_pairs or b.changed_pairs:
        return "changed"
    if not a.count_complete or not b.count_complete:
        return "not_assessed"
    if a.comparable_pairs or b.comparable_pairs:
        return (
            "unchanged"
            if all(x.fully_comparable_pairs == x.comparable_pairs for x in (a, b))
            else "not_assessed"
        )
    return "not_applicable" if "not_applicable" in (a.status, b.status) else "not_assessed"


class DimensionReport(Strict):
    status: Status
    fresh_process: ScopeReport
    in_process: ScopeReport
    affected_count: Count
    witness_count: Count
    examples: Annotated[list[Witness], Field(max_length=EXAMPLES)]
    examples_truncated: bool

    @classmethod
    def from_state(cls, value: DimensionState) -> DimensionReport:
        a, b = value.fresh_process, value.in_process
        examples = [Witness.from_example(item) for item in value.examples()]
        count = a.witness_count + b.witness_count
        return cls(
            status=value.status,
            fresh_process=ScopeReport.from_counter(a),
            in_process=ScopeReport.from_counter(b),
            affected_count=len(a.affected | b.affected),
            witness_count=count,
            examples=examples,
            examples_truncated=count > len(examples),
        )

    @property
    def comparable_pairs(self) -> int:
        return self.fresh_process.comparable_pairs + self.in_process.comparable_pairs

    @model_validator(mode="after")
    def coherent(self) -> Self:
        a, b = self.fresh_process, self.in_process
        if (
            self.status != aggregate_status(a, b)
            or not max(a.affected_count, b.affected_count)
            <= self.affected_count
            <= a.affected_count + b.affected_count
            or self.witness_count != a.witness_count + b.witness_count
            or len(self.examples) > self.witness_count
            or self.examples_truncated != (self.witness_count > len(self.examples))
            or bool(self.examples) != bool(self.witness_count)
            or {e.scope for e in self.examples}
            != {scope for scope, group in zip(SCOPES, (a, b), strict=True) if group.changed_pairs}
        ):
            raise ValueError("inconsistent dimension counters or witnesses")
        # Distinct candidate positions/IDs are required; repeated occurrences in
        # different pairs remain independent examples.
        keys = {
            (
                e.scope,
                e.left.process,
                e.left.traversal,
                e.right.process,
                e.right.traversal,
                tuple(e.tool_ids),
            )
            for e in self.examples
        }
        if len(keys) != len(self.examples):
            raise ValueError("duplicate witnesses")
        return self


class Limits(Strict):
    catalog_bytes: Positive
    series_bytes: Positive
    series_records: Positive


class Probability(Strict):
    model: Literal["independent_two_orders"]
    p: Annotated[float, Field(gt=0, lt=1)]
    planned_runs: Annotated[int, Field(ge=2, le=100)]
    planned_detection_probability: Annotated[float, Field(ge=0, le=1)]
    applies_to_completed_plan: bool


class Method(Strict):
    mcpbudget_version: Version
    sdk_version: Version
    protocol_versions: list[Protocol]
    transport: Literal["stdio"]
    level: Literal["sdk_model"]
    profile: Profile
    runs: Annotated[int, Field(ge=2, le=100)]
    in_process: Annotated[int, Field(ge=1, le=10)]
    planned_traversals: Annotated[int, Field(ge=2, le=1000)]
    timeout_seconds: Annotated[float, Field(gt=0, le=300)]
    max_total_seconds: Annotated[float, Field(ge=1, le=3600)]
    max_pages: Annotated[int, Field(ge=1, le=1000)]
    limits: Limits
    probability: Probability | None

    @model_validator(mode="after")
    def coherent(self) -> Self:
        if (
            self.planned_traversals != self.runs * self.in_process
            or self.protocol_versions != sorted(set(self.protocol_versions))
        ):
            raise ValueError("inconsistent sampling plan")
        if self.limits != Limits(
            catalog_bytes=CATALOG_BYTES, series_bytes=SERIES_BYTES, series_records=SERIES_RECORDS
        ):
            raise ValueError("invalid report version 1 limits")
        if self.probability is not None:
            p = self.probability
            if (
                p.planned_runs != self.runs
                or p.planned_detection_probability != detection_probability(p.p, self.runs)
            ):
                raise ValueError("invalid conditional model")
        return self


class Counts(Strict):
    requested: Count
    attempted: Count
    started: Count
    completed: Count
    failed: Count
    not_started: Count
    not_attempted: Count

    @model_validator(mode="after")
    def coherent(self) -> Self:
        if (
            not self.completed <= self.started <= self.attempted <= self.requested
            or self.completed + self.failed != self.attempted
            or self.started + self.not_started != self.requested
            or self.attempted + self.not_attempted != self.requested
        ):
            raise ValueError("inconsistent lifecycle counts")
        return self


class Failure(Strict):
    process: Positive
    traversal: Positive | None
    reason: Reason


class Process(Strict):
    process: Positive
    attempted: bool
    started: bool
    negotiated: bool
    completed: bool
    protocol: Protocol | None
    traversals_started: Count
    traversals_completed: Count
    pages_requested: Count
    pages_received: Count

    @model_validator(mode="after")
    def coherent(self) -> Self:
        if (
            not int(self.completed)
            <= int(self.negotiated)
            <= int(self.started)
            <= int(self.attempted)
            or self.negotiated != (self.protocol is not None)
            or not 0 <= self.traversals_started - self.traversals_completed <= 1
            or not self.traversals_completed <= self.pages_received <= self.pages_requested
            or self.pages_requested - self.pages_received
            > self.traversals_started - self.traversals_completed
            or (not self.negotiated and (self.traversals_started or self.pages_requested))
        ):
            raise ValueError("inconsistent process record")
        return self


class Completeness(Strict):
    processes: Counts
    traversals: Counts
    process_details: Annotated[list[Process], Field(max_length=100)]
    not_started_processes: Annotated[list[Positive], Field(max_length=100)]
    not_started_traversals: Annotated[list[PointReport], Field(max_length=1000)]
    pages_requested: Count
    pages_received: Count
    bytes_consumed: Count
    records_consumed: Count
    reasons: list[Reason]
    failures: Annotated[list[Failure], Field(max_length=100)]
    analysis_complete: bool
    complete: bool


class Policy(Strict):
    fail_on: list[Blocking]
    violations: list[Blocking]
    unassessed: list[Blocking]


def _exceeds_time_limit(elapsed: float, limit: float) -> bool:
    """Compare measured durations with the same tolerance for clock roundoff."""
    return elapsed > limit and not math.isclose(elapsed, limit, rel_tol=1e-12, abs_tol=1e-9)


class Timing(Strict):
    collection_seconds: Annotated[float, Field(ge=0)]
    analysis_seconds: Annotated[float, Field(ge=0)]
    total_seconds: Annotated[float, Field(ge=0)]

    @model_validator(mode="after")
    def coherent(self) -> Self:
        # These phases are sequential, not overlapping. Allow tiny accumulation
        # and representation errors in sums of monotonic-clock differences, but
        # zero elapsed time cannot contain a positive measured phase.
        stages = self.collection_seconds + self.analysis_seconds
        if (self.total_seconds == 0 and stages > 0) or _exceeds_time_limit(
            stages, self.total_seconds
        ):
            raise ValueError("inconsistent observation timing")
        return self


def _pairs(n: int) -> int:
    return n * (n - 1) // 2


def _resource_counts(method: Method, counts_: Completeness) -> None:
    started = counts_.traversals.started
    unfinished = started - counts_.traversals.completed
    # A record is charged before its canonical definition is serialized. At
    # most one last record per unfinished traversal may lack its byte charge;
    # all earlier definitions were charged in full and passed the name check.
    # An accepted SDK Tool model necessarily serializes required inputSchema
    # and a nonempty name, e.g. {"inputSchema":{},"name":"x"}. Unknown lengths,
    # optional properties and the exact rejected final record are not inferred.
    # The first definition of a traversal has no comma; all others do.
    paid = max(0, counts_.records_consumed - unfinished)
    minimum_definition = len(b'{"inputSchema":{},"name":"x"}')
    lower = 2 * started + minimum_definition * paid + max(0, paid - started)
    if counts_.bytes_consumed < min(lower, method.limits.series_bytes) or (
        counts_.records_consumed > 0 and counts_.pages_received == 0
    ):
        raise ValueError("inconsistent catalog record/byte/page charges")


def _example_pair(example: Witness) -> tuple[int, int, int, int]:
    return (
        example.left.process,
        example.left.traversal,
        example.right.process,
        example.right.traversal,
    )


def _witness_inventory(key: Dimension, dimension: DimensionReport, tool_count: int) -> None:
    known: set[int] = set()
    for name, scope in zip(SCOPES, (dimension.fresh_process, dimension.in_process), strict=True):
        examples = [e for e in dimension.examples if e.scope == name]
        if len({_example_pair(e) for e in examples}) > scope.changed_pairs:
            raise ValueError("examples exceed changed pair inventory")
        if not tool_count:
            continue
        # The analyzer marks each primary affected ID at most once per pair.
        # Order examples also give its inversion partner. Only require the
        # partner to count as affected on a fully evaluated scope.
        if len({(_example_pair(e), e.tool_ids[0]) for e in examples}) != len(examples):
            raise ValueError("duplicate primary witness in a pair")
        affected = {e.tool_ids[0] for e in examples}
        if key == "order" and scope.count_complete:
            affected.update(e.tool_ids[1] for e in examples)
        if len(affected) > scope.affected_count or (
            scope.count_complete
            and len(examples) == scope.witness_count
            and len(affected) != scope.affected_count
        ):
            raise ValueError("examples contradict affected scope count")
        known.update(affected)
    if len(known) > dimension.affected_count or (
        tool_count
        and not dimension.examples_truncated
        and dimension.fresh_process.count_complete
        and dimension.in_process.count_complete
        and len(known) != dimension.affected_count
    ):
        raise ValueError("examples contradict affected dimension count")


def _complete_series_counts(
    method: Method, counts_: Completeness, dimensions: dict[Dimension, DimensionReport]
) -> None:
    # On a complete series all observations share a protocol and the two
    # pair scopes form a connected graph: every run's first observation is
    # compared to all other first observations, and each run is compared
    # internally. Uniform membership OR page-size vectors therefore implies
    # the same number of records at every observation. Failed/partial work
    # does not have that implication and must never be treated this way.
    uniform_membership = dimensions["membership"].status == "unchanged"
    uniform_pagination = dimensions["pagination"].status == "unchanged"
    walks = counts_.traversals.completed
    # Every completed traversal is individually capped and no discarded work
    # exists in a complete series. Empty arrays have exactly two bracket bytes.
    if counts_.bytes_consumed > walks * method.limits.catalog_bytes or (
        counts_.records_consumed == 0 and counts_.bytes_consumed != 2 * walks
    ):
        raise ValueError("complete catalog byte charges exceed their possible range")
    if not (uniform_membership or uniform_pagination):
        return
    size, remainder = divmod(counts_.records_consumed, walks)
    if remainder:
        raise ValueError("uniform complete catalogs require integral record counts")
    if uniform_pagination:
        pages, remainder = divmod(counts_.pages_received, walks)
        if (
            remainder
            or not 1 <= pages <= method.max_pages
            or any(p.pages_received != pages * method.in_process for p in counts_.process_details)
        ):
            raise ValueError("uniform page partitions require consistent page counts")
    if uniform_membership:
        # Equal names and all four definition digests imply equal canonical
        # array lengths. Order, page boundaries and server metadata contribute
        # no additional bytes. Membership alone does not guarantee this.
        if counts_.bytes_consumed % walks and all(
            dimensions[key].status == "unchanged" for key in FIELD_DIMENSIONS
        ):
            raise ValueError("identical definitions require equal byte charges per traversal")
        # Distinct series-local IDs are contiguous from 1 because all walks
        # succeeded and they all observed the same set. A comparable pair
        # necessarily has that entire set in common.
        keys: tuple[Blocking, ...] = ("order", *FIELD_DIMENSIONS)
        for key in keys:
            d = dimensions[key]
            required = 2 if key == "order" else 1
            if d.affected_count > size or any(
                tool > size for e in d.examples for tool in e.tool_ids
            ):
                raise ValueError("uniform membership bounds affected tool IDs")
            for scope in (d.fresh_process, d.in_process):
                comparable = scope.considered_pairs if size >= required else 0
                if scope.comparable_pairs != comparable:
                    raise ValueError("uniform membership requires exact comparable pair counts")
                if scope.witness_count > size * scope.changed_pairs:
                    raise ValueError("uniform membership bounds witness occurrences")


def decide(
    complete: bool, dimensions: dict[Dimension, DimensionReport], requested: Sequence[Blocking]
) -> tuple[Policy, ObservationFact, Decision, ExitCode]:
    keys = sorted(set(requested))
    violations = [key for key in keys if dimensions[key].status == "changed"]
    unassessed = [key for key in keys if not dimensions[key].comparable_pairs]
    policy = Policy(fail_on=keys, violations=violations, unassessed=unassessed)
    insufficient = not complete or bool(unassessed)
    changed = any(group.status == "changed" for group in dimensions.values())
    observation: ObservationFact = (
        "change_observed"
        if changed
        else "insufficient_evidence"
        if insufficient
        else "no_change_observed"
    )
    if insufficient:
        return policy, observation, "inconclusive", 2
    if violations:
        return policy, observation, "fail", 1
    return policy, observation, "pass", 0


class StabilityReport(Strict):
    kind: Literal["catalog_stability"]
    report_version: Literal[1]
    method: Method
    completeness: Completeness
    dimensions: dict[Dimension, DimensionReport]
    observation: ObservationFact
    policy: Policy
    decision: Decision
    exit_code: ExitCode
    timing: Timing

    @field_validator("report_version", "exit_code", mode="before")
    @classmethod
    def integer_not_bool(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("integer required")
        return value

    @model_validator(mode="after")
    def coherent(self) -> Self:
        m, c = self.method, self.completeness
        details = c.process_details
        if (
            set(self.dimensions) != set(DIMENSIONS)
            or c.processes.requested != m.runs
            or c.traversals.requested != m.planned_traversals
            or len(details) != m.runs
            or [p.process for p in details] != list(range(1, m.runs + 1))
            or c.reasons != sorted(set(c.reasons))
        ):
            raise ValueError("report inventory mismatch")
        if any(
            p.traversals_started > m.in_process
            or p.pages_requested > p.traversals_started * m.max_pages
            or (p.completed and p.traversals_completed != m.in_process)
            for p in details
        ):
            raise ValueError("per-process traversal mismatch")
        attempted = sum(p.attempted for p in details)
        started = sum(p.started for p in details)
        completed = sum(p.completed for p in details)
        walks_started = sum(p.traversals_started for p in details)
        walks_complete = sum(p.traversals_completed for p in details)
        if (
            c.processes != counts(m.runs, attempted, started, completed)
            or c.traversals
            != counts(m.planned_traversals, walks_started, walks_started, walks_complete)
            or c.pages_requested != sum(p.pages_requested for p in details)
            or c.pages_received != sum(p.pages_received for p in details)
            or c.bytes_consumed < 2 * walks_started
            or c.bytes_consumed > m.limits.series_bytes
            or c.records_consumed > m.limits.series_records
            or c.not_started_processes != [p.process for p in details if not p.started]
            or [(p.process, p.traversal) for p in c.not_started_traversals]
            != [
                (p.process, w)
                for p in details
                for w in range(p.traversals_started + 1, m.in_process + 1)
            ]
            or m.protocol_versions
            != sorted({p.protocol for p in details if p.protocol is not None})
        ):
            raise ValueError("inconsistent collection totals")
        _resource_counts(m, c)
        failures = {f.process: f for f in c.failures}
        if (
            len(failures) != len(c.failures)
            or list(failures) != sorted(failures)
            or set(failures) != {p.process for p in details if p.attempted and not p.completed}
            or any(
                f.reason not in c.reasons
                or (
                    f.traversal is not None
                    and f.traversal != details[f.process - 1].traversals_started
                )
                for f in c.failures
            )
        ):
            raise ValueError("inconsistent failure inventory")
        fresh = sum(p.traversals_completed > 0 for p in details)
        inner = sum(_pairs(p.traversals_completed) for p in details)
        fresh_pairs = _pairs(fresh)
        groups = Counter(p.protocol for p in details if p.traversals_completed)
        compatible_fresh = sum(_pairs(n) for n in groups.values())
        modern_inner = sum(_pairs(p.traversals_completed) for p in details if p.protocol == MODERN)
        fresh_degree = max(0, max(groups.values(), default=0) - 1)
        inner_degree = max(0, max(p.traversals_completed for p in details) - 1)
        records = c.records_consumed
        for key, d in self.dimensions.items():
            if (
                d.fresh_process.considered_pairs != fresh_pairs
                or d.in_process.considered_pairs != inner
            ):
                raise ValueError("inconsistent considered pairs")
            tool_count = 2 if key == "order" else 1 if key in BLOCKING else 0
            # Pair capacities depend only on the completed traversal inventory,
            # protocol, and aggregate records; never infer exact unseen sequences.
            compatible = (
                (_pairs(groups[MODERN]), modern_inner)
                if key == "cache_metadata"
                else (compatible_fresh, inner)
            )
            occurrences = 1 if key == "membership" else 2
            if tool_count and occurrences * d.affected_count > records:
                raise ValueError("affected tool count exceeds processed records")
            for scope, eligible, degree in zip(
                (d.fresh_process, d.in_process),
                compatible,
                (fresh_degree, inner_degree),
                strict=True,
            ):
                unavailable = scope.considered_pairs - eligible
                if (
                    scope.comparable_pairs > eligible
                    or scope.unavailable_pairs > unavailable
                    or (scope.count_complete and scope.unavailable_pairs != unavailable)
                    or (
                        key in ("membership", "pagination", "server_metadata")
                        and scope.count_complete
                        and scope.comparable_pairs != eligible
                    )
                    or (
                        key not in ("cache_metadata", "result_metadata")
                        and scope.comparable_pairs - scope.fully_comparable_pairs
                        > scope.partial_pairs
                    )
                ):
                    raise ValueError("inconsistent comparable pair capacity")
                if tool_count:
                    # Each affected ID for a pair occurs in one (membership) or
                    # both (order/fields) catalogs, and one record can contribute
                    # to at most 'degree' partner observations in this scope.
                    if occurrences * scope.witness_count > records * degree:
                        raise ValueError("witness count exceeds processed records")
                    if key != "membership":
                        # Order needs two common tools at EACH comparable endpoint;
                        # each modeled field needs one. Bound, don't reconstruct,
                        # the number of comparable observations and pair edges.
                        if (
                            scope.comparable_pairs > _pairs(records // tool_count)
                            or 2 * tool_count * scope.comparable_pairs > records * degree
                        ):
                            raise ValueError("comparable tools exceed processed records")
                    if bool(scope.affected_count) != bool(scope.changed_pairs) or (
                        key == "order"
                        and scope.changed_pairs
                        and scope.affected_count < 2
                        and scope.count_complete
                    ):
                        raise ValueError("inconsistent affected count")
                elif scope.affected_count or scope.witness_count != scope.changed_pairs:
                    raise ValueError("invalid informational witness counts")
            for e in d.examples:
                x, y = e.left, e.right
                if (
                    e.field != FIELD_PATH[key]
                    or len(e.tool_ids) != tool_count
                    or len(set(e.tool_ids)) != tool_count
                    or any(i > records for i in e.tool_ids)
                    or x.process > m.runs
                    or y.process > m.runs
                    or x.traversal > details[x.process - 1].traversals_completed
                    or y.traversal > details[y.process - 1].traversals_completed
                    or details[x.process - 1].protocol != details[y.process - 1].protocol
                    or (
                        e.scope == "fresh_process"
                        and not (x.process < y.process and x.traversal == y.traversal == 1)
                    )
                    or (
                        e.scope == "in_process"
                        and not (x.process == y.process and x.traversal < y.traversal)
                    )
                ):
                    raise ValueError("invalid witness scope or boundary")
            _witness_inventory(key, d, tool_count)
        for name in SCOPES:
            # On fully counted scopes all four modeled fields have exactly the
            # same common-name eligibility. Order requires a subset (two names).
            fields = [getattr(self.dimensions[key], name) for key in FIELD_DIMENSIONS]
            order = getattr(self.dimensions["order"], name)
            if all(group.count_complete for group in fields):
                if len({group.comparable_pairs for group in fields}) != 1:
                    raise ValueError("inconsistent common-name field coverage")
                if order.comparable_pairs > fields[0].comparable_pairs:
                    raise ValueError("order comparison requires common-name field coverage")
        all_counted = all(
            d.fresh_process.count_complete and d.in_process.count_complete
            for d in self.dimensions.values()
        )
        collection_reasons = set(c.reasons) - {"unassessed_policy"}
        full = (
            completed == m.runs
            and walks_complete == m.planned_traversals
            and all_counted
            and len(m.protocol_versions) == 1
            and not collection_reasons
        )
        if (
            c.analysis_complete != all_counted
            or c.complete != full
            or (len(m.protocol_versions) > 1) != ("protocol_mismatch" in c.reasons)
            or (m.probability is not None and m.probability.applies_to_completed_plan != c.complete)
        ):
            raise ValueError("inconsistent completeness")
        if full:
            if _exceeds_time_limit(self.timing.total_seconds, m.max_total_seconds):
                raise ValueError("complete observation exceeds its total deadline")
            _complete_series_counts(m, c, self.dimensions)
        policy, observation, decision, code = decide(
            c.complete, self.dimensions, self.policy.fail_on
        )
        if (
            policy != self.policy
            or observation != self.observation
            or decision != self.decision
            or code != self.exit_code
            or ("unassessed_policy" in c.reasons) != bool(policy.unassessed)
        ):
            raise ValueError("inconsistent observation, policy or exit")
        return self


def counts(requested: int, attempted: int, started: int, completed: int) -> Counts:
    return Counts(
        requested=requested,
        attempted=attempted,
        started=started,
        completed=completed,
        failed=attempted - completed,
        not_started=requested - started,
        not_attempted=requested - attempted,
    )


def build(series: Series) -> StabilityReport:
    s = series.settings
    details = [
        Process(
            process=p.index,
            attempted=p.attempted,
            started=p.started,
            negotiated=p.protocol is not None,
            completed=p.completed,
            protocol=p.protocol,
            traversals_started=p.traversals_started,
            traversals_completed=len(p.observations),
            pages_requested=p.pages_requested,
            pages_received=p.pages_received,
        )
        for p in series.processes
    ]
    processes = counts(
        s.runs,
        sum(p.attempted for p in details),
        sum(p.started for p in details),
        sum(p.completed for p in details),
    )
    traversals = counts(
        s.runs * s.in_process,
        sum(p.traversals_started for p in details),
        sum(p.traversals_started for p in details),
        sum(p.traversals_completed for p in details),
    )
    dimensions = {
        key: DimensionReport.from_state(value) for key, value in series.analyzer.finalize().items()
    }
    analysis_complete = all(
        d.fresh_process.count_complete and d.in_process.count_complete for d in dimensions.values()
    )
    protocols = sorted({p.protocol for p in details if p.protocol is not None})
    reasons = set(series.reasons)
    complete = (
        processes.completed == s.runs
        and traversals.completed == s.runs * s.in_process
        and analysis_complete
        and len(protocols) == 1
        and not reasons
    )
    policy, observation, decision, code = decide(complete, dimensions, s.fail_on)
    if policy.unassessed:
        reasons.add("unassessed_policy")
    return StabilityReport(
        kind="catalog_stability",
        report_version=1,
        method=Method(
            transport="stdio",
            level="sdk_model",
            mcpbudget_version=package_version(),
            sdk_version=version("mcp"),
            protocol_versions=protocols,
            profile=s.profile,
            runs=s.runs,
            in_process=s.in_process,
            planned_traversals=s.runs * s.in_process,
            timeout_seconds=series.server.timeout_seconds,
            max_total_seconds=s.max_total_seconds,
            max_pages=series.server.max_pages,
            limits=Limits(
                catalog_bytes=CATALOG_BYTES,
                series_bytes=SERIES_BYTES,
                series_records=SERIES_RECORDS,
            ),
            probability=Probability(
                model="independent_two_orders",
                p=s.probability,
                planned_runs=s.runs,
                planned_detection_probability=detection_probability(s.probability, s.runs),
                applies_to_completed_plan=complete,
            )
            if s.probability is not None
            else None,
        ),
        completeness=Completeness(
            processes=processes,
            traversals=traversals,
            process_details=details,
            not_started_processes=[p.process for p in details if not p.started],
            not_started_traversals=[
                PointReport(process=p.process, traversal=w)
                for p in details
                for w in range(p.traversals_started + 1, s.in_process + 1)
            ],
            pages_requested=sum(p.pages_requested for p in details),
            pages_received=sum(p.pages_received for p in details),
            bytes_consumed=series.budget.consumed_bytes,
            records_consumed=series.budget.consumed_records,
            reasons=sorted(reasons),
            failures=[
                Failure(process=p.index, traversal=p.failure_traversal, reason=p.failure)
                for p in series.processes
                if p.failure is not None
            ],
            analysis_complete=analysis_complete,
            complete=complete,
        ),
        dimensions=dimensions,
        observation=observation,
        policy=policy,
        decision=decision,
        exit_code=code,
        timing=Timing(
            collection_seconds=series.collection_seconds,
            analysis_seconds=series.analysis_seconds,
            total_seconds=series.total_seconds,
        ),
    )


def _unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate JSON key")
    return result


def _reject_constant(_value: str) -> Any:
    raise ValueError("nonfinite JSON value")


def load_report(raw: bytes) -> StabilityReport:
    if not 0 < len(raw) <= MAX_REPORT_BYTES:
        raise ValueError("invalid report size")
    value = json.loads(
        raw.decode("utf-8"), object_pairs_hook=_unique, parse_constant=_reject_constant
    )
    return StabilityReport.model_validate(value)


def json_bytes(report: StabilityReport) -> bytes:
    return (
        json.dumps(
            report.model_dump(mode="json"),
            sort_keys=True,
            ensure_ascii=True,
            separators=(",", ":"),
            allow_nan=False,
        )
        + "\n"
    ).encode("utf-8")


def _is_changed(report: StabilityReport, key: Dimension, scope: Scope) -> bool:
    group = report.dimensions[key]
    return (
        group.fresh_process if scope == "fresh_process" else group.in_process
    ).status == "changed"


def _probability_text(value: float) -> str:
    # For 0 < p < 1 and finite N >= 2 the exact detection probability is
    # strictly inside (0, 1). Binary64 may round to an endpoint; label that
    # approximation explicitly. Interior values use round-trip precision.
    if value == 1.0:
        return "approximately 1 (rounded; exact model < 1)"
    if value == 0.0:
        return "approximately 0 (rounded; exact model > 0)"
    return repr(value)


def _lines(report: StabilityReport) -> list[str]:
    c = report.completeness
    changed = [key for key in DIMENSIONS if report.dimensions[key].status == "changed"]
    if changed:
        facts = ", ".join(
            f"{key} ({', '.join(scope for scope in SCOPES if _is_changed(report, key, scope))})"
            for key in changed
        )
        first = f"Change observed: {facts}."
    elif report.observation == "insufficient_evidence":
        first = (
            "Insufficient evidence; a change has not been established in the observations so far."
        )
    else:
        first = "No change observed in the comparable sample; this does not prove stability."
    if report.decision == "inconclusive":
        decision = "CI: INCONCLUSIVE (exit 2). Evidence or required coverage is incomplete."
    elif report.decision == "fail":
        decision = (
            "CI: FAIL (exit 1). Selected policy violated: "
            + ", ".join(report.policy.violations)
            + "."
        )
    else:
        decision = "CI: PASS (exit 0). No selected policy was violated."
        if changed:
            decision += " Observed changes are outside the blocking policy."
    result = [
        first,
        decision,
        "",
        f"Processes completed {c.processes.completed}/{c.processes.requested}; "
        f"started {c.processes.started}; not started {c.processes.not_started}.",
        f"Traversals completed {c.traversals.completed}/{c.traversals.requested}; "
        f"started {c.traversals.started}; pages received/requested "
        f"{c.pages_received}/{c.pages_requested}.",
        f"Protocol(s): {', '.join(report.method.protocol_versions) or 'not negotiated'}; "
        "SDK model layer, not raw wire bytes.",
        f"Policy: {', '.join(report.policy.fail_on) or 'observation only'}.",
    ]
    if c.reasons:
        result.append("Reasons: " + ", ".join(c.reasons) + ".")
    for failure in c.failures[:20]:
        result.append(
            f"  Process {failure.process}, traversal "
            f"{failure.traversal or 'not started/cleanup'}: {failure.reason}."
        )
    if len(c.failures) > 20:
        result.append(f"  {len(c.failures) - 20} more failures; complete indices in JSON.")
    if report.policy.unassessed:
        result.append(
            "No comparable pair for required: " + ", ".join(report.policy.unassessed) + "."
        )
    result.extend(
        [
            "",
            "Dimension | fresh_process | in_process "
            "(changed/comparable/considered pairs; * lower bound)",
        ]
    )
    for key in DIMENSIONS:
        d = report.dimensions[key]

        def view(scope: ScopeReport) -> str:
            return (
                f"{scope.status} {scope.changed_pairs}/{scope.comparable_pairs}/"
                f"{scope.considered_pairs}{'' if scope.count_complete else '*'}"
            )

        result.append(f"{key} | {view(d.fresh_process)} | {view(d.in_process)}")
        if key in ("cache_metadata", "result_metadata"):
            for label, scope in zip(SCOPES, (d.fresh_process, d.in_process), strict=True):
                if scope.fully_comparable_pairs < scope.comparable_pairs:
                    result.append(
                        f"  {label}: partial page coverage; "
                        f"{scope.fully_comparable_pairs}/{scope.comparable_pairs} "
                        "fully comparable pairs."
                    )
        if key in BLOCKING and d.affected_count:
            result.append(f"  Affected local tool IDs: {d.affected_count} (unique count).")
        for example in d.examples:
            ids = (
                (", tool IDs " + ", ".join(map(str, example.tool_ids))) if example.tool_ids else ""
            )
            result.append(
                f"  {example.scope}: P{example.left.process}/T{example.left.traversal} <-> "
                f"P{example.right.process}/T{example.right.traversal}, {example.field}{ids}."
            )
        if d.examples_truncated:
            result.append(
                f"  Examples limited to {len(d.examples)} of {d.witness_count} candidate witnesses."
            )
    if report.method.probability is not None:
        p = report.method.probability
        result.extend(
            [
                "",
                "Conditional model of two orders, independent fresh starts: "
                f"p={p.p!r}, N={p.planned_runs}; planned probability of observing both = "
                f"{_probability_text(p.planned_detection_probability)}.",
                "The full plan was completed; the assumptions and probability are not measured."
                if p.applies_to_completed_plan
                else "The plan was not completed; this is not an achieved probability.",
            ]
        )
    if report.decision == "inconclusive":
        action = "Resolve the reported coverage/collection issue and run the series again."
    elif "order" in changed:
        action = (
            "Review tool registration order; consider sorting if order matters. "
            "Clients may already sort."
        )
    elif changed:
        action = "Review the reported dimension and corresponding server definitions or metadata."
    else:
        action = "Repeat using an appropriate profile and choose an explicit policy for CI."
    result.extend(
        [
            "",
            f"Next: {action}",
            "Repeated local starts execute the reviewed command. This does not establish "
            "protocol violations, provider costs, cache invalidation or "
            "arbitrary server equivalence.",
        ]
    )
    return result


def render_text(report: StabilityReport) -> str:
    return "\n".join(_lines(report)) + "\n"


def render_markdown(report: StabilityReport) -> str:
    lines = _lines(report)
    footer = "\n" + MARKDOWN_SENTINEL + "\n" if report.exit_code in (0, 1) else ""
    # All strings are fixed labels or bounded numeric IDs; no untrusted names or keys.
    return (
        "## MCPBudget · Catalog stability\n\n"
        + "\n".join(lines[:2])
        + "\n\n```text\n"
        + "\n".join(lines[3:])
        + "\n```\n"
        + footer
    )
