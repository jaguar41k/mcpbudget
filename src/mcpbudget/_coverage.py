"""Contract-only coverage certificates for verification transparency.

This works on already composed AssertionSpecs, not server observations. No
record validation or budget policy is run here. In particular a difference in
syntax is not evidence that two positions accept different rows. Only the
small, value-free summaries leave this module.
"""

from __future__ import annotations

import sys
from collections import defaultdict
from dataclasses import dataclass
from typing import Any, Literal

from .assertions import AssertionSpec, _extract_id, _values_equal
from .inspection import canonical_json

OrderKind = Literal[
    "absent", "single", "vacuous", "indistinguishable", "partial", "id_sequence", "full"
]
OrderSource = Literal["expected_ids", "exact_records"]
# A bounded comparison handles small heterogeneous groups for which no common
# field distinguishes every pair. Never search permutations or unbounded pairs.
_MAX_PAIR_GROUP = 32


@dataclass(frozen=True, slots=True)
class OrderCoverage:
    kind: OrderKind
    sources: tuple[OrderSource, ...] = ()
    partial_in_equal_id_group: bool = False
    closed_row_sequence: bool = False

    @property
    def has_positional_evidence(self) -> bool:
        return self.kind in ("partial", "id_sequence", "full")


def _unique_normalized(values: list[str] | None) -> str | None:
    if values and all(value == values[0] for value in values):
        return values[0]
    return None


def _has_integer_alias(identifier: str) -> bool:
    """Can an integer have this exact normalized spelling? Never parse the string.

    Python's decimal conversion limit (when enabled) also bounds IDs produced by
    _extract_id. Leading zeroes, -0, plus signs and non-ASCII digits have no alias.
    """
    if identifier == "0":
        return True
    digits = identifier[1:] if identifier.startswith("-") else identifier
    if not digits or digits[0] not in "123456789" or not digits.isascii() or not digits.isdigit():
        return False
    limit = sys.get_int_max_str_digits()
    return not limit or len(digits) <= limit


# Canonical JSON is the project's existing lossless typed fingerprint material
# for decoded finite JSON: int, float, bool, strings, signed float zero, nested
# values and absent keys remain distinct. It is not rendered or retained.
_ExactFields = dict[str, str]


def _residual_fields(
    record: dict[str, Any],
    constants: dict[str, Any],
    id_field: str,
    normalized: str | None,
) -> _ExactFields:
    residual: _ExactFields = {}
    for key, value in record.items():
        # Do not overlay arbitrary dictionaries: the compiler has already
        # rejected incompatible types/values. Only remove an actual implication.
        if key in constants and _values_equal(value, constants[key]):
            continue
        if (
            key == id_field
            and isinstance(value, str)
            and value == normalized
            and not _has_integer_alias(value)
        ):
            continue
        residual[key] = canonical_json(value)
    return residual


def _pair_disjoint(left: _ExactFields, right: _ExactFields) -> bool:
    # Listed fields are mutually exclusive only when they require different
    # typed values of at least one common key. Extra keys are allowed.
    if len(left) > len(right):
        left, right = right, left
    return any(key in right and value != right[key] for key, value in left.items())


def _separated(rows: list[_ExactFields]) -> bool:
    """A sufficient (deliberately bounded) certificate of pairwise disjointness."""
    if len(rows) < 2:
        return True
    if any(not row for row in rows):
        return False
    # Partition by the keys common to all remaining slots. Comparing this
    # signature once per row costs at most the size of the listed rules.
    common = set(rows[0])
    for row in rows[1:]:
        common.intersection_update(row)
        if not common:
            break
    keys = sorted(common)
    buckets: dict[tuple[str, ...], list[_ExactFields]] = defaultdict(list)
    for row in rows:
        buckets[tuple(row[key] for key in keys)].append(row)
    for group in buckets.values():
        if len(group) > _MAX_PAIR_GROUP:
            return False
        for i, first in enumerate(group):
            if any(not _pair_disjoint(first, second) for second in group[i + 1 :]):
                return False
    return True


def _all_common_values_distinct(records: list[dict[str, Any]]) -> bool:
    """Fast sufficient certificate without allocating per-slot residual maps."""
    common = set(records[0])
    for record in records:
        common.intersection_update(record)
        if not common:
            return False
    keys = sorted(common)
    # The same checked keys occur in every row. Each unique typed tuple is a
    # witness that no other position can accept that row.
    return len({tuple(canonical_json(record[key]) for key in keys) for record in records}) == len(
        records
    )


