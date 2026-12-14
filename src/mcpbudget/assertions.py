"""Declarative response extractors and correctness assertions.

No executable expressions, Python evaluation, or arbitrary user regexes.
Correctness is defined exclusively by the configured adapter and assertion rules.
"""

import json
import re
from collections import Counter
from dataclasses import dataclass
from typing import Any, Literal

from mcp.types import CallToolResult
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .models import InspectionError

Scalar = str | int | float | bool | None

_TRAILING_SIZE_RE = re.compile(r"\s{2,}([0-9]+(?:\.[0-9]+)?\s*(?:B|KB|MB|GB|TB))$")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class ExtractConfig(_Strict):
    """Explicit adapter defining how records are extracted from an MCP CallToolResult."""

    adapter: Literal["structured_json", "text_json", "text_lines"]
    path: list[str] = Field(default_factory=list)
    flatten_children: str | None = Field(default=None, min_length=1)
    name_field: str = Field(default="name", min_length=1)
    prefix_tags: dict[str, str] = Field(default_factory=dict)
    ignore_prefixes: list[str] = Field(default_factory=list)
    ignore_blank: bool = True
    stop_at_blank: bool = False
    trailing_size: bool = False

    @model_validator(mode="after")
    def validate_adapter_options(self) -> "ExtractConfig":
        if self.adapter == "text_lines":
            if self.path or self.flatten_children is not None:
                raise ValueError("path and flatten_children apply only to JSON adapters")
        else:
            if self.prefix_tags or self.ignore_prefixes or self.stop_at_blank or self.trailing_size:
                raise ValueError("Line-parsing options apply only to text_lines adapter")
        return self


class AssertionSpec(_Strict):
    """Declarative record assertions evaluated without code execution."""

    count_equals_size: bool = False
    expected_count: int | None = Field(default=None, ge=0, le=2**53 - 1)
    id_field: str = Field(default="id", min_length=1)
    unique_ids: bool = True
    ordered: bool = True
    required_fields: list[str] = Field(default_factory=list)
    expected_ids: list[str] | None = None
    expected_values: dict[str, Scalar] | None = None
    exact_records: list[dict[str, Scalar]] | None = None
    manifest_key: str | None = Field(default=None, min_length=1)
    cross_page_unique: bool = False
    expected_total_ids: list[str] | None = None


@dataclass(frozen=True)
class AssertionOutcome:
    returned_record_count: int
    valid_record_count: int
    correct: bool
    errors: list[str]


def _unique_json_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Duplicate JSON key")
    return obj


def _reject_json_constant(token: str) -> Any:
    raise ValueError(f"Unsupported JSON constant: {token}")


def _walk_path(root: Any, path: list[str]) -> tuple[Any, bool]:
    current = root
    for segment in path:
        if not isinstance(current, dict) or segment not in current:
            return None, False
        current = current[segment]
    return current, True


def _flatten_tree(
    nodes: list[Any], children_key: str, name_field: str
) -> tuple[list[dict[str, Any]], bool]:
    """Flatten a nested JSON tree into records with path, parent, and depth fields."""
    flat: list[dict[str, Any]] = []
    stack: list[tuple[Any, str, int]] = [(node, "", 0) for node in reversed(nodes)]
    while stack:
        node, parent, depth = stack.pop()
        if not isinstance(node, dict):
            return [], False
        raw_name = node.get(name_field)
        if not isinstance(raw_name, str) or not raw_name:
            return [], False
        rel_path = f"{parent}/{raw_name}" if parent else raw_name
        record = {key: value for key, value in node.items() if key != children_key}
        record["path"] = rel_path
        record["parent"] = parent
        record["depth"] = depth
        flat.append(record)
        children = node.get(children_key)
        if children is not None:
            if not isinstance(children, list):
                return [], False
            for child in reversed(children):
                stack.append((child, rel_path, depth + 1))
    return flat, True


def _extract_json_records(
    root: Any, config: ExtractConfig, *, missing_error: str
) -> tuple[list[dict[str, Any]], list[str]]:
    target, found = _walk_path(root, config.path)
    if not found:
        return [], [missing_error]
    if not isinstance(target, list):
        return [], ["extract:expected_array"]
    if config.flatten_children is not None:
        flat, ok = _flatten_tree(target, config.flatten_children, config.name_field)
        return (flat, []) if ok else ([], ["extract:invalid_tree"])
    if not all(isinstance(item, dict) for item in target):
        return [], ["extract:expected_object_records"]
    return list(target), []


