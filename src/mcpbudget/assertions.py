"""Declarative response extractors and correctness assertions.

No executable expressions, Python evaluation, or arbitrary user regexes.
Correctness is defined exclusively by the configured adapter and assertion rules.

Numeric and identifier policy:
- Field value equality is strictly recursive and type-aware: ``bool``, ``int``,
  ``float``, ``str``, ``None``, ``list``, and ``dict`` are distinct JSON types.
  In particular, ``True != 1``, ``False != 0``, and ``1 != 1.0``.
- Finite floats compare by exact IEEE-754 value with signed zero distinguished
  (``-0.0 != 0.0``); ``NaN`` and infinities are rejected.
- Record identifiers extracted via ``id_field`` accept non-empty strings (compared
  by exact Unicode code points with no implicit NFC/NFD normalization or trimming)
  and exact integers (excluding ``bool`` and ``float``), which canonicalize to
  base-10 strings for ID matching and uniqueness checks (so ``1`` and ``"1"``
  normalize to ``"1"`` and collide under ``unique_ids = true``). Field value
  comparisons inside ``exact_records`` and ``expected_values`` remain strictly
  type-aware without integer-to-string coercion.
"""

from __future__ import annotations

import json
import math
import re
from collections import Counter
from dataclasses import dataclass
from typing import Annotated, Any, Literal, Self

from mcp.types import CallToolResult
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, ValidationError, model_validator

from .config import Count
from .models import InspectionError

Scalar = str | int | float | bool | None
MAX_JSON_VALUE_DEPTH = 64


def _ensure_json_value(value: Any) -> Any:
    _validate_json_value(value)
    return value


JsonValue = Annotated[Any, AfterValidator(_ensure_json_value)]

_TRAILING_SIZE_RE = re.compile(r"\s{2,}([0-9]+(?:\.[0-9]+)?\s*(?:B|KB|MB|GB|TB))$")


def _non_empty_id(value: str) -> str:
    if not value:
        raise ValueError("Identifier must be a non-empty string")
    return value


NonEmptyId = Annotated[str, AfterValidator(_non_empty_id)]
PageCounts = Annotated[list[Count], Field(min_length=1, max_length=50)]


def _validate_json_value(value: Any, *, max_depth: int = MAX_JSON_VALUE_DEPTH) -> None:
    """Iteratively validate that a value is strict finite JSON within max_depth."""
    stack: list[tuple[Any, int]] = [(value, 0)]
    while stack:
        current, depth = stack.pop()
        if depth > max_depth:
            raise ValueError("Expected value nesting exceeds maximum depth")
        if isinstance(current, str):
            current.encode("utf-8")
            continue
        if current is None or isinstance(current, (bool, int)):
            continue
        if isinstance(current, float):
            if not math.isfinite(current):
                raise ValueError("Expected numeric values must be finite")
            continue
        if isinstance(current, list):
            for item in current:
                stack.append((item, depth + 1))
            continue
        if isinstance(current, dict):
            for key, item in current.items():
                if not isinstance(key, str):
                    raise ValueError("Expected JSON object keys must be strings")
                key.encode("utf-8")
                stack.append((item, depth + 1))
            continue
        raise ValueError("Unsupported non-JSON value type")


def _values_equal(actual: Any, expected: Any) -> bool:
    """Explicit recursive, type-aware JSON value comparison.

    Never equates bool with int (True != 1) or int with float (1 != 1.0).
    """
    stack: list[tuple[Any, Any]] = [(actual, expected)]
    while stack:
        left, right = stack.pop()
        if type(left) is not type(right):
            return False
        if left is None or isinstance(left, (bool, int, str)):
            if left != right:
                return False
            continue
        if isinstance(left, float):
            if not math.isfinite(left) or not math.isfinite(right):
                return False
            if left == 0.0 and right == 0.0:
                if math.copysign(1.0, left) != math.copysign(1.0, right):
                    return False
                continue
            if left != right:
                return False
            continue
        if isinstance(left, list):
            if len(left) != len(right):
                return False
            for left_item, right_item in zip(left, right, strict=True):
                stack.append((left_item, right_item))
            continue
        if isinstance(left, dict):
            if left.keys() != right.keys():
                return False
            for key, right_val in right.items():
                stack.append((left[key], right_val))
            continue
        return False
    return True


