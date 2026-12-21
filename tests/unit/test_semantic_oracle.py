"""The production system is queried only after the independent expected results are fixed."""

from itertools import combinations, combinations_with_replacement, permutations, product
from typing import Any

import pytest
from pydantic import ValidationError

from mcpbudget.assertions import AssertionSpec, compose_assertions, validate_shared_projection
from mcpbudget.models import InspectionError
from tests.semantic_reference import Rule, full, holds, original, universe


def accepts(rules: tuple[Rule, ...]) -> bool:
    try:
        specs = [
            compose_assertions(AssertionSpec.model_validate(rule), None, None) for rule in rules
        ]
        validate_shared_projection(specs)
    except (InspectionError, ValidationError):
        return False
    return True


def test_original_41472() -> None:
    yes = no = 0
    for group in original():
        for (one, a), (two, b) in product(group, repeat=2):
            expected = bool(a & b)
            assert accepts((one, two)) == expected, (one, two)
            yes += int(expected)
            no += int(not expected)
    assert (yes, no) == (2112, 39360)


def multi_counts(k: int) -> tuple[int, int, int, int]:
    rows, choices = universe()
    first = full(rows)
    candidates = list(permutations(rows))
    solutions = [{i for i, seq in enumerate(candidates) if holds(seq, rule)} for rule in choices]
    yes = no = fp = fn = 0
    for indexes in combinations_with_replacement(range(len(choices)), k - 1):
        expected = bool(set.intersection(*(solutions[i] for i in indexes)))
        found = accepts((first, *(choices[i] for i in indexes)))
        yes += int(expected)
        no += int(not expected)
        fp += int(found and not expected)
        fn += int(not found and expected)
    return yes, no, fp, fn


@pytest.mark.parametrize("k", [3, 4, 5])
def test_shared_witness(k: int) -> None:
    yes, no, fp, fn = multi_counts(k)
    assert yes and no and (fp, fn) == (0, 0), (yes, no, fp, fn)


def test_pairwise_does_not_imply_joint() -> None:
    rows, rules = universe()
    triple = (full(rows), rules[0], rules[1])
    # All rows over the two ID domains, including the swapped association.
    domain = [{"id": i, "alt": a} for i, a in product("ab", "xy")] + rows
    for pair in combinations(triple, 2):
        assert any(all(holds(seq, r) for r in pair) for seq in product(domain, repeat=2))
        assert accepts(pair)
    assert not any(all(holds(seq, r) for r in triple) for seq in permutations(rows))
    for perm in permutations(triple):
        assert not accepts(perm)


@pytest.mark.parametrize("index", [4, 6])
def test_full_with_partial_keyed_elsewhere(index: int) -> None:
    rows, rules = universe()
    pair = (full(rows), rules[index])
    assert not any(holds(seq, pair[1]) for seq in permutations(rows))
    assert not accepts(pair) and not accepts(pair[::-1])


def test_partial_only_finite_domain() -> None:
    # Each ordered position already fixes its ID. Extra keys can always be
    # erased, and unconstrained values can be replaced by missing fields.
    extras: list[dict[str, Any]] = [{}, {"v": None}, {"v": 1}, {"v": True}]
    domain = [{"id": i, **extra} for i, extra in product("ab", extras)]
    fixed = {"expected_ids": ["a", "b"]}
    choices = [
        {"exact_records": [left, right]}
        for left, right in product([{}, {"v": None}, {"v": 1}, {"v": True}], repeat=2)
    ]
    candidates = [seq for seq in product(domain, repeat=2) if holds(seq, fixed)]
    sets = [{i for i, s in enumerate(candidates) if holds(s, r)} for r in choices]
    for i, j, k in combinations_with_replacement(range(len(choices)), 3):
        expected = bool(sets[i] & sets[j] & sets[k])
        assert accepts((fixed, choices[i], choices[j], choices[k])) == expected


def test_boundary_records() -> None:
    values: list[Any] = [
        None,
        False,
        True,
        1,
        1.0,
        0,
        -0.0,
        0.0,
        2**53 - 1,
        2**53,
        2**63 - 1,
        -(2**63),
        5e-324,
        1.7976931348623157e308,
        "",
        "é",
        "e\u0301",
        [],
        {},
        [1, 2],
        [2, 1],
    ]
    for a, b in product(values, repeat=2):
        rows: list[dict[str, Any]] = [
            {"id": "β", "alt": "🐍", "v": {"items": [a]}},
            {"id": 2**63 - 1, "alt": "猫", "v": False},
        ]
        rule = full([rows[1], dict(rows[0], v={"items": [b]})], "alt")
        assert accepts((full(rows), rule, {"expected_count": 2})) == holds(tuple(rows), rule)
    for k in [3, 4, 5]:
        assert accepts((full([]),) * k)
    assert not accepts((full([{"id": 1}, {"id": "1"}]),))
    assert not accepts((full([{"id": ""}]),))
    assert not accepts((full([{}]),))
    assert accepts(({"expected_count": 2**53 - 1},))
    assert not accepts(({"expected_count": 2**53},))


def test_manifest_and_inline_require_one_witness() -> None:
    rows, choices = universe()
    primary = compose_assertions(
        AssertionSpec(ordered=False, exact_records_mode="full"), {"exact_records": rows}, 2
    )
    second = compose_assertions(AssertionSpec(), choices[0], 2)
    third = compose_assertions(AssertionSpec.model_validate(choices[1]), None, 2)
    with pytest.raises(InspectionError, match="Conflicting"):
        validate_shared_projection([primary, second, third])
    valid = compose_assertions(AssertionSpec(id_field="alt"), {"expected_ids": ["x", "y"]}, 2)
    validate_shared_projection([valid, primary, second])


def test_limited_domain_does_not_prove_conflict() -> None:
    # Searching only string IDs "a" and "b" misses the witness "c".
    requirement: Rule = {"expected_ids": ["c"]}
    assert not any(holds(({"id": i},), requirement) for i in "ab")
    assert holds(({"id": "c"},), requirement)
    assert accepts((requirement, {"expected_count": 1}, {"required_fields": ["id"]}))