def _text_blocks(result: CallToolResult) -> list[str]:
    blocks = [item.text for item in result.content if item.type == "text"]
    if not blocks and result.content:
        raise InspectionError(
            "response_format",
            "Tool returned unsupported non-text content blocks for a text adapter.",
        )
    return blocks


def extract_records(
    result: CallToolResult, config: ExtractConfig
) -> tuple[list[dict[str, Any]], list[str]]:
    """Extract normalized records using the explicitly configured response adapter."""
    if config.adapter == "structured_json":
        if result.structured_content is None:
            return [], ["extract:missing_structured_content"]
        return _extract_json_records(
            result.structured_content, config, missing_error="extract:missing_path"
        )

    blocks = _text_blocks(result)
    if not blocks:
        return [], ["extract:missing_text_content"]
    combined = "\n".join(blocks)

    if config.adapter == "text_json":
        try:
            parsed = json.loads(
                combined,
                object_pairs_hook=_unique_json_pairs,
                parse_constant=_reject_json_constant,
            )
        except (ValueError, RecursionError):
            return [], ["extract:invalid_json"]
        return _extract_json_records(parsed, config, missing_error="extract:missing_path")

    # adapter == "text_lines"
    records: list[dict[str, Any]] = []
    errors: list[str] = []
    for raw_line in combined.splitlines():
        line = raw_line.strip()
        if not line:
            if config.stop_at_blank and records:
                break
            if config.ignore_blank:
                continue
        if any(line.startswith(prefix) for prefix in config.ignore_prefixes):
            continue
        if config.prefix_tags:
            matched_tag: str | None = None
            remainder = ""
            for prefix, tag in config.prefix_tags.items():
                if line.startswith(prefix):
                    matched_tag = tag
                    remainder = line[len(prefix) :].strip()
                    break
            if matched_tag is None:
                errors.append("extract:unmatched_line")
                continue
            record: dict[str, Any] = {"type": matched_tag}
            if config.trailing_size:
                match = _TRAILING_SIZE_RE.search(remainder)
                if match is not None and match.start() > 0:
                    record["name"] = remainder[: match.start()].strip()
                    record["size_text"] = match.group(1).strip()
                elif matched_tag == "directory":
                    record["name"] = remainder
                    record["size_text"] = ""
                else:
                    errors.append("extract:missing_size_column")
                    record["name"] = remainder
                    record["size_text"] = ""
            else:
                record["name"] = remainder
            record["id"] = record["name"]
            records.append(record)
        else:
            records.append({"line": line, "id": line})
    return records, sorted(set(errors))


def _record_matches_expected(actual: dict[str, Any], expected: dict[str, Scalar]) -> bool:
    return all(field in actual and actual[field] == value for field, value in expected.items())


def _extract_id(record: dict[str, Any], id_field: str) -> str | None:
    value = record.get(id_field)
    if isinstance(value, str) and value:
        return value
    if isinstance(value, int) and not isinstance(value, bool):
        return str(value)
    return None


def _count_valid_records(
    records: list[dict[str, Any]],
    *,
    id_field: str,
    required_fields: list[str],
    expected_ids: list[str] | None,
    expected_values: dict[str, Scalar] | None,
    exact_by_id: dict[str, dict[str, Scalar]] | None,
) -> int:
    expected_id_set = set(expected_ids) if expected_ids is not None else None
    seen: set[str] = set()
    valid = 0
    for row in records:
        if any(field not in row or row[field] is None for field in required_fields):
            continue
        if expected_values is not None and not _record_matches_expected(row, expected_values):
            continue
        rec_id = _extract_id(row, id_field)
        if rec_id is None or rec_id in seen:
            continue
        if expected_id_set is not None and rec_id not in expected_id_set:
            continue
        if exact_by_id is not None:
            expected_row = exact_by_id.get(rec_id)
            if expected_row is None or not _record_matches_expected(row, expected_row):
                continue
        seen.add(rec_id)
        valid += 1
    return valid