def _extract_id(record: dict[str, Any], id_field: str) -> str | None:
    """Extract a canonical string identifier from a record or return None if invalid."""
    value = record.get(id_field)
    if isinstance(value, str) and value:
        return value
    if isinstance(value, int) and not isinstance(value, bool):
        return str(value)
    return None


def _index_unordered_exact_records(
    exact_records: list[dict[str, Any]], id_field: str
) -> dict[str, dict[str, Any]]:
    """Build a unique ID index for unordered exact_records; reject missing or duplicate IDs."""
    indexed: dict[str, dict[str, Any]] = {}
    for expected in exact_records:
        rec_id = _extract_id(expected, id_field)
        if rec_id is None:
            raise ValueError(
                "Unordered exact_records requires a valid non-empty string or integer id_field "
                "on every expected record."
            )
        if rec_id in indexed:
            raise ValueError(
                "Unordered exact_records must not contain duplicate expected identifiers."
            )
        indexed[rec_id] = expected
    return indexed


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class TreeMetadataFields(_Strict):
    """Output names reserved for the three computed tree metadata fields."""

    path: str = Field(default="path", min_length=1)
    parent: str = Field(default="parent", min_length=1)
    depth: str = Field(default="depth", min_length=1)

    @model_validator(mode="after")
    def require_distinct_names(self) -> Self:
        if len({self.path, self.parent, self.depth}) != 3:
            raise ValueError("Tree metadata field names must be distinct")
        return self


class ExtractConfig(_Strict):
    """Explicit adapter defining how records are extracted from an MCP CallToolResult."""

    adapter: Literal["structured_json", "text_json", "text_lines"]
    path: list[str] = Field(default_factory=list)
    flatten_children: str | None = Field(default=None, min_length=1)
    name_field: str = Field(default="name", min_length=1)
    tree_metadata_fields: TreeMetadataFields | None = None
    prefix_tags: dict[str, str] = Field(default_factory=dict)
    ignore_prefixes: list[str] = Field(default_factory=list)
    ignore_blank: bool = True
    stop_at_blank: bool = False
    trailing_size: bool = False
    line_whitespace: Literal["strip", "preserve"] = "strip"

    @model_validator(mode="after")
    def validate_adapter_options(self) -> Self:
        prefixes = sorted([*self.prefix_tags, *self.ignore_prefixes])
        if any(not key.strip() for key in prefixes) or any(
            second.startswith(first) for first, second in zip(prefixes, prefixes[1:], strict=False)
        ):
            raise ValueError("Line prefixes must be nonempty and disjoint")
        if self.adapter == "text_lines":
            if self.path or self.flatten_children is not None:
                raise ValueError("path and flatten_children apply only to JSON adapters")
        else:
            if (
                self.prefix_tags
                or self.ignore_prefixes
                or self.stop_at_blank
                or self.trailing_size
                or self.line_whitespace != "strip"
            ):
                raise ValueError("Line-parsing options apply only to text_lines adapter")
        if self.flatten_children is None:
            if self.tree_metadata_fields is not None:
                raise ValueError("tree_metadata_fields requires flatten_children")
        else:
            fields = self.metadata_names()
            if {fields.path, fields.parent, fields.depth} & {
                self.flatten_children,
                self.name_field,
            }:
                raise ValueError("Tree metadata fields overlap the children or node name field")
        return self

    def metadata_names(self) -> TreeMetadataFields:
        return self.tree_metadata_fields or TreeMetadataFields()


