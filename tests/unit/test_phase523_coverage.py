"""Independent executable reference and adversarial report audit (Phase 5.2.3)."""

from __future__ import annotations

import json
import os
import sys
from itertools import permutations, product
from pathlib import Path
from typing import Any

import pytest
from hypothesis import Phase, event, given, seed, settings
from hypothesis import strategies as st

from mcpbudget import _markdown, _transparency, suite
from mcpbudget.assertions import (
    AssertionSpec,
    compose_assertions,
    evaluate_assertions,
    evaluate_cross_page,
)
from mcpbudget.models import InspectionError
from tests.semantic_reference_523 import (
    VALUE_DOMAIN,
    Row,
    Rule,
    encoded,
    external_id,
    find_position_witness,
    observed_changes,
    permitted,
    satisfies,
    swapped,
)
from tests.unit.test_phase5_verification_transparency import _make_baseline, _trial

PROFILE = settings(
    max_examples=2000 if os.getenv("MCPBUDGET_EXTENDED") == "1" else 160,
    deadline=None,
    database=None,
    phases=(Phase.generate, Phase.shrink),
    print_blob=True,
)


def plan_for(
    rule: Rule,
    size: int,
    *,
    role: suite.CheckRole = "primary",
    count: int = 1,
    pages: list[dict[str, Any]] | None = None,
) -> suite.WorkloadExecutionPlan:
    primary = rule if role == "primary" else {"unique_ids": False, "expected_count": size}
    sc: dict[str, Any] = {
        "name": "fixture",
        "tool": "list_items",
        "sizes": [max(1, size)],
        "size_arg": "limit",
        "extract": {"adapter": "structured_json", "path": ["private_path_marker"]},
        "assert": primary,
    }
    if pages is not None:
        sc["pages"] = pages
    if role == "secondary":
        sc["checks"] = [
            dict(
                name="primary",
                extract={"adapter": "structured_json", "path": ["private_aux_marker"]},
                **{"assert": rule},
            )
        ]
    cfg = suite.WorkloadSuiteConfig.model_validate(
        dict(
            version=1,
            server_id="fixture-523",
            synthetic=True,
            server={
                "transport": "stdio",
                "command": "never-started",
                "args": ["private_command_marker"],
            },
            workload={
                "fixture_id": "finite-523",
                "allowed_tools": ["list_items"],
                "repetitions": count,
                "warmup_runs": 0,
            },
            scenarios=[sc],
        )
    )
    return suite._compile_workload(cfg, None, "f" * 64)


def _engine(rows: list[Row], rule: Rule) -> tuple[bool, list[str], int]:
    spec = compose_assertions(AssertionSpec.model_validate(rule), None, len(rows))
    result = evaluate_assertions(rows, spec)
    cross = evaluate_cross_page([rows], spec)
    return result.correct and not cross, [*result.errors, *cross], result.valid_record_count


def inspect(
    rule: Rule,
    rows: list[Row],
    *,
    role: suite.CheckRole = "primary",
    others: list[list[Row]] | None = None,
    extraction_error: bool = False,
) -> tuple[_transparency.ProjectionView, str, str]:
    plan = plan_for(rule, len(rows), role=role, count=len(others or [rows]))

    def row_artifact(batch: list[list[Row]]) -> suite.WorkloadBaseline:
        trials = []
        for records in batch:
            ok, codes, valid = _engine(records, rule)
            assert ok == (not codes)
            if extraction_error and records is batch[-1]:
                codes = ["extract:missing_path", "count"]
                valid = 0
            if role == "secondary":
                trials.append(
                    _trial(
                        returned=len(rows),
                        secondary_counts={"primary": len(records)},
                        secondary_page_counts={"primary": [len(records)]}
                        if "expected_page_counts" in rule
                        else None,
                        errors=[f"check:primary:{code}" for code in codes],
                    )
                )
            else:
                trials.append(
                    _trial(
                        returned=len(records),
                        valid=valid,
                        errors=codes,
                        page_counts=[len(records)] if "expected_page_counts" in rule else None,
                    )
                )
        return _make_baseline(plan, trials_by_size={max(1, len(rows)): trials})

    before = row_artifact([rows] * (len(others) if others else 1))
    after = row_artifact(others or [rows])
    cmp = suite.compare_workloads(before, after, plan=plan, enforce_budgets=True)
    view = _transparency.build_check_explanation(plan, before, after, cmp)
    projection = view.scenarios[0].sizes[0].projections[int(role == "secondary")]
    explanation = _transparency.render_explanation(view)
    markdown = _markdown.render(view)
    if projection.scope_note:
        assert (
            projection.scope_note in explanation
            and projection.scope_note in markdown.partition("<details>")[0]
        )
    assert "private_path_marker" not in explanation and "private_aux_marker" not in explanation
    return projection, explanation, markdown


