"""Finite witness semantics. Only standard library, no imports from the planner or runtime."""

from __future__ import annotations

import json
from itertools import permutations, product
from typing import Any

Row = dict[str, Any]
Rule = dict[str, Any]


def encode(value: Any) -> str:
    return json.dumps(
        value, sort_keys=True, ensure_ascii=True, allow_nan=False, separators=(",", ":")
    )


def identifier(value: Any) -> str | None:
    if type(value) is int or (type(value) is str and value):
        return str(value)
    return None


def contains(row: Row, fields: Row) -> bool:
    return all(k in row and encode(row[k]) == encode(v) for k, v in fields.items())


def holds(rows: tuple[Row, ...], rule: Rule) -> bool:
    """Single measured page. Exact rows are compared by enumerating bijections."""
    if len(rows) != rule.get("expected_count", len(rows)):
        return False
    if rule.get("expected_page_counts", [len(rows)]) != [len(rows)]:
        return False
    if any(
        not contains(row, rule.get("expected_values", {}))
        or any(row.get(k) is None for k in rule.get("required_fields", []))
        for row in rows
    ):
        return False
    ordered = rule.get("ordered", True)
    exact = rule.get("exact_records")
    ids = [identifier(row.get(rule.get("id_field", "id"))) for row in rows]
    if (
        rule.get("unique_ids", True)
        or rule.get("cross_page_unique")
        or (exact is not None and not ordered)
    ):
        if None in ids or len(ids) != len(set(ids)):
            return False
    for name in ("expected_ids", "expected_total_ids"):
        if name in rule:
            if None in ids:
                return False
            if name == "expected_ids" and ordered:
                if ids != rule[name]:
                    return False
            elif sorted(str(x) for x in ids) != sorted(rule[name]):
                return False
    if exact is None:
        return True
    if len(exact) != len(rows):
        return False
    full = rule.get("exact_records_mode") == "full"
    return any(
        all(
            encode(a) == encode(b) if full else contains(a, b)
            for a, b in zip(candidate, exact, strict=True)
        )
        for candidate in ([rows] if ordered else permutations(rows))
    )


def original() -> list[list[tuple[Rule, set[str]]]]:
    corpus = []
    for n in range(4):
        options = []
        for perm, value, field, ordered in product(
            permutations(range(n)), [False, 0, 0.0, -0.0], ["id", "alt"], [False, True]
        ):
            rows = [
                {"id": i, "alt": chr(97 + perm[i]), "body": {"list": [value, i]}} for i in range(n)
            ]
            for data in [rows, rows[::-1]] if n >= 2 else [rows]:
                rule = full(data, field, ordered)
                options.append(
                    (rule, {encode(seq) for seq in permutations(data) if holds(seq, rule)})
                )
        corpus.append(options)
    return corpus


def full(rows: list[Row], field: str = "id", ordered: bool = False) -> Rule:
    return dict(exact_records=rows, exact_records_mode="full", id_field=field, ordered=ordered)


def universe() -> tuple[list[Row], list[Rule]]:
    rows = [
        dict(id="a", alt="x", third="猫", v={"t": [False, [], {}]}),
        dict(id="b", alt="y", third="🐍", v={"t": [1, None, ""]}),
    ]
    rules: list[Rule] = [
        {"expected_ids": ["a", "b"]},
        {"id_field": "alt", "expected_ids": ["y", "x"]},
        {"id_field": "third", "expected_ids": ["猫", "🐍"]},
        {"id_field": "third", "expected_ids": ["🐍", "猫"]},
        {
            "ordered": False,
            "id_field": "alt",
            "exact_records": [{"alt": "x", "id": "b"}, {"alt": "y"}],
        },
        {
            "ordered": False,
            "id_field": "third",
            "exact_records": [{"third": "🐍", "alt": "y"}, {"third": "猫"}],
        },
        {
            "ordered": False,
            "id_field": "alt",
            "exact_records": [{"alt": "x", "extra": None}, {"alt": "y"}],
        },
        {"id_field": "alt", "expected_total_ids": ["y", "x"], "cross_page_unique": True},
        {"exact_records": [{"id": "a", "v": rows[0]["v"]}, {"id": "b"}]},
        {"id_field": "alt", "exact_records": [{"alt": "y"}, {"alt": "x"}]},
        {"id_field": "missing", "unique_ids": True},
        {"id_field": "alt", "unique_ids": False, "expected_ids": ["x", "x"]},
        full(rows[::-1], "third"),
        full(rows, "alt", True),
    ]
    return rows, rules