class AssertionSpec(_Strict):
    """Declarative record assertions evaluated without code execution."""

    count_equals_size: bool = False
    expected_count: int | None = Field(default=None, ge=0, le=2**53 - 1)
    expected_page_counts: PageCounts | None = None
    id_field: str = Field(default="id", min_length=1)
    unique_ids: bool = True
    ordered: bool = True
    required_fields: list[str] = Field(default_factory=list)
    expected_ids: list[NonEmptyId] | None = None
    expected_values: dict[str, JsonValue] | None = None
    exact_records: list[dict[str, JsonValue]] | None = None
    exact_records_mode: Literal["listed_fields", "full"] = "listed_fields"
    manifest_key: str | None = Field(default=None, min_length=1)
    cross_page_unique: bool = False
    expected_total_ids: list[NonEmptyId] | None = None

    def requires_unique_ids(self) -> bool:
        return (
            self.unique_ids
            or self.cross_page_unique
            or (not self.ordered and self.exact_records is not None)
        )

    def requires_id(self) -> bool:
        return (
            self.requires_unique_ids()
            or self.expected_ids is not None
            or self.expected_total_ids is not None
        )

    @model_validator(mode="after")
    def validate_assertions(self) -> Self:
        if self.expected_values is not None:
            _validate_json_value(self.expected_values)
        if self.exact_records is not None:
            _validate_json_value(self.exact_records)
            if not self.ordered:
                _index_unordered_exact_records(self.exact_records, self.id_field)
        return self


class ManifestEntry(_Strict):
    """Strict schema for a single scenario-size entry inside fixture_manifest."""

    expected_count: int | None = Field(default=None, ge=0, le=2**53 - 1)
    expected_page_counts: PageCounts | None = None
    expected_ids: list[NonEmptyId] | None = None
    exact_records: list[dict[str, JsonValue]] | None = None
    expected_total_ids: list[NonEmptyId] | None = None

    @model_validator(mode="after")
    def validate_values(self) -> Self:
        if self.exact_records is not None:
            _validate_json_value(self.exact_records)
        return self


def validate_manifest_entry(raw_entry: Any, spec: AssertionSpec) -> ManifestEntry:
    """Strictly validate a manifest entry against schema and scenario assertion rules."""
    if not isinstance(raw_entry, dict):
        raise InspectionError("config", "Invalid manifest entry; expected a JSON object.")
    try:
        if not raw_entry or any(value is None for value in raw_entry.values()):
            raise ValueError("Selected manifest constraints cannot be empty or null")
        entry = ManifestEntry.model_validate(raw_entry)
        if not spec.ordered and entry.exact_records is not None:
            _index_unordered_exact_records(entry.exact_records, spec.id_field)
    except (ValidationError, ValueError):
        raise InspectionError(
            "config",
            "Invalid fixture_manifest entry. Check expected types, keys, and unique identifiers.",
        ) from None
    return entry


def compose_assertions(
    spec: AssertionSpec, entry: dict[str, Any] | None, size: int | None
) -> AssertionSpec:
    """Compile the conjunction once per size. Never choose a winner on conflict."""

    def conflict() -> None:
        raise InspectionError("config", "Contradictory workload assertion requirements.")

    if entry is not None:
        fields = validate_manifest_entry(entry, spec).model_dump(exclude_unset=True)
        for key, value in fields.items():
            inline = getattr(spec, key)
            if inline is not None and not _values_equal(inline, value):
                conflict()
        spec = spec.model_copy(update=fields)

    ids, total, records = spec.expected_ids, spec.expected_total_ids, spec.exact_records
    counts = {len(items) for items in (ids, total, records) if items is not None}
    if spec.expected_count is not None:
        counts.add(spec.expected_count)
    if spec.count_equals_size and size is not None:
        counts.add(size)
    if spec.expected_page_counts is not None:
        split_total = sum(spec.expected_page_counts)
        if split_total > 2**53 - 1:
            conflict()
        counts.add(split_total)
    if len(counts) > 1:
        conflict()
    count = next(iter(counts), None)
    unique = spec.requires_unique_ids()
    needs_id = spec.requires_id()
    expected = ids if ids is not None else total
    if ids is not None and total is not None and Counter(ids) != Counter(total):
        conflict()
    if unique and expected is not None and len(set(expected)) != len(expected):
        conflict()

    common = spec.expected_values or {}
    if count != 0:
        if any(key in common and common[key] is None for key in spec.required_fields):
            conflict()
        if spec.id_field in common and needs_id:
            fixed_id = _extract_id(common, spec.id_field)
            if fixed_id is None or (unique and count is not None and count > 1):
                conflict()
            if expected is not None and any(item != fixed_id for item in expected):
                conflict()

    known: list[str] = []
    for index, record in enumerate(records or []):
        if spec.exact_records_mode == "full":
            required = set(spec.required_fields) | common.keys()
            if needs_id:
                required.add(spec.id_field)
            if required - record.keys():
                conflict()
        if any(not _values_equal(record[k], common[k]) for k in record.keys() & common.keys()):
            conflict()
        if any(key in record and record[key] is None for key in spec.required_fields):
            conflict()
        if spec.id_field in record and needs_id:
            value = _extract_id(record, spec.id_field)
            if value is None:
                raise InspectionError("config", "Invalid required identifier in exact_records.")
            known.append(value)
            if ids is not None and spec.ordered and value != ids[index]:
                conflict()
    if unique and len(set(known)) != len(known):
        conflict()
    if expected is not None and Counter(known) - Counter(expected):
        conflict()
    return spec.model_copy(
        update={"expected_count": count, "count_equals_size": False, "manifest_key": None}
    )