def report_kind(projection: _transparency.ProjectionView) -> str:
    note = projection.scope_note or ""
    if "record order verified" in note:
        return "full"
    if "expected ID sequence verified" in note:
        return "id_sequence"
    if "constrained record positions verified" in note:
        return "partial"
    return "none"


def save_evidence(record: dict[str, Any]) -> None:
    path = os.getenv("MCPBUDGET_523_EVIDENCE")
    if path:
        with Path(path).open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, sort_keys=True, ensure_ascii=True) + "\n")


def audit(
    rule: Rule, rows: list[Row], *, role: suite.CheckRole = "primary", origin: str = "finite"
) -> str:
    assert satisfies(rows, rule), (rows, rule)
    assert _engine(rows, rule)[0]
    accepted = set(permitted(rows, rule))
    all_orders = list(permutations(range(len(rows))))
    changed_allowed: list[tuple[int, ...]] = []
    changed_rejected: list[tuple[int, ...]] = []
    observations = []
    for indices in all_orders:
        moved = [rows[i] for i in indices]
        engine_ok, errors, _ = _engine(moved, rule)
        assert engine_ok == (indices in accepted), (rule, rows, indices, errors)
        changes = observed_changes(rows, rule, indices)
        observations.append(
            {"permutation": indices, "accepted": engine_ok, "changes": changes, "codes": errors}
        )
        if changes["content"]:
            (changed_allowed if engine_ok else changed_rejected).append(indices)
    projection, text, markdown = inspect(rule, rows, role=role)
    kind = report_kind(projection)
    actual_order_state = next(p.state for p in projection.properties if p.name == "record_order")
    assert (actual_order_state == "verified") == (kind != "none"), (rule, projection.scope_note)
    witness = None
    if kind == "full":
        assert not changed_allowed, ("false full-order claim", rule, rows, changed_allowed)
        assert changed_rejected, ("vacuous full-order claim", rule, rows)
    elif kind == "id_sequence":
        ids = [external_id(r.get(rule.get("id_field", "id"))) for r in rows]
        assert None not in ids and 1 < len(set(ids)) < len(rows)
        assert not any(observed_changes(rows, rule, p)["id_sequence"] for p in accepted)
    elif kind == "partial":
        witness = find_position_witness(rows, rule)
        assert witness is not None, (
            "position claim without finite distinguishing witness",
            rule,
            rows,
            projection.scope_note,
        )
        catalog, i, j = witness
        assert _engine(catalog, rule)[0] and not _engine(swapped(catalog, i, j), rule)[0]
    if changed_rejected and rule.get("ordered", True):
        assert kind != "none", ("omitted positive ordering control", rule, rows, changed_rejected)
    if (
        kind == "none"
        and rule.get("ordered", True)
        and (rule.get("exact_records") is not None or rule.get("expected_ids") is not None)
    ):
        possible = find_position_witness(rows, rule)
        assert possible is None, ("omitted nonvacuous order control", rule, rows, possible)
    note = projection.scope_note or ""
    if rule.get("exact_records_mode", "listed_fields") == "listed_fields" and (
        rule.get("expected_values") or any(rule.get("exact_records", []))
    ):
        # Adding a new unused field to a listed row does not change semantics.
        novel = "unconstrained_new"
        mutated = [{**rows[0], novel: {"z": False}}, *rows[1:]]
        assert satisfies(mutated, rule) and _engine(mutated, rule)[0]
        assert "other fields unchecked" in note or "extra fields allowed" in note
    if origin.startswith("hypothesis-valid"):
        event(f"order={kind}")
        event(f"accepted_permutations={len(accepted)}")
        event(f"observable_permutation_passes={bool(changed_allowed)}")
    save_evidence(
        {
            "origin": origin,
            "role": role,
            "rule": rule,
            "synthetic_catalog": rows,
            "permutations": observations,
            "order_kind": kind,
            "order_state": actual_order_state,
            "position_witness": witness,
            "scope": projection.scope_note,
            "properties": {
                p.name: {"state": p.state, "detail": p.detail} for p in projection.properties
            },
            "visible_cost_note": next(
                line.strip() for line in text.splitlines() if "Cost note: " in line
            ),
            "markdown_prefix_verified": bool(
                projection.scope_note
                and projection.scope_note in markdown.partition("<details>")[0]
            ),
            "false_claims": 0,
            "missed_positive_controls": 0,
        }
    )
    return kind


