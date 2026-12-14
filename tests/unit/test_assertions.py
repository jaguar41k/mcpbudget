"""Unit tests for declarative response extractors and correctness assertions."""

import json

import pytest
from mcp.types import CallToolResult, ImageContent, TextContent
from pydantic import ValidationError

from mcpbudget.assertions import (
    AssertionSpec,
    ExtractConfig,
    evaluate_assertions,
    evaluate_cross_page,
    extract_records,
)
from mcpbudget.models import InspectionError


def _text_result(text: str) -> CallToolResult:
    return CallToolResult(content=[TextContent(type="text", text=text)])


def _structured_result(data: dict[str, object]) -> CallToolResult:
    return CallToolResult(
        content=[TextContent(type="text", text=json.dumps(data))],
        structured_content=data,
    )


def test_structured_json_extract_and_ordered_assertions() -> None:
    result = _structured_result(
        {
            "data": {
                "items": [
                    {"id": "a", "title": "First", "kind": "doc"},
                    {"id": "b", "title": "Second", "kind": "doc"},
                ]
            }
        }
    )
    records, errs = extract_records(
        result, ExtractConfig(adapter="structured_json", path=["data", "items"])
    )
    assert not errs and len(records) == 2
    outcome = evaluate_assertions(
        records,
        AssertionSpec(
            count_equals_size=True,
            id_field="id",
            ordered=True,
            required_fields=["id", "title"],
            expected_ids=["a", "b"],
            expected_values={"kind": "doc"},
            exact_records=[
                {"id": "a", "title": "First"},
                {"id": "b", "title": "Second"},
            ],
        ),
        size=2,
    )
    assert outcome.correct and outcome.valid_record_count == 2 and not outcome.errors


def test_text_json_tree_flattening_and_unordered_exact_records() -> None:
    tree = [
        {
            "name": "dir-01",
            "type": "directory",
            "children": [
                {"name": "child-b.txt", "type": "file"},
                {"name": "child-a.txt", "type": "file"},
            ],
        },
        {"name": "root.txt", "type": "file"},
    ]
    records, errs = extract_records(
        _text_result(json.dumps(tree)),
        ExtractConfig(adapter="text_json", flatten_children="children", name_field="name"),
    )
    assert not errs
    outcome = evaluate_assertions(
        records,
        AssertionSpec(
            expected_count=4,
            id_field="path",
            ordered=False,
            required_fields=["path", "type", "parent", "depth"],
            expected_ids=["root.txt", "dir-01", "dir-01/child-a.txt", "dir-01/child-b.txt"],
            exact_records=[
                {"path": "dir-01", "type": "directory", "parent": "", "depth": 0},
                {"path": "dir-01/child-a.txt", "type": "file", "parent": "dir-01", "depth": 1},
                {"path": "dir-01/child-b.txt", "type": "file", "parent": "dir-01", "depth": 1},
                {"path": "root.txt", "type": "file", "parent": "", "depth": 0},
            ],
        ),
    )
    assert outcome.correct and outcome.valid_record_count == 4


def test_text_lines_prefix_tags_and_trailing_sizes() -> None:
    body = "\n".join(
        [
            "[DIR] sub-01",
            "[FILE] file-001.txt                   1.00 KB",
            "[FILE] file-002.txt                     512 B",
            "",
            "Total: 2 files, 1 directories",
            "Combined size: 1.50 KB",
        ]
    )
    records, errs = extract_records(
        _text_result(body),
        ExtractConfig(
            adapter="text_lines",
            prefix_tags={"[FILE] ": "file", "[DIR] ": "directory"},
            ignore_prefixes=["Total:", "Combined size:"],
            trailing_size=True,
        ),
    )
    assert not errs
    outcome = evaluate_assertions(
        records,
        AssertionSpec(
            expected_count=3,
            id_field="name",
            ordered=False,
            required_fields=["name", "type", "size_text"],
            exact_records=[
                {"name": "sub-01", "type": "directory", "size_text": ""},
                {"name": "file-001.txt", "type": "file", "size_text": "1.00 KB"},
                {"name": "file-002.txt", "type": "file", "size_text": "512 B"},
            ],
        ),
    )
    assert outcome.correct and outcome.valid_record_count == 3


def test_duplicate_and_missing_records_fail_assertions() -> None:
    duplicated = [
        {"id": "doc-001", "title": "A"},
        {"id": "doc-001", "title": "A"},
    ]
    dup_outcome = evaluate_assertions(
        duplicated,
        AssertionSpec(
            count_equals_size=True,
            ordered=False,
            expected_ids=["doc-001", "doc-002"],
        ),
        size=2,
    )
    assert not dup_outcome.correct
    assert "duplicates" in dup_outcome.errors
    assert "missing_or_extra_ids" in dup_outcome.errors
    assert dup_outcome.valid_record_count == 1

    missing_outcome = evaluate_assertions(
        [{"id": "doc-001"}],
        AssertionSpec(
            count_equals_size=True,
            required_fields=["id", "title"],
            expected_ids=["doc-001", "doc-002"],
        ),
        size=2,
    )
    assert not missing_outcome.correct
    assert {"count", "missing_fields", "ids_or_order"} <= set(missing_outcome.errors)


def test_cross_page_uniqueness_and_union_completeness() -> None:
    spec = AssertionSpec(
        id_field="id",
        cross_page_unique=True,
        expected_total_ids=["m-1", "m-2", "m-3", "m-4"],
    )
    good = [[{"id": "m-1"}, {"id": "m-2"}], [{"id": "m-3"}, {"id": "m-4"}]]
    assert evaluate_cross_page(good, spec) == []

    dup_across = [[{"id": "m-1"}, {"id": "m-2"}], [{"id": "m-2"}, {"id": "m-3"}]]
    errs = evaluate_cross_page(dup_across, spec)
    assert "cross_page_duplicates" in errs
    assert "cross_page_completeness" in errs


def test_unsupported_or_mismatched_response_formats_fail_explicitly() -> None:
    image_only = CallToolResult(
        content=[ImageContent(type="image", data="AAAA", mime_type="image/png")]
    )
    with pytest.raises(InspectionError) as err:
        extract_records(image_only, ExtractConfig(adapter="text_lines"))
    assert err.value.code == "response_format"

    _, missing_struct = extract_records(
        _text_result("plain"), ExtractConfig(adapter="structured_json", path=["results"])
    )
    assert missing_struct == ["extract:missing_structured_content"]

    _, bad_json = extract_records(_text_result("{not json"), ExtractConfig(adapter="text_json"))
    assert bad_json == ["extract:invalid_json"]

    _, unmatched_line = extract_records(
        _text_result("[FILE] ok.txt\nUNEXPECTED LINE"),
        ExtractConfig(adapter="text_lines", prefix_tags={"[FILE] ": "file"}),
    )
    assert unmatched_line == ["extract:unmatched_line"]


def test_extract_config_rejects_mismatched_adapter_options() -> None:
    with pytest.raises(ValidationError):
        ExtractConfig(adapter="text_lines", path=["results"])
    with pytest.raises(ValidationError):
        ExtractConfig(adapter="structured_json", prefix_tags={"[FILE] ": "file"})