def evaluate_assertions(
    records: list[dict[str, Any]],
    spec: AssertionSpec,
    *,
    size: int | None = None,
    manifest_entry: dict[str, Any] | None = None,
    extract_errors: list[str] | None = None,
) -> AssertionOutcome:
    """Evaluate all configured declarative assertions against extracted records."""
    errors: list[str] = list(extract_errors or [])

    expected_count = spec.expected_count
    if expected_count is None and manifest_entry is not None:
        raw_count = manifest_entry.get("expected_count")
        if isinstance(raw_count, int) and not isinstance(raw_count, bool):
            expected_count = raw_count
    if expected_count is None and spec.count_equals_size and size is not None:
        expected_count = size

    expected_ids = spec.expected_ids
    if expected_ids is None and manifest_entry is not None:
        raw_ids = manifest_entry.get("expected_ids")
        if isinstance(raw_ids, list) and all(isinstance(item, str) for item in raw_ids):
            expected_ids = raw_ids

    exact_records = spec.exact_records
    if exact_records is None and manifest_entry is not None:
        raw_exact = manifest_entry.get("exact_records")
        if isinstance(raw_exact, list) and all(isinstance(item, dict) for item in raw_exact):
            exact_records = raw_exact

    if expected_count is not None and len(records) != expected_count:
        errors.append("count")

    if spec.required_fields and any(
        any(field not in row or row[field] is None for field in spec.required_fields)
        for row in records
    ):
        errors.append("missing_fields")

    ids = [_extract_id(row, spec.id_field) for row in records]
    non_null_ids = [item for item in ids if item is not None]

    if spec.unique_ids and (len(non_null_ids) != len(set(non_null_ids))):
        errors.append("duplicates")

    if expected_ids is not None:
        if any(item is None for item in ids):
            errors.append("ids_or_order" if spec.ordered else "missing_or_extra_ids")
        elif spec.ordered:
            if non_null_ids != expected_ids:
                errors.append("ids_or_order")
        elif Counter(non_null_ids) != Counter(expected_ids):
            errors.append("missing_or_extra_ids")

    if spec.expected_values is not None and any(
        not _record_matches_expected(row, spec.expected_values) for row in records
    ):
        errors.append("expected_values")

    exact_by_id: dict[str, dict[str, Scalar]] | None = None
    if exact_records is not None:
        if spec.ordered:
            if len(records) != len(exact_records) or any(
                not _record_matches_expected(actual, expected)
                for actual, expected in zip(records, exact_records, strict=True)
            ):
                errors.append("exact_records")
        else:
            exact_by_id = {}
            for expected in exact_records:
                rec_id = _extract_id(expected, spec.id_field)
                if rec_id is not None:
                    exact_by_id[rec_id] = expected
            actual_by_id: dict[str, dict[str, Any]] = {}
            duplicate_actual = False
            for row in records:
                rec_id = _extract_id(row, spec.id_field)
                if rec_id is None or rec_id in actual_by_id:
                    duplicate_actual = True
                    continue
                actual_by_id[rec_id] = row
            if (
                duplicate_actual
                or len(actual_by_id) != len(exact_by_id)
                or any(
                    rec_id not in actual_by_id
                    or not _record_matches_expected(actual_by_id[rec_id], expected)
                    for rec_id, expected in exact_by_id.items()
                )
            ):
                errors.append("exact_records")

    deduped_errors = list(dict.fromkeys(errors))
    correct = not deduped_errors
    valid_count = (
        len(records)
        if correct
        else _count_valid_records(
            records,
            id_field=spec.id_field,
            required_fields=spec.required_fields,
            expected_ids=expected_ids,
            expected_values=spec.expected_values,
            exact_by_id=exact_by_id,
        )
    )
    return AssertionOutcome(
        returned_record_count=len(records),
        valid_record_count=valid_count,
        correct=correct,
        errors=deduped_errors,
    )


def evaluate_cross_page(
    page_records: list[list[dict[str, Any]]],
    spec: AssertionSpec,
    *,
    manifest_entry: dict[str, Any] | None = None,
) -> list[str]:
    """Validate cross-page uniqueness and union completeness across paginated calls."""
    errors: list[str] = []
    all_ids: list[str] = []
    missing_id = False
    for page in page_records:
        for row in page:
            rec_id = _extract_id(row, spec.id_field)
            if rec_id is None:
                missing_id = True
            else:
                all_ids.append(rec_id)
    if spec.cross_page_unique and (missing_id or len(all_ids) != len(set(all_ids))):
        errors.append("cross_page_duplicates")

    expected_total = spec.expected_total_ids
    if expected_total is None and manifest_entry is not None:
        raw_total = manifest_entry.get("expected_total_ids")
        if isinstance(raw_total, list) and all(isinstance(item, str) for item in raw_total):
            expected_total = raw_total
    if expected_total is not None:
        if missing_id or Counter(all_ids) != Counter(expected_total):
            errors.append("cross_page_completeness")
    return errors