def _catalog(ids: list[Any]) -> list[Row]:
    return [{"code": v, "a": i, "b": 2, "status": "ok"} for i, v in enumerate(ids)]


@pytest.mark.parametrize(
    "name,rule,rows,expected",
    [
        (
            "cx01",
            {"expected_values": {"code": "A"}, "exact_records": [{"code": "A"}, {}]},
            _catalog(["A", "A"]),
            "none",
        ),
        (
            "cx01-status",
            {"expected_values": {"status": "ok"}, "exact_records": [{"status": "ok"}, {}]},
            _catalog(["A", "B"]),
            "none",
        ),
        (
            "cx02a",
            {"expected_ids": ["A", "A"], "exact_records": [{"code": "A"}, {}]},
            _catalog(["A", "A"]),
            "none",
        ),
        (
            "cx02b",
            {"expected_ids": ["A", "A", "A"], "exact_records": [{"a": 0}, {}, {}]},
            _catalog(["A", "A", "A"]),
            "partial",
        ),
        (
            "cx03",
            {"exact_records": [{"code": "A", "a": 0}, {"code": "A"}, {"code": "A"}]},
            _catalog(["A", "A", "A"]),
            "partial",
        ),
        (
            "cx04",
            {"exact_records": [{"code": "A"}, {"code": "B"}], "expected_values": {"status": "ok"}},
            _catalog(["A", "B"]),
            "full",
        ),
        ("aba", {"expected_ids": ["A", "B", "A"]}, _catalog(["A", "B", "A"]), "id_sequence"),
        (
            "aba-exact",
            {"exact_records": [{"code": "A"}, {"code": "B"}, {"code": "A"}]},
            _catalog(["A", "B", "A"]),
            "id_sequence",
        ),
        (
            "aba-payload-splits",
            {"expected_ids": ["A", "B", "A"], "exact_records": [{"a": 0}, {}, {"a": 2}]},
            _catalog(["A", "B", "A"]),
            "full",
        ),
        ("same-id", {"expected_ids": ["A", "A", "A"]}, _catalog(["A", "A", "A"]), "none"),
        ("different-id", {"expected_ids": ["A", "B", "C"]}, _catalog(["A", "B", "C"]), "full"),
        (
            "overlap-observed",
            {"exact_records": [{"a": 1}, {"b": 2}]},
            [{"code": "A", "a": 1, "b": 2}, {"code": "B", "a": 1, "b": 2}],
            "partial",
        ),
        (
            "overlap-one-arrangement",
            {"exact_records": [{"a": 1}, {"b": 2}]},
            [{"code": "A", "a": 1, "b": 0}, {"code": "B", "a": 0, "b": 2}],
            "partial",
        ),
        (
            "typed-alias",
            {"expected_ids": ["1", "1"], "exact_records": [{"code": 1}, {"code": "1"}]},
            _catalog([1, "1"]),
            "full",
        ),
        (
            "typed-partial-alias",
            {"expected_ids": ["1", "1"], "exact_records": [{"code": 1}, {}]},
            _catalog([1, "1"]),
            "partial",
        ),
        (
            "noncanonical-01",
            {"expected_ids": ["01", "01"], "exact_records": [{"code": "01"}, {}]},
            _catalog(["01", "01"]),
            "none",
        ),
        (
            "noncanonical-minus-zero",
            {"expected_ids": ["-0", "-0"], "exact_records": [{"code": "-0"}, {}]},
            _catalog(["-0", "-0"]),
            "none",
        ),
        (
            "total-uniform",
            {"expected_total_ids": ["A", "A"], "exact_records": [{"code": "A"}, {}]},
            _catalog(["A", "A"]),
            "none",
        ),
        ("total-only", {"expected_total_ids": ["A", "B"]}, _catalog(["A", "B"]), "none"),
        (
            "unordered",
            {
                "ordered": False,
                "expected_ids": ["B", "A"],
                "exact_records": [{"code": "B"}, {"code": "A"}],
            },
            _catalog(["A", "B"]),
            "none",
        ),
        (
            "full-duplicates",
            {"exact_records_mode": "full", "exact_records": [{"a": 1}, {"a": 1}, {"a": True}]},
            [{"a": 1}, {"a": 1}, {"a": True}],
            "full",
        ),
        (
            "same-full",
            {"exact_records_mode": "full", "exact_records": [{"a": 1}, {"a": 1}]},
            [{"a": 1}, {"a": 1}],
            "none",
        ),
        (
            "full-missing-null",
            {"exact_records_mode": "full", "exact_records": [{}, {"a": None}]},
            [{}, {"a": None}],
            "full",
        ),
        (
            "signed-zero",
            {"exact_records": [{"a": 0.0}, {"a": -0.0}]},
            [{"a": 0.0}, {"a": -0.0}],
            "full",
        ),
        (
            "value-bool-int",
            {"exact_records": [{"a": 1}, {"a": True}]},
            [{"a": 1}, {"a": True}],
            "full",
        ),
        (
            "invalid-id-typed",
            {"exact_records": [{"code": True}, {"code": 1.0}]},
            [{"code": True}, {"code": 1.0}],
            "full",
        ),
        (
            "heterogeneous-pairwise",
            {"exact_records": [{"a": 0, "b": 0}, {"a": 1, "c": 0}, {"b": 1, "c": 1}]},
            [{"a": 0, "b": 0}, {"a": 1, "c": 0}, {"b": 1, "c": 1}],
            "full",
        ),
    ],
)
def test_minimal_witnesses(name: str, rule: Rule, rows: list[Row], expected: str) -> None:
    base = {"id_field": "code", "unique_ids": False, "expected_count": len(rows), **rule}
    for role in ("primary", "secondary"):
        assert audit(base, rows, role=role, origin=name) == expected


