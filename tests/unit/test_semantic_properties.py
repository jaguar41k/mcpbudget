"""Generated witness tests with fixed seeds, shrinking and an opt-in longer run."""

import os
from itertools import permutations
from typing import Any

from hypothesis import Phase, given, seed, settings
from hypothesis import strategies as st

from mcpbudget.assertions import (
    AssertionSpec,
    compose_assertions,
    evaluate_assertions,
    evaluate_cross_page,
)
from tests.semantic_reference import Row, Rule, full, holds
from tests.unit.test_semantic_oracle import accepts

PROFILE = settings(
    max_examples=2000 if os.getenv("MCPBUDGET_EXTENDED") == "1" else 150,
    database=None,
    deadline=None,
    phases=(Phase.generate, Phase.shrink),
    print_blob=True,
)
values = st.recursive(
    st.one_of(
        st.none(),
        st.booleans(),
        st.integers(-(2**63), 2**63 - 1),
        st.floats(allow_nan=False, allow_infinity=False),
        st.sampled_from(["", "β", "é", "e\u0301", "猫"]),
    ),
    lambda item: st.one_of(
        st.lists(item, max_size=3),
        st.dictionaries(st.sampled_from(["id", "β", "v"]), item, max_size=2),
    ),
    max_leaves=6,
)


def records(items: list[Any]) -> list[Row]:
    return [{"id": str(i), "alt": f"猫{i}", "c": 100 - i, "v": v} for i, v in enumerate(items)]


@seed(33001)
@PROFILE
@given(st.lists(values, max_size=4), st.data())
def test_witness_invariance(items: list[Any], data: st.DataObject) -> None:
    rows = records(items)
    shuffled = list(data.draw(st.permutations(rows)))
    partial: Rule = {
        "ordered": False,
        "id_field": "c",
        "exact_records": [{"c": r["c"], "v": r["v"]} for r in shuffled],
    }
    group = (full(shuffled), full(rows, "alt"), partial, {"expected_ids": [r["id"] for r in rows]})
    for rule in group:
        assert holds(tuple(rows), rule)
    assert accepts(group)
    assert accepts(tuple(data.draw(st.permutations(group))) + (partial,))
    renamed = [{"another": r["id"], **{k: v for k, v in r.items() if k != "id"}} for r in shuffled]
    assert accepts((full(renamed, "another"), partial, full(renamed[::-1], "alt")))


@seed(33002)
@PROFILE
@given(st.lists(values, min_size=2, max_size=4), st.data(), st.booleans())
def test_associations_and_monotonicity(items: list[Any], data: st.DataObject, swap: bool) -> None:
    rows = records(items)
    target = [dict(row) for row in rows]
    if swap:
        target[0]["alt"], target[1]["alt"] = target[1]["alt"], target[0]["alt"]
    rule: Rule = {
        "id_field": "alt",
        "ordered": False,
        "exact_records": [{"alt": r["alt"], "id": r["id"]} for r in target],
    }
    pair = (full(rows), rule)
    expected = any(holds(seq, rule) for seq in permutations(rows))
    assert accepts(pair) == accepts(pair[::-1]) == expected
    extended = pair + ({"id_field": "c", "expected_ids": [str(r["c"]) for r in rows]},)
    assert accepts(extended) == expected
    assert accepts(tuple(data.draw(st.permutations(extended))) + (rule,)) == expected
    assert not accepts((*extended, {"expected_count": 0}))


@seed(33003)
@PROFILE
@given(st.lists(values, max_size=4), st.data(), st.booleans(), st.booleans())
def test_runtime_and_planning(
    items: list[Any], data: st.DataObject, ordered: bool, mutate: bool
) -> None:
    rows = records(items)
    observed = [dict(row) for row in data.draw(st.permutations(rows))]
    if observed and mutate:
        observed[0].pop(data.draw(st.sampled_from(["alt", "v"])))
    rule = full(rows, "alt", ordered)
    expected = holds(tuple(observed), rule)
    spec = compose_assertions(AssertionSpec.model_validate(rule), None, None)
    assert evaluate_assertions(observed, spec).correct == expected
    assert accepts((full(observed, ordered=True), rule)) == expected
    total: Rule = {
        "expected_total_ids": [r["alt"] for r in rows],
        "id_field": "alt",
        "cross_page_unique": True,
    }
    check = AssertionSpec.model_validate(total)
    assert (not evaluate_cross_page([observed[:1], observed[1:]], check)) == holds(
        tuple(observed), total
    )