def _closed_projection(specs: list[AssertionSpec]) -> bool:
    """Check a known collection directly when its order is fixed or irrelevant.

    Return False if some positions are still unknown, so that the ordinary
    shared-field and position checks can apply without inventing an order.
    """
    full = [
        spec
        for spec in specs
        if spec.exact_records_mode == "full" and spec.exact_records is not None
    ]
    if not full:
        return False

    anchor = next((spec for spec in full if spec.ordered), full[0])
    rows = anchor.exact_records or []
    fixed = anchor.ordered or len(rows) <= 1

    def conflict() -> None:
        raise InspectionError("config", "Conflicting record constraints for identical extractors.")

    # Composition already checked each complete list against its own rules.
    # Compare those lists once, without computing runtime error statistics.
    # Keep one index for all unordered matches, irrespective of their own keys.
    unordered = next((spec for spec in full if not spec.ordered), None)
    if len(full) > 1:
        try:
            expected = (
                _index_unordered_exact_records(rows, unordered.id_field)
                if unordered is not None
                else {}
            )
            for spec in full:
                if spec is anchor:
                    continue
                other = spec.exact_records or []
                if spec.ordered:
                    if not _values_equal(rows, other):
                        conflict()
                elif unordered is not None and not _values_equal(
                    expected, _index_unordered_exact_records(other, unordered.id_field)
                ):
                    conflict()
        except ValueError:
            raise InspectionError("config", "Conflicting full record identifiers.") from None

    remaining = [s for s in specs if s.exact_records is None or s.exact_records_mode != "full"]
    positional = [
        s
        for s in remaining
        if s.ordered and (s.expected_ids is not None or s.exact_records is not None)
    ]
    # A sequence of distinct IDs fixes the only possible permutation. An
    # ordered partial list can supply it too. Never depend on which complete
    # list came first when choosing columns to try.
    if not fixed and positional:
        fields = sorted({s.id_field for s in specs if s.requires_id()})
        for spec in positional:
            for field in fields:
                ids: list[str | None]
                if field == spec.id_field and spec.expected_ids is not None:
                    ids = list(spec.expected_ids)
                elif spec.exact_records is not None:
                    ids = [_extract_id(row, field) for row in spec.exact_records]
                else:
                    continue
                if None in ids or len(set(ids)) != len(rows):
                    continue
                try:
                    indexed = _index_unordered_exact_records(rows, field)
                    rows = [indexed[key] for key in ids if key is not None]
                except (KeyError, ValueError):
                    conflict()
                fixed = True
                break
            if fixed:
                break

    for spec in remaining:
        # Without a fixed order, still verify all order-independent facts.
        check = spec
        if not fixed and spec.ordered:
            check = spec.model_copy(update={"ordered": False, "exact_records": None})
        if not evaluate_assertions(rows, check).correct:
            conflict()
        if check.cross_page_unique or check.expected_total_ids is not None:
            # Page vectors were reconciled separately. Both ID predicates
            # apply to the union of all pages.
            union = check.model_copy(update={"expected_page_counts": None})
            if evaluate_cross_page([rows], union):
                conflict()
    return fixed or not positional