def test_finite_catalog_matrix() -> None:
    # A finite, independently enumerated domain: two template-mask choices,
    # constant-rule mask and optional IDs; four catalogs with repeats/types.
    catalogs: list[list[Any]] = [["A", "A"], ["A", "B"], [1, "1"], ["01", "01"]]
    for ci, a0, a1, global_a, explicit in product(
        range(len(catalogs)),
        range(4),
        range(4),
        (False, True),
        (False, True),
    ):
        rows = _catalog(catalogs[ci])
        rows[1]["b"] = rows[0]["b"]
        keys = ("code", "b")
        templates = [
            {key: row[key] for i, key in enumerate(keys) if mask & (1 << i)}
            for row, mask in zip(rows, (a0, a1), strict=True)
        ]
        rule: Rule = dict(
            id_field="code",
            unique_ids=False,
            expected_count=2,
            exact_records=templates,
            expected_values={"b": 2} if global_a else {},
        )
        if explicit:
            rule["expected_ids"] = [external_id(row["code"]) for row in rows]
        audit(rule, rows, origin="finite-masks")


@st.composite
def successful_contract(draw: st.DrawFn) -> tuple[Rule, list[Row], bool]:
    n = draw(st.integers(2, 4))
    key = draw(st.sampled_from(["code", "id", "sku"]))
    # Include missing keys, nested types, repeated equal/unequal payloads/IDs.
    values = st.sampled_from(VALUE_DOMAIN)
    row_strategy = st.fixed_dictionaries({}, optional={key: values, "a": values, "b": values})
    rows = draw(st.lists(row_strategy, min_size=n, max_size=n))
    norm = [external_id(row.get(key)) for row in rows]
    valid_ids = None not in norm
    unique_possible = valid_ids and len(set(norm)) == n
    ordered = draw(st.booleans())
    rule: Rule = {
        "id_field": key,
        "ordered": ordered,
        "expected_count": n,
        "unique_ids": draw(st.booleans()) if unique_possible else False,
    }
    if unique_possible and draw(st.booleans()):
        rule["cross_page_unique"] = True
    if valid_ids and draw(st.booleans()):
        rule["expected_ids"] = norm if ordered else list(reversed(norm))
    if valid_ids and draw(st.booleans()):
        rule["expected_total_ids"] = list(reversed(norm))
    common = set.intersection(*(set(row) for row in rows))
    equal = sorted(k for k in common if all(encoded(row[k]) == encoded(rows[0][k]) for row in rows))
    if draw(st.booleans()):
        rule["expected_values"] = {k: rows[0][k] for k in equal if draw(st.booleans())}
    if draw(st.booleans()):
        rule["required_fields"] = [
            k for k in sorted(common) if all(r[k] is not None for r in rows) and draw(st.booleans())
        ]
    if draw(st.booleans()) and (ordered or unique_possible):
        full = draw(st.booleans())
        rule["exact_records_mode"] = "full" if full else "listed_fields"
        templates = [
            dict(row)
            if full
            else {
                k: v
                for k, v in sorted(row.items())
                if (not ordered and k == key) or draw(st.booleans())
            }
            for row in rows
        ]
        rule["exact_records"] = templates if ordered else list(reversed(templates))
    if draw(st.booleans()):
        rule["expected_page_counts"] = [n]
    return rule, rows, draw(st.booleans())