def order_coverage(spec: AssertionSpec) -> OrderCoverage:
    ids, records = spec.expected_ids, spec.exact_records
    if not spec.ordered or (ids is None and records is None):
        return OrderCoverage("absent")
    count = len(ids) if ids is not None else len(records or [])
    if count <= 1:
        # Preserve the existing distinction for blank listed expectations and
        # zero observations, but say explicitly why there is no relative order.
        configured_slot = (
            bool(ids)
            or bool(records and records[0])
            or (spec.exact_records_mode == "full" and bool(records))
        )
        return OrderCoverage("single" if count == 1 and configured_slot else "vacuous")

    id_classes = len(set(ids)) if ids is not None else 0
    id_signal = id_classes > 1
    # A complete sequence of distinct normalized IDs suffices by itself; no
    # need to replicate thousands of additional listed template constraints.
    if ids is not None and id_classes == count:
        return OrderCoverage("full", ("expected_ids",))
    if records is None:
        return (
            OrderCoverage("id_sequence", ("expected_ids",))
            if id_signal
            else OrderCoverage("indistinguishable")
        )

    raw_distinguishes = any(not _values_equal(records[0], record) for record in records)
    if not raw_distinguishes:
        return (
            OrderCoverage("id_sequence", ("expected_ids",))
            if id_signal
            else OrderCoverage("indistinguishable")
        )

    if spec.exact_records_mode == "full":
        # Every accepted full row matches exactly, not only a fingerprint. A
        # single strict difference proves non-vacuity. Duplicate full rows, if
        # present, cannot be distinguished and swapping them changes no content.
        full_sources: tuple[OrderSource, ...] = (
            ("expected_ids", "exact_records") if id_signal else ("exact_records",)
        )
        return OrderCoverage("full", full_sources, closed_row_sequence=True)

    if _all_common_values_distinct(records):
        distinct_sources: tuple[OrderSource, ...] = (
            ("expected_ids", "exact_records") if id_signal else ("exact_records",)
        )
        return OrderCoverage("full", distinct_sources)

    constants = spec.expected_values or {}
    # expected_total_ids is an unordered multiset. If all IDs in it equal one
    # value, that particular normalized ID is globally required, not positional.
    global_id = _extract_id(constants, spec.id_field) or _unique_normalized(spec.expected_total_ids)

    def normalized_id(i: int) -> str | None:
        return ids[i] if ids is not None else global_id

    # Streaming uniformity test: the common case of all-empty/subsumed
    # templates allocates only one residual map, not O(number of slots).
    first = _residual_fields(records[0], constants, spec.id_field, normalized_id(0))
    exact_signal = any(
        _residual_fields(record, constants, spec.id_field, normalized_id(i)) != first
        for i, record in enumerate(records)
    )
    if not exact_signal:
        return (
            OrderCoverage("id_sequence", ("expected_ids",))
            if id_signal
            else OrderCoverage("indistinguishable")
        )

    residuals = [
        _residual_fields(record, constants, spec.id_field, normalized_id(i))
        for i, record in enumerate(records)
    ]
    fixed_ids = [
        normalized_id(i) or _extract_id(record, spec.id_field) for i, record in enumerate(records)
    ]

    signals: list[OrderSource] = []
    if id_signal:
        signals.append("expected_ids")
    if exact_signal:
        signals.append("exact_records")
    sources = tuple(signals)

    if all(identifier is not None for identifier in fixed_ids):
        # Equal normalized IDs may still be separated by strict typed fields
        # (even the ID field itself, e.g. int 1 vs string "1").
        groups: dict[str | None, list[_ExactFields]] = defaultdict(list)
        for identifier, row in zip(fixed_ids, residuals, strict=True):
            groups[identifier].append(row)
        if all(_separated(group) for group in groups.values()):
            return OrderCoverage("full", sources)
        if len(groups) > 1:
            partial = any(any(row != group[0] for row in group[1:]) for group in groups.values())
            return OrderCoverage("id_sequence", sources, partial_in_equal_id_group=partial)
    elif _separated(residuals):
        return OrderCoverage("full", sources)

    return OrderCoverage("partial", sources)
