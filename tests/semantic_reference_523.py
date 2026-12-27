"""Independent, standard-library finite model for the Phase 5.2.3 report oracle.

Domain: decoded finite JSON dictionaries, small (2--4) catalogs, strict values,
integer/nonempty string IDs, ordered/ID-keyed exact matching and cross-page
count/union predicates. No calls to production code. Exhaustion is restricted to
this domain; record mutation witnesses do not assert general satisfiability.
"""

from __future__ import annotations

import json
from collections import Counter
from itertools import permutations
from typing import Any

Row = dict[str, Any]
Rule = dict[str, Any]


def encoded(value: Any) -> str:
    return json.dumps(
        value, ensure_ascii=True, sort_keys=True, allow_nan=False, separators=(",", ":")
    )


def external_id(value: Any) -> str | None:
    if type(value) is int:
        return str(value)
    if type(value) is str and value:
        return value
    return None


def has_fields(row: Row, fields: Row) -> bool:
    return all(k in row and encoded(row[k]) == encoded(v) for k, v in fields.items())


def satisfies(rows: list[Row], rule: Rule, page_counts: list[int] | None = None) -> bool:
    """Use explicit conjunction and bijections, never production matching/indexes."""
    if "expected_count" in rule and len(rows) != rule["expected_count"]:
        return False
    if "expected_page_counts" in rule and rule["expected_page_counts"] != (
        page_counts if page_counts is not None else [len(rows)]
    ):
        return False
    if any(not has_fields(row, rule.get("expected_values", {})) for row in rows):
        return False
    if any(
        any(key not in row or row[key] is None for key in rule.get("required_fields", []))
        for row in rows
    ):
        return False
    field = rule.get("id_field", "id")
    ids = [external_id(row.get(field)) for row in rows]
    ordered = rule.get("ordered", True)
    templates = rule.get("exact_records")
    unique = (
        rule.get("unique_ids", True)
        or rule.get("cross_page_unique", False)
        or (not ordered and templates is not None)
    )
    if unique and (None in ids or len(set(ids)) != len(ids)):
        return False
    expected = rule.get("expected_ids")
    if expected is not None:
        if None in ids:
            return False
        if ordered and ids != expected:
            return False
        if not ordered and Counter(ids) != Counter(expected):
            return False
    total = rule.get("expected_total_ids")
    if total is not None and (None in ids or Counter(ids) != Counter(total)):
        return False
    if templates is None:
        return True
    if len(templates) != len(rows):
        return False
    full = rule.get("exact_records_mode", "listed_fields") == "full"
    alternatives = [tuple(rows)] if ordered else permutations(rows)
    return any(
        all(
            encoded(actual) == encoded(expected_row) if full else has_fields(actual, expected_row)
            for actual, expected_row in zip(permutation, templates, strict=True)
        )
        for permutation in alternatives
    )


def swapped(rows: list[Row], first: int, second: int) -> list[Row]:
    output = list(rows)
    output[first], output[second] = output[second], output[first]
    return output


def permitted(rows: list[Row], rule: Rule) -> list[tuple[int, ...]]:
    return [
        order
        for order in permutations(range(len(rows)))
        if satisfies([rows[i] for i in order], rule)
    ]


VALUE_DOMAIN: tuple[Any, ...] = (
    None,
    False,
    True,
    0,
    1,
    -1,
    0.0,
    -0.0,
    1.0,
    "A",
    "B",
    "C",
    "D",
    "",
    "0",
    "1",
    "01",
    "-0",
    "-1",
    "α",
    "different",
    {"nested": [True, 1]},
    {"nested": [1, True]},
    [],
)


def find_position_witness(rows: list[Row], rule: Rule) -> tuple[list[Row], int, int] | None:
    """Find a catalog accepted before a distinguishable transposition is rejected.

    Search the supplied catalog and single-row, single-key finite mutations.
    Missing keys and strict-type substitutions are separate candidates. Absence
    of a witness here is inconclusive outside the documented finite domain.
    """
    if not rule.get("ordered", True) or (
        rule.get("expected_ids") is None and rule.get("exact_records") is None
    ):
        return None
    n = len(rows)

    def examine(candidate: list[Row]) -> tuple[list[Row], int, int] | None:
        if not satisfies(candidate, rule):
            return None
        for i in range(n):
            for j in range(i + 1, n):
                if encoded(candidate[i]) != encoded(candidate[j]) and not satisfies(
                    swapped(candidate, i, j), rule
                ):
                    return candidate, i, j
        return None

    witness = examine(rows)
    if witness is not None:
        return witness
    keys = set().union(*(row.keys() for row in rows))
    keys.update((rule.get("id_field", "id"), "extra", *rule.get("expected_values", {})))
    for template in rule.get("exact_records", []):
        keys.update(template)
    for i, original in enumerate(rows):
        for key in sorted(keys):
            if key in original:
                variant = dict(original)
                del variant[key]
                catalog = list(rows)
                catalog[i] = variant
                witness = examine(catalog)
                if witness is not None:
                    return witness
            for value in VALUE_DOMAIN:
                if key in original and encoded(original[key]) == encoded(value):
                    continue
                catalog = list(rows)
                catalog[i] = {**original, key: value}
                witness = examine(catalog)
                if witness is not None:
                    return witness
    return None


def observed_changes(rows: list[Row], rule: Rule, indices: tuple[int, ...]) -> dict[str, bool]:
    """Independent facts about observable changes, not a coverage classification."""
    moved = [rows[i] for i in indices]
    id_field = rule.get("id_field", "id")
    local = rule.get("exact_records", [{} for _ in rows])
    fixed = rule.get("expected_values", {})
    bound_keys = [set(template) | set(fixed) for template in local]
    return {
        "content": encoded(rows) != encoded(moved),
        "id_sequence": [external_id(r.get(id_field)) for r in rows]
        != [external_id(r.get(id_field)) for r in moved],
        "listed_fields": any(
            encoded({k: a[k] for k in keys if k in a}) != encoded({k: b[k] for k in keys if k in b})
            for a, b, keys in zip(rows, moved, bound_keys, strict=True)
        ),
        "other_fields": any(
            encoded({k: v for k, v in a.items() if k not in keys})
            != encoded({k: v for k, v in b.items() if k not in keys})
            for a, b, keys in zip(rows, moved, bound_keys, strict=True)
        ),
    }
