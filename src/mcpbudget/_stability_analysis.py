"""Pure, exhaustive pairwise comparison of compact, complete observations."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from itertools import combinations
from typing import Literal

from ._stability_model import (
    DIMENSIONS,
    EXAMPLES,
    FIELD_DIMENSIONS,
    FIELD_PATH,
    SCOPES,
    Deadline,
    Dimension,
    FieldPath,
    Observation,
    Point,
    Reason,
    Scope,
    Stop,
)

Status = Literal["changed", "unchanged", "not_assessed", "not_applicable"]


@dataclass(frozen=True, slots=True)
class Example:
    scope: Scope
    left: Point
    right: Point
    tool_ids: tuple[int, ...]
    field: FieldPath


@dataclass
class PairFact:
    comparable: bool = False
    fully_comparable: bool = False
    unavailable: bool = False
    changed: bool = False
    affected: set[int] = field(default_factory=set)
    examples: list[tuple[int, ...]] = field(default_factory=list)
    witness_count: int = 0

    def mark(self, tool: int | None = None, partner: int | None = None) -> None:
        if tool is None:
            if self.changed:
                return
            example: tuple[int, ...] = ()
        else:
            if tool in self.affected:
                return
            self.affected.add(tool)
            example = (tool,) if partner is None else (tool, partner)
        self.changed = True
        self.witness_count += 1
        if len(self.examples) < EXAMPLES:
            self.examples.append(example)


@dataclass
class CounterState:
    considered_pairs: int = 0
    evaluated_pairs: int = 0
    partial_pairs: int = 0
    comparable_pairs: int = 0
    fully_comparable_pairs: int = 0
    unavailable_pairs: int = 0
    changed_pairs: int = 0
    affected: set[int] = field(default_factory=set)
    witness_count: int = 0
    examples: list[Example] = field(default_factory=list)

    def add(
        self,
        fact: PairFact,
        scope: Scope,
        key: Dimension,
        left: Point,
        right: Point,
        *,
        completed: bool,
    ) -> None:
        self.evaluated_pairs += int(completed)
        self.partial_pairs += int(not completed)
        self.comparable_pairs += int(fact.comparable)
        self.fully_comparable_pairs += int(completed and fact.fully_comparable)
        self.unavailable_pairs += int(fact.unavailable)
        self.changed_pairs += int(fact.changed)
        self.affected.update(fact.affected)
        self.witness_count += fact.witness_count
        for ids in fact.examples[: max(0, EXAMPLES - len(self.examples))]:
            self.examples.append(Example(scope, left, right, ids, FIELD_PATH[key]))

    @property
    def count_complete(self) -> bool:
        return self.evaluated_pairs == self.considered_pairs and self.partial_pairs == 0

    @property
    def status(self) -> Status:
        if self.changed_pairs:
            return "changed"
        if not self.count_complete or not self.considered_pairs:
            return "not_assessed"
        if self.comparable_pairs:
            return (
                "unchanged"
                if self.fully_comparable_pairs == self.comparable_pairs
                else "not_assessed"
            )
        return "not_assessed" if self.unavailable_pairs else "not_applicable"


@dataclass
class DimensionState:
    fresh_process: CounterState = field(default_factory=CounterState)
    in_process: CounterState = field(default_factory=CounterState)

    def scope(self, scope: Scope) -> CounterState:
        return self.fresh_process if scope == "fresh_process" else self.in_process

    @property
    def status(self) -> Status:
        a, b = self.fresh_process, self.in_process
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
        if a.status == "not_applicable" or b.status == "not_applicable":
            return "not_applicable"
        return "not_assessed"

    @property
    def comparable_pairs(self) -> int:
        return self.fresh_process.comparable_pairs + self.in_process.comparable_pairs

    def examples(self) -> list[Example]:
        # Reserve one witness for each changed scope before filling remaining slots.
        scopes = [s.examples for s in (self.fresh_process, self.in_process) if s.examples]
        if len(scopes) == 2:
            first, second = scopes
            return [first[0], second[0], *first[1:19], *second[1:]][:EXAMPLES]
        return scopes[0][:EXAMPLES] if scopes else []


Check = Callable[[], None]


def _order(left: Observation, right: Observation, result: PairFact, check: Check) -> None:
    rank = {name: index for index, name in enumerate(right.names)}
    ordered = [(name, rank[name]) for name in left.names if name in rank]
    check()
    if len(ordered) < 2:
        return
    result.comparable = result.fully_comparable = True
    # An element participates in an inversion iff it has a larger predecessor
    # or a smaller successor. Two scans recover every affected name in O(n).
    high_name, high = ordered[0]
    for i, (name, value) in enumerate(ordered[1:], 1):
        if i % 128 == 0:
            check()
        if value < high:
            result.mark(name, high_name)
            result.mark(high_name, name)
        if value > high:
            high_name, high = name, value
    low_name, low = ordered[-1]
    for i, (name, value) in enumerate(reversed(ordered[:-1]), 1):
        if i % 128 == 0:
            check()
        if value > low:
            result.mark(name, low_name)
            result.mark(low_name, name)
        if value < low:
            low_name, low = name, value


def _membership(left: Observation, right: Observation, result: PairFact, check: Check) -> None:
    result.comparable = result.fully_comparable = True
    for a, b in ((left, right), (right, left)):
        for i, name in enumerate(a.names):
            if i % 128 == 0:
                check()
            if name not in b.definitions:
                result.mark(name)


def _field(
    left: Observation, right: Observation, result: PairFact, index: int, check: Check
) -> None:
    for i, name in enumerate(left.names):
        if i % 128 == 0:
            check()
        if name in right.definitions:
            result.comparable = result.fully_comparable = True
            if left.definitions[name][index] != right.definitions[name][index]:
                result.mark(name)


def _page_intervals(sizes: tuple[int, ...]) -> Iterable[tuple[int, int, int]]:
    offset = 0
    occurrence: Counter[tuple[int, int]] = Counter()
    for size in sizes:
        key = (offset, size)
        yield (*key, occurrence[key])
        occurrence[key] += 1
        offset += size


def _page_metadata(
    left: Observation,
    right: Observation,
    a: tuple[bytes, ...],
    b: tuple[bytes, ...],
    result: PairFact,
    check: Check,
) -> None:
    if not a or not b:
        result.unavailable = True
        return
    pairs: Iterable[tuple[bytes, bytes]]
    if left.page_sizes == right.page_sizes:
        pairs = zip(a, b, strict=True)
        result.comparable = result.fully_comparable = True
    elif all(x == a[0] for x in a) and all(x == b[0] for x in b):
        # Same uniform value is comparable even when the page partition changes.
        result.comparable = result.fully_comparable = True
        pairs = iter(((a[0], b[0]),))
    else:
        indexed = dict(zip(_page_intervals(right.page_sizes), b, strict=True))
        aligned = [
            (x, indexed[k])
            for k, x in zip(_page_intervals(left.page_sizes), a, strict=True)
            if k in indexed
        ]
        check()
        result.comparable = bool(aligned)
        result.fully_comparable = len(aligned) == len(a) == len(b)
        pairs = iter(aligned)
    for index, (x, y) in enumerate(pairs):
        if index % 128 == 0:
            check()
        if x != y:
            result.mark()


def evaluate(
    key: Dimension, left: Observation, right: Observation, result: PairFact, check: Check
) -> None:
    if left.protocol != right.protocol:
        result.unavailable = True
        return
    if key == "order":
        _order(left, right, result, check)
    elif key == "membership":
        _membership(left, right, result, check)
    elif key in FIELD_DIMENSIONS:
        _field(left, right, result, FIELD_DIMENSIONS.index(key), check)
    elif key == "pagination":
        result.comparable = result.fully_comparable = True
        if left.page_sizes != right.page_sizes:
            result.mark()
    elif key == "server_metadata":
        result.comparable = result.fully_comparable = True
        if left.server_metadata != right.server_metadata:
            result.mark()
    elif key == "cache_metadata":
        if left.cache_metadata is None or right.cache_metadata is None:
            result.unavailable = True
        else:
            _page_metadata(left, right, left.cache_metadata, right.cache_metadata, result, check)
    elif key == "result_metadata":
        _page_metadata(left, right, left.result_metadata, right.result_metadata, result, check)
    else:
        raise ValueError("unknown dimension")


@dataclass
class Analyzer:
    """A pure incremental ledger; each new observation contributes all eligible pairs.

    Bounded analysis after each process preserves already established findings if a
    later process times out. Incomplete pair counters stay marked as lower bounds.
    """

    deadline: Deadline
    dimensions: dict[Dimension, DimensionState] = field(
        default_factory=lambda: {key: DimensionState() for key in DIMENSIONS}
    )
    observations: list[Observation] = field(default_factory=list)
    fresh: list[Observation] = field(default_factory=list)
    interrupted: bool = False
    interruption_reason: Reason | None = None
    cancelled: Callable[[], bool] = lambda: False

    def _check(self) -> None:
        if self.cancelled():
            raise Stop("cancelled")
        self.deadline.check("analysis_deadline")

    def _pair(self, scope: Scope, left: Observation, right: Observation) -> None:
        for key in DIMENSIONS:
            self._check()
            event = PairFact()
            slot = self.dimensions[key].scope(scope)
            try:
                evaluate(key, left, right, event, self._check)
                self._check()
            except Stop:
                # Preserve positively identified differences, without claiming an
                # unfinished pair was evaluated or its affected count complete.
                slot.add(event, scope, key, left.point, right.point, completed=False)
                raise
            slot.add(event, scope, key, left.point, right.point, completed=True)

    def add_process(self, observations: Sequence[Observation]) -> None:
        self.observations.extend(observations)
        if self.interrupted:
            return
        try:
            first = next((obs for obs in observations if obs.point.traversal == 1), None)
            if first is not None:
                for earlier in self.fresh:
                    self._pair("fresh_process", earlier, first)
                self.fresh.append(first)
            for left, right in combinations(observations, 2):
                self._pair("in_process", left, right)
        except Stop as exc:
            self.interrupted = True
            self.interruption_reason = exc.reason

    def finalize(self) -> dict[Dimension, DimensionState]:
        counts = Counter(obs.point.process for obs in self.observations)
        fresh = sum(obs.point.traversal == 1 for obs in self.observations)
        considered = (
            fresh * (fresh - 1) // 2,
            sum(count * (count - 1) // 2 for count in counts.values()),
        )
        for dimension in self.dimensions.values():
            for scope, n in zip(SCOPES, considered, strict=True):
                dimension.scope(scope).considered_pairs = n
        return self.dimensions


def analyze(
    observations: Sequence[Observation], deadline: Deadline
) -> dict[Dimension, DimensionState]:
    """Testable batch form equivalent to chronological incremental analysis."""
    grouped: dict[int, list[Observation]] = {}
    for obs in sorted(observations, key=lambda item: item.point):
        grouped.setdefault(obs.point.process, []).append(obs)
    analyzer = Analyzer(deadline)
    for group in grouped.values():
        analyzer.add_process(group)
    return analyzer.finalize()
