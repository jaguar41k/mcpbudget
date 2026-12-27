"""Private A/B v1 evidence: nested Format 2, strict provenance, one validation path.

The binding detects accidental substitution; it is not authentication. A coherent
forgery of all observations is outside this trust boundary. No response bodies are
available to replay predicates; validate all saved, observable implications instead.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from mcp.types import CallToolResult

from . import suite
from ._ab_bounds import (
    ByteBound,
    disjoint,
    overlapping,
    path_bound,
    record_pages,
)
from ._ab_bounds import minimum_raw_json_bytes as _minimum_raw_json_bytes
from ._ab_plan import PairPlan
from ._ab_profile import (
    MeasurementProfile,
    expected_profile,
    max_ordinary_token_bytes,
    verify_profile,
)
from ._transparency import _KNOWN_RECORD_ERRORS, _PUBLIC_ERRORS
from .assertions import AssertionSpec, ExtractConfig, _validate_json_value
from .inspection import canonical_json
from .models import InspectionError
from .snapshots import MAX_FILE_BYTES

MAX_EVIDENCE_BYTES = 65 * 1024 * 1024
_EVIDENCE_FIELDS = frozenset(
    {"kind", "ab_evidence_version", "profile", "reference", "candidate", "binding"}
)
_CHANNEL_ERRORS = frozenset(code for code in _PUBLIC_ERRORS if code.startswith("channel:"))
_CROSS_PAGE_ERRORS = frozenset({"page_counts", "cross_page_duplicates", "cross_page_completeness"})


@dataclass(frozen=True, slots=True)
class VerifiedPair:
    profile: MeasurementProfile
    reference: suite.WorkloadBaseline
    candidate: suite.WorkloadBaseline


def _error() -> InspectionError:
    return InspectionError("ab_evidence", "Invalid or inconsistent Verified A/B evidence.")


def canonical_bytes(value: object) -> bytes:
    return canonical_json(value).encode("utf-8")


def _sha(value: object) -> str:
    return hashlib.sha256(canonical_bytes(value)).hexdigest()


def _role_binding(
    role: Literal["reference", "candidate"],
    revision: str | None,
    plan_hash: str,
    profile_hash: str,
    payload_hash: str,
) -> dict[str, Any]:
    material: dict[str, Any] = {
        "role": role,
        "revision": revision,
        "logical_plan_sha256": plan_hash,
        "profile_sha256": profile_hash,
        "payload_sha256": payload_hash,
    }
    return {**material, "role_sha256": _sha(material)}


def binding(
    pair: PairPlan, profile: object, reference: object, candidate: object
) -> dict[str, Any]:
    """Deterministic, named domain separation; never includes launch parameters."""
    profile_hash = _sha(profile)
    material: dict[str, Any] = {
        "binding_version": 1,
        "reference": _role_binding(
            "reference", pair.reference.revision, pair.fingerprint, profile_hash, _sha(reference)
        ),
        "candidate": _role_binding(
            "candidate", pair.candidate.revision, pair.fingerprint, profile_hash, _sha(candidate)
        ),
    }
    return {**material, "pair_sha256": _sha(material)}


def _read_side(raw: object) -> suite.WorkloadBaseline:
    if not isinstance(raw, dict) or "timing" in raw:
        raise _error()
    encoded = canonical_bytes(raw)
    if len(encoded) > MAX_FILE_BYTES:
        raise InspectionError("ab_evidence", "Each nested Format 2 payload is limited to 32 MiB.")
    # The same pre-model typed constants and validators as the existing reader.
    checked = suite._validate_workload_baseline_payload(raw)
    # New evidence comes from the actual complete producer, not permissive old
    # documents with dropped optional keys or values coercible by a model.
    if encoded != canonical_bytes(checked.to_payload(omit_timing=True)):
        raise _error()
    return checked


def projection_codes(trial: suite._Trial, name: str | None) -> frozenset[str]:
    if name is None:
        return frozenset(e for e in trial.errors if not e.startswith(("check:", "channel:")))
    prefix = f"check:{name}:"
    return frozenset(e.removeprefix(prefix) for e in trial.errors if e.startswith(prefix))


def _configured_codes(spec: AssertionSpec, extract: ExtractConfig) -> frozenset[str]:
    # Use the existing error vocabulary and only check *observable* consistency
    # with configured predicates; do not re-evaluate absent records.
    record = {"count", "exact_records"}
    if spec.unique_ids:
        record |= {"missing_ids", "duplicates"}
    if spec.expected_ids is not None:
        record.add("ids_or_order" if spec.ordered else "missing_or_extra_ids")
    if spec.expected_values is not None:
        record.add("expected_values")
    if spec.required_fields:
        record.add("missing_fields")
    if spec.expected_page_counts is not None:
        record.add("page_counts")
    if spec.cross_page_unique:
        record.add("cross_page_duplicates")
    if spec.expected_total_ids is not None:
        record.add("cross_page_completeness")
    allowed = record & _KNOWN_RECORD_ERRORS
    if extract.adapter == "structured_json":
        allowed |= {
            "extract:missing_structured_content",
            "extract:missing_path",
            "extract:expected_array",
            "extract:expected_object_records",
        }
    elif extract.adapter == "text_json":
        allowed |= {
            "extract:missing_text_content",
            "extract:invalid_json",
            "extract:missing_path",
            "extract:expected_array",
            "extract:expected_object_records",
        }
    else:
        allowed |= {"extract:missing_text_content"}
        if extract.prefix_tags:
            allowed.add("extract:unmatched_line")
            if extract.trailing_size:
                allowed.add("extract:missing_size_column")
    if extract.flatten_children is not None:
        allowed |= {"extract:invalid_tree", "extract:tree_metadata_collision"}
    return frozenset(allowed & _PUBLIC_ERRORS)


@dataclass(frozen=True, slots=True)
class _ProjectionEvidence:
    name: str | None
    extract: ExtractConfig
    spec: AssertionSpec
    key: str
    allowed_codes: frozenset[str]
    structured_bound: ByteBound | None
    text_bound: ByteBound
    possible_shape: bool

    @property
    def minimum_structured_bytes(self) -> int | None:
        return self.structured_bound.total if self.structured_bound is not None else None

    @property
    def minimum_text_bytes(self) -> int:
        return self.text_bound.total

    @property
    def minimum_largest_structured_page(self) -> int | None:
        return self.structured_bound.largest if self.structured_bound is not None else None

    @property
    def minimum_largest_text_page(self) -> int:
        return self.text_bound.largest


def _line_source_minimum(extract: ExtractConfig, record: dict[str, Any]) -> tuple[int, bool]:
    """Minimum actual text bytes, allowing synthetic separators between blocks.

    The line extractor emits a fixed key set and duplicates the extracted id.
    In tagged mode the type is computed from a nonempty configured prefix, not
    itself observed text. Empty blocks joined with a newline CAN yield an empty
    line under ignore_blank=false, so a zero lower bound is legitimate there.
    """
    if not extract.prefix_tags:
        line = record.get("line")
        if set(record) != {"line", "id"} or not isinstance(line, str) or record["id"] != line:
            return 0, False
        if (not line and extract.ignore_blank) or (line and line.splitlines() != [line]):
            return 0, False
        if extract.line_whitespace == "strip" and line.strip() != line:
            return 0, False
        if any(line.startswith(prefix) for prefix in extract.ignore_prefixes):
            return 0, False
        return len(line.encode("utf-8")), True
    required = {"type", "name", "id"} | ({"size_text"} if extract.trailing_size else set())
    name, tag = record.get("name"), record.get("type")
    if (
        set(record) != required
        or not isinstance(name, str)
        or not isinstance(tag, str)
        or record["id"] != name
        or (name and name.splitlines() != [name])
        or (extract.line_whitespace == "strip" and name.strip() != name)
    ):
        return 0, False
    matches = [
        len(prefix.encode("utf-8")) for prefix, value in extract.prefix_tags.items() if value == tag
    ]
    if not matches:
        return 0, False
    size_text = record.get("size_text", "")
    if not isinstance(size_text, str) or size_text.strip() != size_text:
        return 0, False
    if extract.trailing_size and tag != "directory" and not size_text:
        return 0, False
    return min(matches) + len(name.encode("utf-8")) + len(size_text.encode("utf-8")), True


def _projection_evidence(
    name: str | None, extract: ExtractConfig, spec: AssertionSpec, calls: int
) -> _ProjectionEvidence:
    """Derive conservative size/shape implications once per measured row.

    Exact full records are already fixed by the immutable contract. We neither
    re-evaluate predicates nor reconstruct any response body. Distinct named
    projections may overlap; their lower bounds are enforced independently,
    never added together. For a flattened tree exclude derived metadata: those
    keys were not present in the original nodes. Each real node's own fields
    still take bytes, independently of its children. For ordinary arrays add
    only the required per-page brackets and record separators.
    """
    records = spec.exact_records
    if records is None:
        raise _error()
    possible = True
    structured_record_sizes: list[int] = []
    text_record_sizes: list[int] = []
    counts = spec.expected_page_counts or [len(records)]
    if len(counts) != calls:
        raise _error()
    if extract.adapter == "text_lines":
        for record in records:
            count, shape = _line_source_minimum(extract, record)
            text_record_sizes.append(count)
            possible &= shape
    else:
        for record in records:
            source = record
            if extract.flatten_children is not None:
                fields = extract.metadata_names()
                computed = {fields.path, fields.parent, fields.depth}
                node_name = record.get(extract.name_field)
                path = record.get(fields.path)
                parent = record.get(fields.parent)
                depth = record.get(fields.depth)
                if (
                    not computed <= record.keys()
                    or extract.flatten_children in record
                    or not isinstance(node_name, str)
                    or not node_name
                    or not isinstance(path, str)
                    or not isinstance(parent, str)
                    or type(depth) is not int
                    or depth < 0
                    or bool(parent) != (depth > 0)
                    or path != (f"{parent}/{node_name}" if parent else node_name)
                ):
                    possible = False
                source = {key: value for key, value in record.items() if key not in computed}
            structured_record_sizes.append(len(canonical_bytes(source)))
            text_record_sizes.append(_minimum_raw_json_bytes(source))
    is_json = extract.adapter != "text_lines"
    ordered = spec.ordered or calls == 1
    commas = is_json and extract.flatten_children is None
    structured = (
        record_pages(structured_record_sizes, counts, ordered=ordered, brackets=2, commas=commas)
        if is_json
        else None
    )
    text = record_pages(
        text_record_sizes, counts, ordered=ordered, brackets=2 if is_json else 0, commas=commas
    )
    return _ProjectionEvidence(
        name,
        extract,
        spec,
        suite._projection_key(extract),
        _configured_codes(spec, extract),
        structured,
        text,
        possible,
    )


def _projection_evidences(
    scenario: suite.PlannedScenario, size: suite.PlannedSize
) -> tuple[_ProjectionEvidence, ...]:
    return (
        _projection_evidence(None, scenario.extract, size.assertions, size.call_count),
        *(
            _projection_evidence(c.name, c.extract, c.assertions, size.call_count)
            for c in size.secondary_checks
        ),
    )


def _minimum_response_bytes_per_call() -> int:
    # The current official SDK requires a content array. In the fixed canonical
    # representation, an empty array is the shortest possible content value.
    # Preserve a conservative fallback on a future SDK schema without that
    # required serialized field; profile metadata still binds the producer.
    field = CallToolResult.model_fields.get("content")
    if (
        field is not None
        and field.is_required()
        and not field.exclude
        and field.exclude_if is None
        and (field.serialization_alias or field.alias or "content") == "content"
    ):
        return len(canonical_bytes({"content": []}))
    return 2


def _structured_in_serialized_body() -> bool:
    # A non-None separately observed structured value is serialized as a
    # distinct nested field for the current SDK. Be conservative if a future
    # schema changes its default/alias/exclusion behavior.
    field = CallToolResult.model_fields.get("structured_content")
    return bool(
        field is not None
        and (field.default is None or field.is_required())
        and not field.exclude
        and field.exclude_if is None
        and (field.serialization_alias or field.alias or "structured_content") != "_meta"
    )


def _check_trial_scope(
    trial: suite._Trial,
    scenario: suite.PlannedScenario,
    size: suite.PlannedSize,
    projections: tuple[_ProjectionEvidence, ...],
    recorded_response_limit: int,
    token_byte_limit: int,
) -> None:
    """Validate reasons by their actual role and enforce channel/count implications.

    This is A/B-specific stricter evidence admission. It never asserts equality
    of the bodies and never loosens the original Format 2 reader.
    """
    # Every complete SDK result serializes as a nonempty JSON object, and the
    # response metric is the SUM over calls, not tokenization of a concatenation.
    envelope = _minimum_response_bytes_per_call()
    structured_in_body = _structured_in_serialized_body()
    minimum_response = envelope * size.call_count
    if structured_in_body:
        minimum_response += trial.structured_bytes
    if (
        trial.response_tokens < size.call_count
        or trial.response_bytes < minimum_response
        or trial.response_tokens * token_byte_limit < trial.response_bytes
        or trial.structured_tokens * token_byte_limit < trial.structured_bytes
    ):
        raise _error()
    structured_paths: list[tuple[list[str], ByteBound]] = []
    text_paths: list[tuple[list[str], ByteBound]] = []
    text_views: list[ByteBound] = []
    expected_errors: set[str] = (
        set(_CHANNEL_ERRORS) if scenario.require_text_structured_equivalence else set()
    )
    observed_extract_errors: dict[str, frozenset[str]] = {}
    channel_codes = set(trial.errors) & _CHANNEL_ERRORS
    parity_passed = scenario.require_text_structured_equivalence and not channel_codes
    for projection in projections:
        name, extract, spec = projection.name, projection.extract, projection.spec
        prefix = "" if name is None else f"check:{name}:"
        expected_errors.update(prefix + code for code in projection.allowed_codes)
        codes = projection_codes(trial, name)
        count = trial.returned_record_count if name is None else trial.secondary_counts[name]
        if spec.exact_records is None:
            raise _error()
        expected_count = len(spec.exact_records)
        if count != expected_count and "exact_records" not in codes:
            raise _error()
        extract_codes = frozenset(code for code in codes if code.startswith("extract:"))
        if observed_extract_errors.setdefault(projection.key, extract_codes) != extract_codes:
            raise _error()
        if (
            scenario.require_text_structured_equivalence
            and extract.adapter == "text_json"
            and "channel:text_invalid_json" in channel_codes
            and "extract:invalid_json" not in extract_codes
        ):
            raise _error()
        if name is None and (spec.ordered or spec.unique_ids):
            if trial.valid_record_count > expected_count:
                raise _error()
            if count == expected_count == trial.valid_record_count and "exact_records" in codes:
                raise _error()
        if size.call_count == 1:
            # JSON extractors either return their entire list/tree or no records
            # on these failures. A text-lines parser can retain other valid lines.
            if count and extract_codes - {"extract:unmatched_line", "extract:missing_size_column"}:
                raise _error()
            if (
                "extract:missing_structured_content" in extract_codes
                and (trial.structured_tokens or trial.structured_bytes)
            ) or ("extract:missing_text_content" in extract_codes and trial.text_tokens):
                raise _error()
        if name is None and not (codes - _CROSS_PAGE_ERRORS) and trial.valid_record_count != count:
            raise _error()
        if not codes:
            # The successful full projection on every measured call establishes
            # observable lower bounds, independently of any other failed check.
            if not projection.possible_shape:
                raise _error()
            if extract.adapter == "structured_json" or (
                extract.adapter == "text_json" and parity_passed
            ):
                if projection.structured_bound is None or trial.structured_tokens < size.call_count:
                    raise _error()
                structured_paths.append((extract.path, projection.structured_bound))
            if extract.adapter == "text_json" and trial.text_tokens < size.call_count:
                raise _error()
            if extract.adapter == "text_json" or (
                extract.adapter == "structured_json" and parity_passed
            ):
                text_paths.append((extract.path, projection.text_bound))
            elif extract.adapter == "text_lines":
                # A line projection can overlap the JSON representation or
                # another line projection. It is not a separate SDK field.
                text_views.append(projection.text_bound)
    # The same JSON document on each call contains all successfully checked
    # keys. Sum only provably disjoint sibling branches, sharing common keys;
    # duplicate paths or ancestor/descendant views can overlap.
    structured_bound = path_bound(structured_paths) if structured_paths else None
    if text_paths:
        text_views.append(path_bound(text_paths))
    text_bound = overlapping(text_views) if text_views else None
    if structured_bound is not None and trial.structured_bytes < structured_bound.total:
        raise _error()
    if text_bound is not None and (
        trial.response_bytes < minimum_response + text_bound.total
        # No text_bytes measurement exists. A successful full projection only
        # proves a conservative lower bound on bytes in actual text blocks.
        or trial.text_tokens * token_byte_limit < text_bound.total
    ):
        raise _error()
    necessary_fields: list[ByteBound] = []
    if structured_in_body and structured_bound is not None:
        necessary_fields.append(structured_bound)
    if text_bound is not None:
        necessary_fields.append(text_bound)
    if necessary_fields and envelope + disjoint(necessary_fields).largest > recorded_response_limit:
        raise _error()
    if not set(trial.errors) <= expected_errors:
        raise _error()
    if size.call_count == 1 and (
        ("channel:missing_structured_content" in channel_codes and trial.structured_bytes)
        or ("channel:missing_text_content" in channel_codes and trial.text_tokens)
    ):
        raise _error()
    if parity_passed:
        if (
            trial.structured_tokens < size.call_count
            or trial.structured_bytes < size.call_count
            or trial.text_tokens < size.call_count
        ):
            raise _error()


def _validate_side_against_plan(
    raw: object, plan: suite.WorkloadExecutionPlan, *, live: bool
) -> suite.WorkloadBaseline:
    side = _read_side(raw)
    suite.ensure_artifact_matches_plan(side, plan, label="A/B")
    if side.revision != plan.revision or side.synthetic != plan.synthetic or not side.server_name:
        raise InspectionError(
            "ab_incompatible", "Recorded role, fixture type or server identity differs."
        )
    if live and (
        side.max_response_bytes != plan.max_response_bytes
        or side.request_timeout_seconds != plan.request_timeout_seconds
    ):
        raise _error()
    local = expected_profile(side.encoding, side.protocol_version)
    token_byte_limit = max_ordinary_token_bytes(local)
    verify_profile(local.model_dump(), side, side)
    for sc, planned in zip(side.scenarios, plan.scenarios, strict=True):
        for row, size in zip(sc.results, planned.size_plans, strict=True):
            projections = _projection_evidences(planned, size)
            for trial in row.trials:
                _check_trial_scope(
                    trial, planned, size, projections, side.max_response_bytes, token_byte_limit
                )
    return side


def validate_live_side(raw: object, plan: suite.WorkloadExecutionPlan) -> suite.WorkloadBaseline:
    """A complete, coherent A is required before starting B."""
    try:
        _validate_json_value(raw, max_depth=72)
        return _validate_side_against_plan(raw, plan, live=True)
    except InspectionError:
        raise
    except (ValueError, RecursionError, OverflowError, TypeError, KeyError):
        raise _error() from None


def validate_evidence(raw: object, pair: PairPlan, *, live: bool = False) -> VerifiedPair:
    try:
        _validate_json_value(raw, max_depth=72)
        if (
            not isinstance(raw, dict)
            or set(raw) != _EVIDENCE_FIELDS
            or raw["kind"] != "workload_ab_evidence"
            or type(raw["ab_evidence_version"]) is not int
            or raw["ab_evidence_version"] != 1
        ):
            raise _error()
        if len(canonical_bytes(raw)) + 1 > MAX_EVIDENCE_BYTES:
            raise InspectionError("ab_evidence", "A/B evidence exceeds 65 MiB.")
        before = _validate_side_against_plan(raw["reference"], pair.reference, live=live)
        after = _validate_side_against_plan(raw["candidate"], pair.candidate, live=live)
        if before.server_name != after.server_name:
            raise InspectionError("ab_incompatible", "Recorded server identities differ.")
        profile = verify_profile(raw["profile"], before, after)
        expected = binding(pair, raw["profile"], raw["reference"], raw["candidate"])
        if canonical_bytes(raw["binding"]) != canonical_bytes(expected):
            raise InspectionError("ab_evidence", "Evidence role or content binding differs.")
        suite.ensure_workloads_compatible(before, after)
        # compare_workloads later rechecks BOTH artifacts under the B plan.
        return VerifiedPair(profile, before, after)
    except InspectionError:
        raise
    except (ValueError, RecursionError, OverflowError, TypeError, KeyError, OSError):
        raise _error() from None


def decode_evidence(data: bytes, pair: PairPlan, *, live: bool = False) -> VerifiedPair:
    if len(data) > MAX_EVIDENCE_BYTES:
        raise InspectionError("ab_evidence", "A/B evidence exceeds 65 MiB.")
    try:
        raw: object = json.loads(
            data.decode("utf-8"),
            object_pairs_hook=suite._unique_json_pairs,
            parse_constant=suite._reject_json_constant,
        )
    except (ValueError, RecursionError, OverflowError):
        raise _error() from None
    return validate_evidence(raw, pair, live=live)


def read_evidence(path: Path, pair: PairPlan) -> VerifiedPair:
    try:
        if not path.is_file():
            raise InspectionError("ab_evidence", "Evidence input must be a regular file.")
        with path.open("rb") as stream:
            data = stream.read(MAX_EVIDENCE_BYTES + 1)
    except (OSError, ValueError, RecursionError):
        raise InspectionError("ab_evidence", "Cannot read Verified A/B evidence.") from None
    return decode_evidence(data, pair)


def form_evidence(
    reference: dict[str, Any], candidate: dict[str, Any], pair: PairPlan
) -> tuple[bytes, VerifiedPair]:
    """Construct, serialize, then consume the same closed evidence as offline check."""
    try:
        profile = expected_profile(pair.reference.encoding, reference["protocol_version"])
        prof = profile.model_dump()
        payload = {
            "kind": "workload_ab_evidence",
            "ab_evidence_version": 1,
            "profile": prof,
            "reference": reference,
            "candidate": candidate,
            "binding": binding(pair, prof, reference, candidate),
        }
        raw = canonical_bytes(payload) + b"\n"
        return raw, decode_evidence(raw, pair, live=True)
    except InspectionError:
        raise
    except (ValueError, RecursionError, OverflowError, TypeError, KeyError):
        raise _error() from None