@seed(52301)
@PROFILE
@given(successful_contract())
def test_generated_composition(example: tuple[Rule, list[Row], bool]) -> None:
    rule, rows, secondary = example
    audit(rule, rows, role="secondary" if secondary else "primary", origin="hypothesis-valid")


@seed(52302)
@settings(
    max_examples=300 if os.getenv("MCPBUDGET_EXTENDED") == "1" else 50,
    deadline=None,
    database=None,
    phases=(Phase.generate, Phase.shrink),
    print_blob=True,
)
@given(successful_contract())
def test_generated_invalid_contract(example: tuple[Rule, list[Row], bool]) -> None:
    rule, rows, secondary = example
    # Contradict expected_count and sequence cardinality: no possible catalog.
    broken = {**rule, "expected_ids": ["A"] * (len(rows) + 1)}
    assert not any(
        satisfies([rows[i] for i in order], broken) for order in permutations(range(len(rows)))
    )
    with pytest.raises(InspectionError):
        plan_for(broken, len(rows), role="secondary" if secondary else "primary")
    event("contradictory contract rejected before observations")
    save_evidence(
        {
            "origin": "hypothesis-invalid",
            "rule": broken,
            "plan": "rejected",
            "engine_verified": False,
        }
    )


def test_alias_boundaries_and_privacy() -> None:
    digits = sys.get_int_max_str_digits()
    if digits:
        huge = "1" * (digits + 1)
        rule = {
            "id_field": "code",
            "unique_ids": False,
            "expected_count": 2,
            "expected_ids": [huge, huge],
            "exact_records": [{"code": huge}, {}],
        }
        p, _, _ = inspect(rule, _catalog([huge, huge]))
        assert report_kind(p) == "none"  # no unbounded int conversion and no false alias
    private = "PRIVATE_FIELD_NAME_CANARY"
    rule = {
        "id_field": private,
        "unique_ids": True,
        "required_fields": [private],
        "expected_ids": ["PRIVATE_ID_ONE", "PRIVATE_ID_TWO"],
    }
    p, explain, markdown = inspect(rule, [{private: "PRIVATE_ID_ONE"}, {private: "PRIVATE_ID_TWO"}])
    assert report_kind(p) == "full"
    for marker in (private, "PRIVATE_ID_ONE", "PRIVATE_ID_TWO", "private_command_marker"):
        assert marker not in explain and marker not in markdown