def validate_shared_projection(specs: list[AssertionSpec]) -> None:
    """Check necessary conditions for one extracted list, after per-size composition."""
    counts = {s.expected_count for s in specs if s.expected_count is not None}
    if len(counts) > 1:
        raise InspectionError("config", "Conflicting record counts for identical extractors.")
    page_counts = {
        tuple(s.expected_page_counts) for s in specs if s.expected_page_counts is not None
    }
    if len(page_counts) > 1:
        raise InspectionError("config", "Conflicting page counts for identical extractors.")
    # Per-record predicates alone may all hold on an empty list.
    count = next(iter(counts), 0)
    if not count or _closed_projection(specs):
        return

    def conflict() -> None:
        raise InspectionError("config", "Conflicting record constraints for identical extractors.")

    required = {key for spec in specs for key in spec.required_fields}
    constants: dict[str, Any] = {}
    for spec in specs:
        for key, value in (spec.expected_values or {}).items():
            if not _values_equal(constants.setdefault(key, value), value):
                conflict()

    def merge_fields(merged: dict[str, Any], row: dict[str, Any]) -> None:
        for key, value in row.items():
            if not _values_equal(merged.setdefault(key, value), value):
                conflict()

    ordered_rows: dict[int, dict[str, Any]] = {}
    ordered_full: dict[int, set[str]] = {}
    # A full row closes the key set for every check sharing this projection.
    # An ID may be mandatory even when no check lists it in required_fields.
    id_fields = {s.id_field for s in specs if s.requires_id()}
    full_required = required | constants.keys() | id_fields
    for spec in specs:
        if spec.ordered:
            for index, row in enumerate(spec.exact_records or []):
                merge_fields(ordered_rows.setdefault(index, {}), row)
                if spec.exact_records_mode == "full":
                    keys = set(row)
                    if ordered_full.setdefault(index, keys) != keys or full_required - keys:
                        conflict()
    if any(ordered_rows[index].keys() - keys for index, keys in ordered_full.items()):
        conflict()

    # ID requirements constrain the same column only. An unordered list
    # supplies a multiset, never positional information.
    for field in sorted({s.id_field for s in specs}):
        group = [s for s in specs if s.id_field == field]
        unique = any(s.requires_unique_ids() for s in group)
        sequence: list[str] | None = None
        total: list[str] | None = None
        for spec in group:
            for ids in (spec.expected_ids, spec.expected_total_ids):
                if ids is not None:
                    if total is not None and Counter(total) != Counter(ids):
                        conflict()
                    total = ids
            if spec.ordered and spec.expected_ids is not None:
                if sequence is not None and sequence != spec.expected_ids:
                    conflict()
                sequence = spec.expected_ids
        # Apply the existing local contradiction rules to shared facts.
        common = AssertionSpec(
            id_field=field,
            unique_ids=unique,
            expected_count=count,
            expected_values=constants,
            required_fields=sorted(required),
            expected_ids=sequence,
            expected_total_ids=total,
        )
        compose_assertions(
            common.model_copy(update={"exact_records": list(ordered_rows.values()) or None}),
            None,
            None,
        )
        # A closed list keyed on another column also fixes this column's
        # values. Check its multiset without imposing the list's storage order.
        if field in id_fields:
            for spec in specs:
                if (
                    not spec.ordered
                    and spec.id_field != field
                    and spec.exact_records_mode == "full"
                    and spec.exact_records is not None
                ):
                    compose_assertions(
                        common.model_copy(
                            update={"expected_ids": None, "exact_records": spec.exact_records}
                        ),
                        None,
                        None,
                    )
        keyed: dict[str, dict[str, Any]] = {}
        keyed_full: dict[str, set[str]] = {}
        for spec in group:
            if not spec.ordered and spec.exact_records is not None:
                for key, row in _index_unordered_exact_records(spec.exact_records, field).items():
                    merge_fields(keyed.setdefault(key, {}), row)
                    if spec.exact_records_mode == "full":
                        keys = set(row)
                        if keyed_full.setdefault(key, keys) != keys or full_required - keys:
                            conflict()
        if keyed:
            for index, row in ordered_rows.items():
                row_id = sequence[index] if sequence else _extract_id(row, field)
                if row_id is not None:
                    merge_fields(keyed.setdefault(row_id, {}), row)
                    if index in ordered_full and (
                        keyed_full.setdefault(row_id, ordered_full[index]) != ordered_full[index]
                    ):
                        conflict()
            if any(keyed[key].keys() - keys for key, keys in keyed_full.items()):
                conflict()
            compose_assertions(
                common.model_copy(update={"exact_records": list(keyed.values()), "ordered": False}),
                None,
                None,
            )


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
    nodes: list[Any], children_key: str, name_field: str, fields: TreeMetadataFields
) -> tuple[list[dict[str, Any]], list[str]]:
    """Project the tree without mutating source records or overwriting source fields."""
    metadata_names = {fields.path, fields.parent, fields.depth}
    flat: list[dict[str, Any]] = []
    stack: list[tuple[Any, str, int]] = [(node, "", 0) for node in reversed(nodes)]
    while stack:
        node, parent, depth = stack.pop()
        if not isinstance(node, dict):
            return [], ["extract:invalid_tree"]
        if metadata_names.intersection(node):
            return [], ["extract:tree_metadata_collision"]
        raw_name = node.get(name_field)
        if not isinstance(raw_name, str) or not raw_name:
            return [], ["extract:invalid_tree"]
        rel_path = f"{parent}/{raw_name}" if parent else raw_name
        record = {key: value for key, value in node.items() if key != children_key}
        record[fields.path] = rel_path
        record[fields.parent] = parent
        record[fields.depth] = depth
        flat.append(record)
        children = node.get(children_key)
        if children is not None:
            if not isinstance(children, list):
                return [], ["extract:invalid_tree"]
            for child in reversed(children):
                stack.append((child, rel_path, depth + 1))
    return flat, []


