from typing import Any

import pytest
from mcp.types import CallToolResult, TextContent

from mcpbudget import assertions as a
from mcpbudget import suite as s
from mcpbudget.models import InspectionError


@pytest.mark.parametrize(
    ("mode", "lines"),
    [
        ("strip", ["a", "a", "", "", "é", "e\u0301"]),
        ("preserve", ["a", "a ", "  ", "", "é", "e\u0301"]),
    ],
)
def test_text_lines_explicit_whitespace_and_unicode(mode: Any, lines: list[str]) -> None:
    body = CallToolResult(content=[TextContent(type="text", text="a\na \n  \n\né\ne\u0301")])
    records, errors = a.extract_records(
        body, a.ExtractConfig(adapter="text_lines", line_whitespace=mode, ignore_blank=False)
    )
    assert not errors
    assert [row["line"] for row in records] == lines


def test_preserve_mode_respects_leading_whitespace_and_literal_prefix() -> None:
    body = CallToolResult(content=[TextContent(type="text", text="  TAG: a \nTAG:  b ")])
    records, errors = a.extract_records(
        body,
        a.ExtractConfig(
            adapter="text_lines",
            prefix_tags={"TAG:": "entry"},
            line_whitespace="preserve",
        ),
    )
    assert errors == ["extract:unmatched_line"]
    assert records == [{"type": "entry", "name": "  b ", "id": "  b "}]


@pytest.mark.parametrize("ordered", [True, False])
def test_full_matches_closed_outer_and_recursive_json_fields(ordered: bool) -> None:
    record = {"id": "a", "detail": {"valid": True}}
    spec = a.AssertionSpec(exact_records=[record], ordered=ordered)
    closed = spec.model_copy(update={"exact_records_mode": "full"})
    assert a.evaluate_assertions([record], spec).correct
    assert a.evaluate_assertions([record], closed).correct
    extra = {**record, "extra": 1}
    assert a.evaluate_assertions([extra], spec).correct
    assert a.evaluate_assertions([extra], closed).errors == ["exact_records"]
    wrong_values: list[dict[str, Any]] = [
        {"id": "a", "detail": {"valid": True, "extra": "nested"}},
        {"id": "a", "detail": {"valid": 1}},
        {"id": "a"},
    ]
    for wrong in wrong_values:
        assert not a.evaluate_assertions([wrong], spec).correct
        assert not a.evaluate_assertions([wrong], closed).correct


def test_closed_record_contract_conflicts_preflight() -> None:
    closed = a.AssertionSpec(
        expected_count=1, exact_records_mode="full", exact_records=[{"id": "a"}]
    )
    with pytest.raises(InspectionError, match="Contradictory"):
        a.compose_assertions(closed.model_copy(update={"required_fields": ["missing"]}), None, 1)
    open_extra = a.AssertionSpec(expected_count=1, exact_records=[{"id": "a", "extra": 1}])
    with pytest.raises(InspectionError, match="Conflicting"):
        a.validate_shared_projection([closed, open_extra])


def test_defaults_preserve_fingerprints_and_diagnose_inactive_options() -> None:
    auto = a.ExtractConfig(adapter="text_lines", trailing_size=True)
    explicit = a.ExtractConfig(adapter="text_lines", trailing_size=True, line_whitespace="strip")
    preserve = a.ExtractConfig(adapter="text_lines", trailing_size=True, line_whitespace="preserve")
    assert s._extract_contract(auto) == s._extract_contract(explicit)
    assert s._extract_contract(auto) != s._extract_contract(preserve)
    auto_match = a.AssertionSpec(exact_records=[{"id": "a"}])
    default_match = a.AssertionSpec(exact_records=[{"id": "a"}], exact_records_mode="listed_fields")
    full_match = a.AssertionSpec(exact_records=[{"id": "a"}], exact_records_mode="full")
    assert s._assert_contract(auto_match) == s._assert_contract(default_match)
    assert s._assert_contract(auto_match) != s._assert_contract(full_match)
    assert {issue.code for issue in s._quality_issues("case", 1, "primary", auto, auto_match)} == {
        "assertions.completeness_not_verified",
        "extract.trailing_size_inactive",
        "extract.implicit_whitespace_normalization",
    }
    assert {
        issue.code for issue in s._quality_issues("case", 1, "primary", explicit, auto_match)
    } == {
        "assertions.completeness_not_verified",
        "extract.trailing_size_inactive",
    }