def test_known_failure_cannot_certify_multi_trial_order() -> None:
    rule = {
        "id_field": "code",
        "unique_ids": False,
        "expected_ids": ["A", "B"],
        "expected_values": {"status": "ok"},
    }
    rows = _catalog(["A", "B"])
    bad = [dict(rows[0], status="wrong"), rows[1]]
    assert not _engine(bad, rule)[0]
    for role in ("primary", "secondary"):
        p, _, md = inspect(rule, rows, role=role, others=[rows, bad])
        assert p.overall_state == "failed"
        assert (
            next(x.state for x in p.properties if x.name == "record_order")
            == "insufficient_evidence"
        )
        assert "record order verified" not in md and "expected_ids" in md


@st.composite
def anchored_contract(draw: st.DrawFn) -> tuple[Rule, list[Row], bool]:
    n = draw(st.integers(2, 4))
    ids = draw(
        st.lists(
            st.sampled_from(["A", "B", "C", "D", 1, "1", "01", "-0", 0, "0"]),
            min_size=n,
            max_size=n,
        )
    )
    rows = [dict(code=ident, a=draw(st.sampled_from(VALUE_DOMAIN)), status="ok") for ident in ids]
    for i, row in enumerate(rows):
        if draw(st.booleans()):
            row["b"] = draw(st.sampled_from(VALUE_DOMAIN))
        if draw(st.booleans()):
            row["aux"] = i
    normalized = [external_id(row["code"]) for row in rows]
    rule: Rule = dict(id_field="code", ordered=True, unique_ids=False, expected_count=n)
    if draw(st.booleans()):
        rule["expected_ids"] = normalized
    if draw(st.booleans()):
        rule["expected_total_ids"] = list(reversed(normalized))
    if len(set(normalized)) == n and draw(st.booleans()):
        rule["unique_ids"] = True
    constants = {"status": "ok"} if draw(st.booleans()) else {}
    if all(encoded(row["code"]) == encoded(rows[0]["code"]) for row in rows) and draw(
        st.booleans()
    ):
        constants["code"] = rows[0]["code"]
    rule["expected_values"] = constants
    full = draw(st.booleans())
    rule["exact_records_mode"] = "full" if full else "listed_fields"
    rule["exact_records"] = [
        dict(row) if full else {k: v for k, v in sorted(row.items()) if draw(st.booleans())}
        for row in rows
    ]
    return rule, rows, draw(st.booleans())


@seed(52303)
@PROFILE
@given(anchored_contract())
def test_generated_anchored_composition(example: tuple[Rule, list[Row], bool]) -> None:
    rule, rows, secondary = example
    audit(
        rule, rows, role="secondary" if secondary else "primary", origin="hypothesis-valid-anchored"
    )


def test_semantic_equivalence_and_conflict() -> None:
    rows = _catalog(["A", "A"])
    common = dict(id_field="code", unique_ids=False, expected_count=2, expected_ids=["A", "A"])
    rules = [
        {**common, "exact_records": [{"status": "ok"}, {}], "expected_values": {"status": "ok"}},
        {**common, "exact_records": [{}, {}], "expected_values": {"status": "ok"}},
        {**common, "exact_records": [{"status": "ok"}, {"status": "ok"}]},
    ]
    for rule in rules:
        assert audit(rule, rows, origin="equivalent-global-position") == "none"
    manifest_rule = compose_assertions(
        AssertionSpec.model_validate({**common, "exact_records": [{"code": "A"}, {}]}),
        {"expected_ids": ["A", "A"]},
        2,
    )
    assert manifest_rule.expected_ids == ["A", "A"]
    assert (
        audit(manifest_rule.model_dump(exclude_none=True), rows, origin="identical-manifest-inline")
        == "none"
    )
    with pytest.raises(InspectionError):
        compose_assertions(AssertionSpec.model_validate(common), {"expected_ids": ["A", "B"]}, 2)
    with pytest.raises(InspectionError):
        plan_for(
            {
                **common,
                "expected_values": {"status": "ok"},
                "exact_records": [{"status": False}, {}],
            },
            2,
        )
    with pytest.raises(InspectionError):
        plan_for(
            {
                **common,
                "expected_values": {"status": "ok"},
                "exact_records_mode": "full",
                "exact_records": [{"code": "A"}, {"code": "A"}],
            },
            2,
        )