def _extract_json_records(
    root: Any, config: ExtractConfig, *, missing_error: str
) -> tuple[list[dict[str, Any]], list[str]]:
    target, found = _walk_path(root, config.path)
    if not found:
        return [], [missing_error]
    if not isinstance(target, list):
        return [], ["extract:expected_array"]
    if config.flatten_children is not None:
        return _flatten_tree(
            target, config.flatten_children, config.name_field, config.metadata_names()
        )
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
            _validate_json_value(parsed)
        except (ValueError, RecursionError):
            return [], ["extract:invalid_json"]
        return _extract_json_records(parsed, config, missing_error="extract:missing_path")

    # adapter == "text_lines"
    def normalize(value: str) -> str:
        return value if config.line_whitespace == "preserve" else value.strip()

    records: list[dict[str, Any]] = []
    errors: list[str] = []
    for raw_line in combined.splitlines():
        line = normalize(raw_line)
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
                    remainder = normalize(line[len(prefix) :])
                    break
            if matched_tag is None:
                errors.append("extract:unmatched_line")
                continue
            record: dict[str, Any] = {"type": matched_tag}
            if config.trailing_size:
                match = _TRAILING_SIZE_RE.search(remainder)
                if match is not None and match.start() > 0:
                    record["name"] = normalize(remainder[: match.start()])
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


def check_text_structured_json_equivalence(result: CallToolResult) -> list[str]:
    """Opt-in check verifying that content[].text parses to the same JSON as structuredContent."""
    if result.structured_content is None:
        return ["channel:missing_structured_content"]
    blocks = [item.text for item in result.content if item.type == "text"]
    if not blocks:
        return ["channel:missing_text_content"]
    combined = "\n".join(blocks)
    try:
        parsed = json.loads(
            combined,
            object_pairs_hook=_unique_json_pairs,
            parse_constant=_reject_json_constant,
        )
        _validate_json_value(parsed)
    except (ValueError, RecursionError):
        return ["channel:text_invalid_json"]
    if not _values_equal(parsed, result.structured_content):
        return ["channel:text_structured_divergence"]
    return []


def _record_matches_expected(actual: dict[str, Any], expected: dict[str, Any]) -> bool:
    """Verify every expected field exists on actual and equals expected recursively with types."""
    return all(
        field in actual and _values_equal(actual[field], value) for field, value in expected.items()
    )


def _matches_exact_record(actual: dict[str, Any], expected: dict[str, Any], *, full: bool) -> bool:
    return (not full or actual.keys() == expected.keys()) and _record_matches_expected(
        actual, expected
    )


