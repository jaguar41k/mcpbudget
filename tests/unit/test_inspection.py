import json
from dataclasses import asdict
from typing import Any

import pytest
import tiktoken

from mcpbudget.config import TokenizerConfig
from mcpbudget.inspection import canonical_json, measure
from mcpbudget.models import Catalog, InspectionError, Report, unwrap_exception
from mcpbudget.tokenizers import Tiktoken


class Characters:
    """A transparent counter to make serialization boundaries observable."""

    name = "characters"
    encoding = "unicode"

    def count(self, text: str) -> int:
        return len(text)


def report_for(*tools: dict[str, Any]) -> Report:
    return measure(Catalog("test", list(tools)), Characters(), server_id="test", transport="stdio")


def test_catalog_is_canonical_and_fields_are_independent() -> None:
    first = {"name": "a", "inputSchema": {"type": "object"}, "description": "café"}
    second = {"name": "b", "inputSchema": {}, "outputSchema": {}, "_meta": {"private": 3}}
    expected = (
        '[{"description":"café","inputSchema":{"type":"object"},"name":"a"},'
        '{"_meta":{"private":3},"inputSchema":{},"name":"b","outputSchema":{}}]'
    )
    report = report_for(second, first)
    assert report == report_for(dict(reversed(first.items())), second)
    assert report.total_schema_tokens == len(expected)
    assert report.total_schema_bytes == len(expected.encode("utf-8"))
    a, b = report.tools
    assert a.name_tokens == 1
    assert a.description_tokens == 4
    assert a.input_schema_tokens == len('{"type":"object"}')
    assert a.output_schema_tokens == b.description_tokens == 0
    assert b.output_schema_tokens == 2
    assert a.tokens + b.tokens + 3 == report.total_schema_tokens
    assert "private" not in json.dumps(asdict(report))
    assert "café" not in json.dumps(asdict(report), ensure_ascii=False)


def test_sort_objects_recursively_but_keep_inner_array_order() -> None:
    assert canonical_json({"x": [{"b": 1, "a": 3}, 2, 1]}) == '{"x":[{"a":3,"b":1},2,1]}'


def test_empty_catalog_measures_brackets() -> None:
    report = report_for()
    assert report.tool_count == 0
    assert report.total_schema_bytes == report.total_schema_tokens == 2


@pytest.mark.parametrize("name", ["\x1b[31m", "\u202ewrong", "multi\nline", "", "x" * 257])
def test_unprintable_or_long_identifiers_are_never_rendered(name: str) -> None:
    with pytest.raises(InspectionError) as problem:
        report_for({"name": name, "inputSchema": {}})
    assert problem.value.code == "measurement"


def test_rejects_non_json_numbers() -> None:
    with pytest.raises(InspectionError):
        report_for({"name": "bad", "inputSchema": {"default": float("inf")}})


def test_rejects_oversized_catalog_before_tokenizing() -> None:
    with pytest.raises(InspectionError, match="4 MiB"):
        report_for({"name": "huge", "description": "é" * (2**21), "inputSchema": {}})


@pytest.mark.parametrize(
    ("model", "encoding"), [("gpt-4o", "o200k_base"), ("gpt-4", "cl100k_base")]
)
def test_model_resolution_and_ordinary_tokens(model: str, encoding: str) -> None:
    counter = Tiktoken(TokenizerConfig(model=model))
    assert counter.encoding == encoding
    content = "résumé <|endoftext|> 東京"
    expected = tiktoken.get_encoding(encoding)
    assert counter.count(content) == len(expected.encode(content, disallowed_special=()))
    tool = {"name": "demo", "description": content, "inputSchema": {"type": "object"}}
    report = measure(Catalog("test", [tool]), counter, server_id="test", transport="stdio")
    assert report.total_schema_tokens == len(expected.encode_ordinary(canonical_json([tool])))


@pytest.mark.parametrize("model", ["not-a-model", "text-davinci-003"])
def test_no_silent_fallback_for_unknown_or_unsupported_models(model: str) -> None:
    with pytest.raises(InspectionError) as problem:
        Tiktoken(TokenizerConfig(model=model))
    assert problem.value.code == "config"


def test_tokenizer_load_error_is_sanitized(monkeypatch: pytest.MonkeyPatch) -> None:
    def unavailable(_: str) -> None:
        raise OSError("private cache path")

    monkeypatch.setattr(tiktoken, "get_encoding", unavailable)
    with pytest.raises(InspectionError) as problem:
        Tiktoken(TokenizerConfig())
    assert problem.value.code == "tokenizer"
    assert "private" not in str(problem.value)


def test_measure_rejects_duplicate_tool_names() -> None:
    with pytest.raises(InspectionError) as problem:
        report_for(
            {"name": "dup", "inputSchema": {"type": "object"}},
            {"name": "dup", "inputSchema": {"type": "object", "properties": {}}},
        )
    assert problem.value.code == "duplicate_tool"


def test_unwrap_exception_handles_multi_exception_groups() -> None:
    specific = InspectionError("page_limit", "exceeded")
    nested = ExceptionGroup(
        "outer",
        [RuntimeError("noise"), ExceptionGroup("inner", [TimeoutError(), specific])],
    )
    assert unwrap_exception(nested) is specific
    timeout = TimeoutError("timed out")
    assert unwrap_exception(ExceptionGroup("outer", [RuntimeError("noise"), timeout])) is timeout
    plain = RuntimeError("plain")
    assert unwrap_exception(ExceptionGroup("outer", [plain, ValueError("other")])) is plain
