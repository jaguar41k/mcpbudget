"""Field evidence in the shared CLI and collapsed Markdown scope (F-01 to F-03)."""

import os
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest
from hypothesis import given, seed, settings
from hypothesis import strategies as st

from tests.unit.test_phase521_scope import _check

KEY = 'id_field="code"\n'
PARTIAL = 'exact_records=[{code="PRIVATE1"},{}]'
PAIR = 'exact_records=[{code="PRIVATE1"},{code="PRIVATE2"}]'
IDS = 'expected_ids=["PRIVATE1","PRIVATE2"]'
NO_PAYLOAD = "non-ID field values were NOT verified"


@pytest.mark.parametrize("secondary", [False, True])
@pytest.mark.parametrize("ids", ["", IDS])
def test_partial_id_template_preserves_warning(tmp_path: Path, secondary: bool, ids: str) -> None:
    scope, _ = _check(tmp_path, KEY + PARTIAL + "\n" + ids, secondary=secondary)
    assert "1/2 exact_records templates" in scope
    assert "populated templates constrain only IDs" in scope
    assert NO_PAYLOAD in scope
    assert ("expected IDs verified" in scope) == bool(ids)
    assert ("record order verified" in scope) == bool(ids)
    assert ("constrained record positions verified" in scope) == (not ids)


@pytest.mark.parametrize("secondary", [False, True])
@pytest.mark.parametrize("second", ['{code="A"}', "{}"])
def test_constant_id_is_not_a_payload_rule(tmp_path: Path, secondary: bool, second: str) -> None:
    rule = KEY + 'unique_ids=false\nexpected_values={code="A"}\n'
    scope, _ = _check(
        tmp_path, rule + 'exact_records=[{code="A"},' + second + "]", secondary=secondary
    )
    assert "constant ID verified" in scope and NO_PAYLOAD in scope
    assert "constant field rule" not in scope and "record order verified" not in scope


@pytest.mark.parametrize("secondary", [False, True])
@pytest.mark.parametrize("ordered", [False, True])
def test_order_from_templates(tmp_path: Path, secondary: bool, ordered: bool) -> None:
    rule = KEY + PAIR + f"\nordered={str(ordered).lower()}"
    scope, _ = _check(tmp_path, rule, secondary=secondary)
    assert ("record order verified" in scope) == ordered
    assert "listed IDs verified" in scope and NO_PAYLOAD in scope


@pytest.mark.parametrize("secondary", [False, True])
def test_constant_does_not_establish_identity(tmp_path: Path, secondary: bool) -> None:
    rule = KEY + 'expected_count=2\nunique_ids=true\nexpected_values={status="ok"}'
    scope, _ = _check(tmp_path, rule, secondary=secondary)
    assert "ID membership NOT checked" in scope and "other fields unchecked" in scope
    assert "constant field rule" in scope and NO_PAYLOAD not in scope


@seed(522)
@settings(max_examples=2000 if os.getenv("MCPBUDGET_EXTENDED") == "1" else 160, deadline=None)
@given(
    secondary=st.booleans(),
    key=st.sampled_from(["id", "code", "sku"]),
    fields=st.lists(st.sets(st.sampled_from(["key", "value", "status"])), min_size=2, max_size=2),
    constants=st.sets(st.sampled_from(["key", "value", "status"])),
    ids=st.booleans(),
    delta=st.sampled_from([-10, 0, 10]),
)
def test_field_composition(
    secondary: bool, key: str, fields: list[set[str]], constants: set[str], ids: bool, delta: int
) -> None:
    """Every generated contract has a witness. Derive the oracle from the chosen fields."""
    same = "key" in constants

    def template(keys: set[str], index: int) -> str:
        values = {
            "key": f'{key}="PRIVATE{1 if same else index}"',
            "value": "value=1",
            "status": 'status="ok"',
        }
        return "{" + ",".join(values[k] for k in sorted(keys)) + "}"

    parts = [
        f'id_field="{key}"',
        "unique_ids=false",
        "ordered=true",
        f"exact_records=[{template(fields[0], 1)},{template(fields[1], 2)}]",
        f"expected_values={template(constants, 1)}",
    ]
    if ids:
        parts.append(IDS.replace("PRIVATE2", "PRIVATE1") if same else IDS)
    with TemporaryDirectory() as td:
        scope, _ = _check(Path(td), "\n".join(parts), secondary=secondary, delta=delta)
    constrained = fields[0] | fields[1] | constants
    identity = ids or "key" in constrained
    payload = bool(constrained - {"key"})
    assert (NO_PAYLOAD in scope) == (identity and not payload)
    assert ("ID membership NOT checked" in scope) == (not identity)
    assert ("constant field rule" in scope) == bool(constants - {"key"})
    if fields[0] and fields[1] and "key" in fields[0] and "key" in fields[1] and not same:
        assert "record order verified" in scope