def _count_valid_records(
    records: list[dict[str, Any]],
    *,
    id_field: str,
    unique_ids: bool,
    ordered: bool,
    required_fields: list[str],
    expected_ids: list[str] | None,
    expected_values: dict[str, Any] | None,
    exact_records: list[dict[str, Any]] | None,
    exact_by_id: dict[str, dict[str, Any]] | None,
    full_record_match: bool,
) -> int:
    expected_id_set = set(expected_ids) if expected_ids is not None else None
    require_id = unique_ids or expected_ids is not None or exact_by_id is not None
    seen: set[str] = set()
    valid = 0
    for idx, row in enumerate(records):
        if any(field not in row or row[field] is None for field in required_fields):
            continue
        if expected_values is not None and not _record_matches_expected(row, expected_values):
            continue
        rec_id: str | None = None
        if require_id:
            rec_id = _extract_id(row, id_field)
            if rec_id is None:
                continue
            if unique_ids and rec_id in seen:
                continue
            if expected_id_set is not None and rec_id not in expected_id_set:
                continue
        if exact_by_id is not None:
            if rec_id is None:
                continue
            expected_row = exact_by_id.get(rec_id)
            if expected_row is None or not _matches_exact_record(
                row, expected_row, full=full_record_match
            ):
                continue
        elif ordered and exact_records is not None:
            if idx >= len(exact_records) or not _matches_exact_record(
                row, exact_records[idx], full=full_record_match
            ):
                continue
        if rec_id is not None:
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
    if spec.count_equals_size and size is None:
        raise InspectionError("config", "Missing size for count_equals_size.")
    if manifest_entry is not None or spec.count_equals_size:
        spec = compose_assertions(spec, manifest_entry, size)
    errors: list[str] = list(extract_errors or [])
    expected_count, expected_ids, exact_records = (
        spec.expected_count,
        spec.expected_ids,
        spec.exact_records,
    )

    if expected_count is not None and len(records) != expected_count:
        errors.append("count")

    if spec.required_fields and any(
        any(field not in row or row[field] is None for field in spec.required_fields)
        for row in records
    ):
        errors.append("missing_fields")

    ids = [_extract_id(row, spec.id_field) for row in records]
    non_null_ids = [item for item in ids if item is not None]

    if spec.unique_ids:
        if any(item is None for item in ids):
            errors.append("missing_ids")
        if len(non_null_ids) != len(set(non_null_ids)):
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

    exact_by_id: dict[str, dict[str, Any]] | None = None
    full_record_match = spec.exact_records_mode == "full"
    if exact_records is not None:
        if spec.ordered:
            if len(records) != len(exact_records) or any(
                not _matches_exact_record(actual, expected, full=full_record_match)
                for actual, expected in zip(records, exact_records, strict=True)
            ):
                errors.append("exact_records")
        else:
            try:
                exact_by_id = _index_unordered_exact_records(exact_records, spec.id_field)
            except ValueError:
                raise InspectionError(
                    "config",
                    "Unordered exact_records requires valid unique identifiers on every "
                    "expected record.",
                ) from None
            actual_by_id: dict[str, dict[str, Any]] = {}
            invalid_or_duplicate_actual = False
            for row in records:
                rec_id = _extract_id(row, spec.id_field)
                if rec_id is None or rec_id in actual_by_id:
                    invalid_or_duplicate_actual = True
                    continue
                actual_by_id[rec_id] = row
            if (
                invalid_or_duplicate_actual
                or len(records) != len(exact_records)
                or len(actual_by_id) != len(exact_by_id)
                or any(
                    rec_id not in actual_by_id
                    or not _matches_exact_record(
                        actual_by_id[rec_id], expected, full=full_record_match
                    )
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
            unique_ids=spec.unique_ids,
            ordered=spec.ordered,
            required_fields=spec.required_fields,
            expected_ids=expected_ids,
            expected_values=spec.expected_values,
            exact_records=exact_records,
            exact_by_id=exact_by_id,
            full_record_match=full_record_match,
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
    """Validate cross-page uniqueness and union completeness across calls."""
    if manifest_entry is not None:
        spec = compose_assertions(spec, manifest_entry, None)
    expected_total = spec.expected_total_ids

    errors: list[str] = []
    if spec.expected_page_counts is not None and (
        [len(page) for page in page_records] != spec.expected_page_counts
    ):
        errors.append("page_counts")

    if not spec.cross_page_unique and expected_total is None:
        return errors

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

    if expected_total is not None:
        if missing_id or Counter(all_ids) != Counter(expected_total):
            errors.append("cross_page_completeness")
    return errors
