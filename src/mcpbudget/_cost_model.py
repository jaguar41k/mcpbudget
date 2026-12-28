"""Closed numeric evidence for optional Verified A/B cost diagnostics.

This is not Format 2 and never contains a response, argument, path, tool
identifier, or digest of a response. These are consistency checks on a trusted
recorder, not authentication or reconstruction of absent payloads.
"""

from __future__ import annotations

import sys
from collections import Counter
from collections.abc import Iterator
from functools import lru_cache
from types import UnionType
from typing import Annotated, Literal, Self, Union, get_args, get_origin

from mcp.types import CallToolResult, TextContent
from mcp_types.version import HANDSHAKE_PROTOCOL_VERSIONS, MODERN_PROTOCOL_VERSIONS
from pydantic import BaseModel, ConfigDict, Field, model_validator
from pydantic.fields import FieldInfo

from . import suite
from ._ab_decision import DecisionFacts, Outcome, State, resolve_decision
from ._ab_profile import MeasurementProfile, expected_profile, max_ordinary_token_bytes
from ._cost_observation import CallCoordinate, Phase, StructuredState
from .inspection import MAX_CATALOG_BYTES, canonical_json

MAX_CALLS = 512
MAX_ROWS = 128
MAX_CALL_BYTES = 1024 * 1024
MAX_RAW_BYTES = 64 * 1024 * 1024
MAX_BLOCKS = 128
MAX_TOTAL_BLOCKS = 8192
MAX_FILE_BYTES = 16 * 1024 * 1024
MAX_DETAILS = 24
MAX_INTEGER = 2**53 - 1
# The v1 profile accepts the pinned ordinary vocabulary byte ceiling only.
TOKEN_BYTES = 128
Encoding = Literal["o200k_base", "cl100k_base"]
Role = Literal["A", "B"]
Count = Annotated[int, Field(ge=0, le=MAX_INTEGER)]
Positive = Annotated[int, Field(ge=1, le=MAX_INTEGER)]
Index = Annotated[int, Field(ge=1, le=MAX_ROWS)]
Page = Annotated[int, Field(ge=1, le=50)]
Block = Annotated[int, Field(ge=1, le=MAX_BLOCKS)]
ByteCount = Annotated[int, Field(ge=0, le=MAX_RAW_BYTES)]
Reason = Literal[
    "contract_failed",
    "budget_failed",
    "reduction_not_established",
    "varied",
    "mixed",
    "contract_and_policy_passed",
    "contract_passed_no_policy",
]


class Closed(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True, allow_inf_nan=False)


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


class Metric(Closed):
    utf8_bytes: ByteCount
    primary_tokens: ByteCount
    compare_tokens: ByteCount | None

    @model_validator(mode="after")
    def check_tokens(self) -> Self:
        for count in (self.primary_tokens, self.compare_tokens):
            if count is not None:
                require(
                    count <= self.utf8_bytes <= TOKEN_BYTES * count,
                    "Impossible ordinary token byte bound.",
                )
        return self

    def check_encoding(self, dual: bool) -> None:
        require((self.compare_tokens is not None) == dual, "Encoding coverage differs.")


class Coordinate(Closed):
    scenario: Index
    size: Positive
    phase: Phase
    trial: Page
    page: Page

    def key(self) -> CallCoordinate:
        return CallCoordinate(self.scenario, self.size, self.phase, self.trial, self.page)


class TextBlock(Closed):
    index: Block
    metric: Metric


def _serialized_key(name: str, field: FieldInfo) -> str:
    if field.serialization_alias is not None:
        return field.serialization_alias
    return field.alias if field.alias is not None else name


def _required_json_members(
    model: type[BaseModel], seen: frozenset[type[BaseModel]]
) -> dict[str, int]:
    """Required serialized member keys and conservative value-byte minima."""
    fields = model.model_fields
    aliases = Counter(_serialized_key(name, field) for name, field in fields.items())
    callbacks = {
        name
        for serializer in model.__pydantic_decorators__.field_serializers.values()
        for name in serializer.info.fields
    }
    required: dict[str, int] = {}
    for name, field in fields.items():
        if (
            not field.is_required()
            or field.exclude
            or field.exclude_if is not None
            or name in callbacks
            or "*" in callbacks
        ):
            continue
        key = _serialized_key(name, field)
        # Do not infer the value type if a serializer/annotation, ambiguous
        # alias, or extra-field spelling could change that value on dump.
        minimum = (
            _json_value_minimum(field.annotation, seen | {model})
            if not field.metadata and aliases[key] == 1 and key == name
            else 1
        )
        required[key] = min(required.get(key, minimum), minimum)
    return required


def _json_object_minimum(members: dict[str, int]) -> int:
    return (
        2
        + max(0, len(members) - 1)
        + sum(
            len(canonical_json(key).encode("utf-8")) + 1 + value for key, value in members.items()
        )
    )


def _json_value_minimum(annotation: object, seen: frozenset[type[BaseModel]]) -> int:
    # Any JSON value costs >=1. Empty strings cost two quotes. A validated
    # nested ordinary Pydantic object has its own required fields, recursively
    # disjoint from the outer object; an unknown/custom/root shape falls back
    # to the generic bound. Stop recursion on schema cycles.
    if annotation is str:
        return 2
    if get_origin(annotation) in (Union, UnionType):
        options = get_args(annotation)
        return min((_json_value_minimum(option, seen) for option in options), default=1)
    if (
        isinstance(annotation, type)
        and issubclass(annotation, BaseModel)
        and annotation not in seen
        and not annotation.__pydantic_root_model__
        and not annotation.__pydantic_decorators__.model_serializers
    ):
        return _json_object_minimum(_required_json_members(annotation, seen))
    return 1


@lru_cache(maxsize=1)
def _sdk_content_schema() -> tuple[int, tuple[tuple[type[BaseModel], frozenset[str]], ...]]:
    """Necessary compact JSON bytes of one validated, non-text SDK block.

    This is inspection of the installed SDK schema, not a call to a server
    or a serializer. Required, unexcluded fields are set on validated SDK
    models even with exclude_unset=True. Do NOT count the default `type`.
    Count required keys, colons, minimum JSON values, commas and braces.
    A nonempty object thus needs at least six bytes even with an empty key.
    The admitted 2.3.0 union yields a 20-byte floor: ResourceLink's two
    required strings are the shortest variant; a nested resource also needs
    its own required members. Refuse an unsupported top-level schema rather
    than silently inheriting a proof for a different SDK shape.
    """
    field = CallToolResult.model_fields.get("content")
    require(
        field is not None
        and field.is_required()
        and not field.exclude
        and field.exclude_if is None
        and _serialized_key("content", field) == "content"
        and not CallToolResult.__pydantic_decorators__.model_serializers
        and all(
            "content" not in serializer.info.fields and "*" not in serializer.info.fields
            for serializer in CallToolResult.__pydantic_decorators__.field_serializers.values()
        ),
        "Unsupported SDK content shape.",
    )
    if field is None:
        raise ValueError("Unsupported SDK content shape.")
    annotation = field.annotation
    require(get_origin(annotation) is list, "Unsupported SDK content shape.")
    item_types = get_args(annotation)
    require(len(item_types) == 1, "Unsupported SDK content shape.")
    variants = get_args(item_types[0])
    require(TextContent in variants and len(variants) > 1, "Unsupported SDK content variants.")
    minima: list[int] = []
    required_keys: list[tuple[type[BaseModel], frozenset[str]]] = []
    for variant in variants:
        require(
            isinstance(variant, type)
            and issubclass(variant, BaseModel)
            and not variant.__pydantic_root_model__
            and not variant.__pydantic_decorators__.model_serializers,
            "Unsupported SDK content variant.",
        )
        fields = variant.model_fields
        kind = fields.get("type")
        require(
            kind is not None
            and get_origin(kind.annotation) is Literal
            and len(get_args(kind.annotation)) == 1
            and (get_args(kind.annotation)[0] == "text") == (variant is TextContent),
            "Unsupported SDK content discriminator.",
        )
        members = _required_json_members(variant, frozenset())
        required_keys.append((variant, frozenset(members)))
        if variant is TextContent:
            require("text" in members, "Unsupported SDK text shape.")
            continue
        require(bool(members), "SDK non-text block has no required serialized field.")
        minima.append(_json_object_minimum(members))
    return min(minima), tuple(required_keys)


def sdk_nontext_minimum_bytes() -> int:
    return _sdk_content_schema()[0]


def sdk_content_required_keys(variant: type[BaseModel]) -> frozenset[str]:
    for known, keys in _sdk_content_schema()[1]:
        if known is variant:
            return keys
    raise ValueError("Unadmitted SDK content variant.")


class Observation(Closed):
    coordinate: Coordinate
    raw: Metric
    response: Metric
    top_meta: bool
    content_present: bool
    content_count: int = Field(ge=0, le=MAX_BLOCKS)
    structured_state: StructuredState
    structured: Metric | None
    text_blocks: list[TextBlock] = Field(max_length=MAX_BLOCKS)
    text_joined: Metric | None

    @model_validator(mode="after")
    def check_channels(self) -> Self:
        # The admitted SDK profile has a required serialized content array.
        require(self.content_present, "Missing SDK content array.")
        require(
            self.raw.utf8_bytes <= MAX_CALL_BYTES,
            "Raw response exceeds diagnostic limit.",
        )
        if self.top_meta:
            # At least ,"_meta":{} (or a longer serialized null/object).
            require(
                self.raw.utf8_bytes >= self.response.utf8_bytes + 11,
                "Top metadata bytes are inconsistent.",
            )
        else:
            require(self.raw == self.response, "Absent top metadata must preserve raw metrics.")
        require(
            (self.structured is not None) == (self.structured_state == "value"),
            "Structured channel presence differs.",
        )
        positions = [block.index for block in self.text_blocks]
        require(
            positions == sorted(set(positions)) and all(i <= self.content_count for i in positions),
            "Text block positions are inconsistent.",
        )
        joined = self.text_joined
        if not self.text_blocks:
            require(joined is None, "Absent text channel cannot have joined metrics.")
        else:
            require(joined is not None, "Text channel needs joined metrics.")
            # Keep a real guard, including under python -O.
            if joined is None:
                raise ValueError("Text channel needs joined metrics.")
            require(
                joined.utf8_bytes
                == sum(b.metric.utf8_bytes for b in self.text_blocks) + len(self.text_blocks) - 1,
                "Joined LF byte count differs.",
            )
            if len(self.text_blocks) == 1:
                require(
                    joined == self.text_blocks[0].metric,
                    "One text block must equal joined text for all metrics.",
                )

        # Necessary serialized-byte accounting of disjoint JSON fields, not an
        # additive token formula. Escaping can only increase the textual bytes.
        minimum = len('{"content":[]}')
        minimum += max(0, self.content_count - 1)
        minimum += sdk_nontext_minimum_bytes() * (self.content_count - len(self.text_blocks))
        minimum += sum(len('{"text":""}') + b.metric.utf8_bytes for b in self.text_blocks)
        if self.structured is not None:
            require(self.structured.utf8_bytes >= 1, "Structured value is too small.")
            minimum += len(',"structuredContent":') + self.structured.utf8_bytes
        elif self.structured_state == "null":
            minimum += len(',"structuredContent":null')
        require(
            self.response.utf8_bytes >= minimum,
            "Serialized response cannot contain the observed channels.",
        )
        return self

    def check_encoding(self, dual: bool) -> None:
        for metric in (
            self.raw,
            self.response,
            self.structured,
            self.text_joined,
            *(block.metric for block in self.text_blocks),
        ):
            if metric is not None:
                metric.check_encoding(dual)

    def separate(self) -> Metric | None:
        if not self.text_blocks:
            return None
        values = [block.metric for block in self.text_blocks]
        compare = [v.compare_tokens for v in values]
        require(
            all(c is None for c in compare) or all(c is not None for c in compare),
            "Inconsistent text block encoding coverage.",
        )
        return Metric(
            utf8_bytes=sum(v.utf8_bytes for v in values),
            primary_tokens=sum(v.primary_tokens for v in values),
            compare_tokens=(
                sum(c for c in compare if c is not None) if compare[0] is not None else None
            ),
        )

    def measured_identity(self) -> tuple[object, ...]:
        """Top metadata/raw metrics can vary even in one ordinary content group."""
        return (
            self.response,
            self.content_present,
            self.content_count,
            self.structured_state,
            self.structured,
            self.text_blocks,
            self.text_joined,
        )


class ProjectionShape(Closed):
    adapter: Literal["structured_json", "text_json", "text_lines"]
    flattened: bool
    ordered: bool
    expected_count: Count
    expected_page_counts: list[Count] | None = Field(max_length=50)


class RowShape(Closed):
    scenario: Index
    size: Positive
    pages: Page
    projections: list[ProjectionShape] = Field(min_length=1, max_length=11)
    parity_required: bool
    candidate_budget: suite.WorkloadBudget

    @model_validator(mode="after")
    def check_shape(self) -> Self:
        require(self.projections[0].expected_count > 0, "Primary contract must be nonempty.")
        for projection in self.projections:
            require(
                not projection.flattened or projection.adapter != "text_lines",
                "Line projection cannot flatten a JSON tree.",
            )
            vector = projection.expected_page_counts
            require(
                (vector is not None or self.pages == 1)
                and (
                    vector is None
                    or (len(vector) == self.pages and sum(vector) == projection.expected_count)
                ),
                "Expected page shape differs.",
            )
        return self


class ProjectionReceipt(Closed):
    records: Count
    page_counts: list[Count] | None = Field(max_length=50)
    failed: bool


def check_text_adapter_can_complete(page: Observation) -> None:
    # The ordinary text adapter raises rather than completing on exclusively
    # non-text blocks. An empty content array may still be a semantic failure.
    require(
        not page.content_count or bool(page.text_blocks),
        "A text adapter cannot complete on exclusively non-text blocks.",
    )


def text_source_bytes(page: Observation) -> int:
    # The LF separators are added by the extractor, not observed in the
    # source blocks. They can separate JSON tokens but cannot supply any.
    return sum(block.metric.utf8_bytes for block in page.text_blocks)


def parity_canonical_capacity(source_bytes: int) -> int | None:
    """Conservative upper bound for the compact spelling of equal JSON.

    LF separators only contribute whitespace. Canonical strings, integers,
    literals, object/array punctuation and key order cannot add bytes to the
    source token spellings. Only a parsed floating-point exponent may expand.
    A float lexeme costs at least three source bytes. On a CPython binary64
    short-repr runtime a finite float needs at most 17 significant decimal
    digits; even fixed notation spanning the full exponent range -324..308
    (including sign, decimal point and an integral .0) fits 350 bytes.
    Scientific notation is shorter. Thus each float can add at most 347
    bytes, and there can be at most floor(source_bytes/3) of them. This is
    deliberately loose, not an equality of raw/canonical JSON lengths.
    On other runtimes retain the exact <3-byte case (no float is possible)
    and make no general floating-point expansion assumption.
    """
    if source_bytes < 3:
        return source_bytes
    info = sys.float_info
    if (
        sys.implementation.name == "cpython"
        and sys.float_repr_style == "short"
        and (info.radix, info.mant_dig, info.min_exp, info.max_exp) == (2, 53, -1021, 1024)
    ):
        return source_bytes + 347 * (source_bytes // 3)
    return None


def parity_page_possible(page: Observation) -> bool:
    if page.structured is None or page.text_joined is None:
        return False
    source_bytes = text_source_bytes(page)
    capacity = parity_canonical_capacity(source_bytes)
    return source_bytes > 0 and (capacity is None or page.structured.utf8_bytes <= capacity)


def json_record_bound(byte_count: int, *, flattened: bool) -> tuple[bool, int]:
    """Necessary bytes for the array and its actual object records.

    Zero records still needs []. N > 0 records in one array need two
    brackets, N pairs of braces and N-1 commas: 3*N+1. A flattened
    forest with N nodes and K nonempty lists (including the root list)
    needs 2*N braces, 2*K brackets and N-K sibling commas, disjoint
    punctuation totaling 3*N+K >= 3*N+1. Each flattened node also needs
    its own nonempty JSON string name member (at least six bytes for a
    quoted key, colon and quoted nonempty value). It is not generated
    metadata, and the name bytes are disjoint from that punctuation.
    Other path, key, escaping and nested value bytes only increase cost.
    These are necessary bounds, never a proof that a payload was JSON.
    """
    if byte_count < 2:
        return False, 0
    return True, max(0, (byte_count - 1) // (9 if flattened else 3))


def projection_page_bound(
    page: Observation, shape: ProjectionShape, *, parity_matched: bool = False
) -> tuple[bool, int]:
    """Necessary feasibility, not a reconstruction of omitted records."""
    if shape.adapter == "structured_json":
        metric = page.structured
    else:
        check_text_adapter_can_complete(page)
        metric = page.text_joined
    if metric is None:
        return False, 0
    if shape.adapter == "text_lines":
        # Literal inserted LFs CAN produce blank line records. An existing
        # empty block may validly yield zero; do not apply the JSON bound here.
        return True, metric.utf8_bytes
    byte_count = (
        metric.utf8_bytes if shape.adapter == "structured_json" else text_source_bytes(page)
    )
    if parity_matched:
        # A successful parity receipt means both complete JSON values were
        # equal on this page. Any extracted array/tree therefore fits both
        # channels, including when a projection itself failed its assertions.
        if page.structured is None or page.text_joined is None:
            return False, 0
        byte_count = min(byte_count, page.structured.utf8_bytes, text_source_bytes(page))
    return json_record_bound(byte_count, flattened=shape.flattened)


class TrialReceipt(Closed):
    # Independently recorded legacy metrics, not invented from Explain's page sums.
    response_tokens: Positive
    response_bytes: Positive
    structured_tokens: Count
    structured_bytes: Count
    text_tokens: Count
    valid_primary_records: Count
    projections: list[ProjectionReceipt] = Field(min_length=1, max_length=11)
    parity_failed: bool
    content_group: int = Field(ge=0, lt=50)

    @property
    def correct(self) -> bool:
        return not self.parity_failed and not any(p.failed for p in self.projections)

    def check_trial(self, row: RowShape, pages: list[Observation]) -> None:
        require(len(pages) == row.pages, "Measured trial page coverage differs.")
        require(len(self.projections) == len(row.projections), "Projection coverage differs.")
        require(
            self.valid_primary_records <= self.projections[0].records
            and (
                self.projections[0].failed
                or self.valid_primary_records == self.projections[0].records
            ),
            "Primary record receipt differs.",
        )
        require(row.parity_required or not self.parity_failed, "Unconfigured parity failure.")
        parity_matched = row.parity_required and not self.parity_failed
        if parity_matched:
            require(
                all(parity_page_possible(page) for page in pages),
                "Successful parity lacks an observed JSON channel on a page.",
            )
        for receipt, shape in zip(self.projections, row.projections, strict=True):
            feasibility = [
                projection_page_bound(page, shape, parity_matched=parity_matched) for page in pages
            ]
            bounds = [bound for _, bound in feasibility]
            require(
                receipt.records <= sum(bounds),
                "Impossible projected channel record count.",
            )
            require(
                receipt.failed or all(present for present, _ in feasibility),
                "Successful projection lacks its observed channel on a page.",
            )
            require(
                (receipt.page_counts is None) == (shape.expected_page_counts is None),
                "Page count receipt presence differs.",
            )
            if receipt.page_counts is not None:
                require(
                    len(receipt.page_counts) == row.pages
                    and sum(receipt.page_counts) == receipt.records
                    and all(
                        count <= bound
                        for count, bound in zip(receipt.page_counts, bounds, strict=True)
                    ),
                    "Inconsistent or impossible projected page record counts.",
                )
            if not receipt.failed:
                require(
                    receipt.records == shape.expected_count
                    and receipt.page_counts == shape.expected_page_counts,
                    "Successful projection receipt contradicts contract counts.",
                )
        require(
            self.response_tokens == sum(p.response.primary_tokens for p in pages)
            and self.response_bytes == sum(p.response.utf8_bytes for p in pages)
            and self.structured_tokens
            == sum(p.structured.primary_tokens for p in pages if p.structured is not None)
            and self.structured_bytes
            == sum(p.structured.utf8_bytes for p in pages if p.structured is not None)
            and self.text_tokens
            == sum(b.metric.primary_tokens for p in pages for b in p.text_blocks),
            "Per-trial metrics differ from the original measurement.",
        )


def coordinates(rows: list[RowShape], repetitions: int, warmups: int) -> Iterator[CallCoordinate]:
    for row in rows:
        for phase, trials in (("warmup", warmups), ("measured", repetitions)):
            stage: Phase = "warmup" if phase == "warmup" else "measured"
            for trial in range(1, trials + 1):
                for page in range(1, row.pages + 1):
                    yield CallCoordinate(row.scenario, row.size, stage, trial, page)


class SideFacts(Closed):
    role: Role
    primary_encoding: Encoding
    compare_encoding: Encoding | None
    planned: int = Field(ge=1, le=MAX_CALLS)
    started: int = Field(ge=1, le=MAX_CALLS)
    completed: int = Field(ge=1, le=MAX_CALLS)
    response_limit: int = Field(ge=1, le=MAX_CALL_BYTES)
    catalog: Metric
    catalog_tools: Positive
    arguments: list[Metric] = Field(min_length=1, max_length=MAX_ROWS)
    observations: list[Observation] = Field(min_length=1, max_length=MAX_CALLS)
    trials: list[Annotated[list[TrialReceipt], Field(min_length=1, max_length=50)]] = Field(
        min_length=1, max_length=MAX_ROWS
    )

    def check_side(
        self, rows: list[RowShape], repetitions: int, warmups: int, *, dual: bool
    ) -> None:
        expected = list(coordinates(rows, repetitions, warmups))
        require(
            self.planned
            == self.started
            == self.completed
            == len(expected)
            == len(self.observations)
            <= MAX_CALLS,
            "Incomplete call coverage.",
        )
        require(
            [obs.coordinate.key() for obs in self.observations] == expected,
            "Observation coordinates are incomplete, repeated, or out of order.",
        )
        require(
            0 < self.catalog.utf8_bytes <= MAX_CATALOG_BYTES
            and self.catalog.utf8_bytes
            >= 2 + 2 * self.catalog_tools + max(0, self.catalog_tools - 1),
            "Invalid catalog byte bound.",
        )
        self.catalog.check_encoding(dual)
        require(
            len(self.arguments) == len(self.trials) == len(rows),
            "Row coverage differs.",
        )
        for metric in self.arguments:
            require(2 <= metric.utf8_bytes <= MAX_CALL_BYTES, "Invalid argument byte bound.")
            metric.check_encoding(dual)
        for obs in self.observations:
            obs.check_encoding(dual)
            require(
                obs.raw.utf8_bytes <= self.response_limit,
                "Observed response exceeds its recorded limit.",
            )
        offset = 0
        for row, trials in zip(rows, self.trials, strict=True):
            require(len(trials) == repetitions, "Measured trial coverage differs.")
            # Warmups do not evaluate semantic assertions or secondary checks;
            # the ordinary primary extractor still cannot raise and complete.
            if row.projections[0].adapter != "structured_json":
                for page in self.observations[offset : offset + warmups * row.pages]:
                    check_text_adapter_can_complete(page)
            offset += warmups * row.pages
            groups: dict[int, tuple[TrialReceipt, list[tuple[object, ...]]]] = {}
            for trial in trials:
                pages = self.observations[offset : offset + row.pages]
                offset += row.pages
                trial.check_trial(row, pages)
                identity = (trial, [p.measured_identity() for p in pages])
                require(trial.content_group <= len(groups), "Invalid content group order.")
                require(
                    groups.setdefault(trial.content_group, identity) == identity,
                    "Equal content group has different measured evidence.",
                )
        require(offset == len(self.observations), "Unexpected trailing observations.")


class DecisionReceipt(Closed):
    decision: Literal["pass", "fail"]
    outcome: Outcome
    exit_code: Literal[0, 1]
    reason: Reason
    candidate_policy_passed: bool
    candidate_policy_state: State
    reduction_goal_state: State


def p50(values: list[int]) -> int:
    if not values:
        raise ValueError("Missing samples.")
    return sorted(values)[(len(values) - 1) // 2]


def decision_reason(outcome: Outcome, policy_state: State, require_reduction: bool) -> Reason:
    if outcome == "invalid":
        return "contract_failed"
    if policy_state == "failed":
        return "budget_failed"
    if require_reduction and outcome != "reduced":
        return "reduction_not_established"
    if outcome == "inconclusive":
        return "varied"
    if outcome == "mixed":
        return "mixed"
    return (
        "contract_passed_no_policy"
        if policy_state == "not_configured"
        else "contract_and_policy_passed"
    )


def policy_state(budgets: Iterator[suite.WorkloadBudget], passed: bool) -> State:
    configured = any(
        any(value is not None for value in budget.model_dump().values()) for budget in budgets
    )
    # The ordinary decision's Boolean is vacuously true without limits. It
    # remains a compatibility receipt, not a claim that a limit was checked.
    require(configured or passed, "Absent policy cannot have a budget violation.")
    return "not_configured" if not configured else "passed" if passed else "failed"


def stable(trials: list[TrialReceipt]) -> bool:
    return (
        len({t.content_group for t in trials}) == 1
        and len({(t.response_tokens, t.response_bytes, t.correct) for t in trials}) == 1
    )


def decision_row(
    shape: RowShape, a: list[TrialReceipt], b: list[TrialReceipt]
) -> tuple[DecisionFacts, list[str]]:
    at = p50([t.response_tokens for t in a])
    bt = p50([t.response_tokens for t in b])
    ac, bc = all(t.correct for t in a), all(t.correct for t in b)
    ratio = suite._exact_tokens_per_useful(bt, min(t.valid_primary_records for t in b), correct=bc)
    violations = suite._evaluate_relative_budgets(at, bt, ratio, shape.candidate_budget)
    return DecisionFacts(ac, bc, stable(a), stable(b), at, bt, not violations), violations


class Facts(Closed):
    profile: MeasurementProfile
    compare_encoding: Encoding | None
    repetitions: int = Field(ge=1, le=50)
    warmups: int = Field(ge=0, le=10)
    rows: list[RowShape] = Field(min_length=1, max_length=MAX_ROWS)
    a: SideFacts
    b: SideFacts
    require_reduction: bool
    original: DecisionReceipt

    @model_validator(mode="after")
    def check_consistency(self) -> Self:
        # A syntactically valid date is not necessarily a protocol the exact
        # installed SDK can negotiate. This registry is local static data;
        # replay neither opens a connection nor instantiates a tokenizer.
        require(
            self.profile.protocol_version
            in (*HANDSHAKE_PROTOCOL_VERSIONS, *MODERN_PROTOCOL_VERSIONS),
            "Unsupported negotiated MCP protocol version.",
        )
        require(
            canonical_json(self.profile.model_dump())
            == canonical_json(
                expected_profile(self.profile.encoding, self.profile.protocol_version).model_dump()
            ),
            "Unsupported or different measurement profile.",
        )
        require(
            max_ordinary_token_bytes(self.profile) == TOKEN_BYTES,
            "Unsupported ordinary token byte bound.",
        )
        dual = self.compare_encoding is not None
        require(
            self.compare_encoding != self.profile.encoding,
            "Comparison encoding must differ from primary.",
        )
        if self.compare_encoding is not None:
            peer_profile = self.profile.model_copy(update={"encoding": self.compare_encoding})
            require(
                max_ordinary_token_bytes(peer_profile) == TOKEN_BYTES,
                "Unsupported comparison token bound.",
            )
        require(self.a.role == "A" and self.b.role == "B", "Role order differs.")
        prior_scenario, prior_size, scenario_rows = 0, 0, 0
        scenario_shape: tuple[object, ...] | None = None
        for row in self.rows:
            require(row.scenario <= 50, "Too many scenarios.")
            shape = (
                row.pages,
                row.parity_required,
                row.candidate_budget,
                tuple((p.adapter, p.flattened, p.ordered) for p in row.projections),
            )
            if row.scenario == prior_scenario + 1:
                prior_scenario, prior_size, scenario_rows = row.scenario, 0, 0
                scenario_shape = shape
            require(shape == scenario_shape, "Scenario-wide execution or policy shape differs.")
            scenario_rows += 1
            require(scenario_rows <= 20, "Too many sizes in one scenario.")
            require(
                row.scenario == prior_scenario and row.size > prior_size,
                "Rows must be unique and in planned scenario/size order.",
            )
            prior_size = row.size
        required = 2 * sum(r.pages for r in self.rows) * (self.repetitions + self.warmups)
        require(required <= MAX_CALLS, "Planned call limit exceeded.")
        for side in (self.a, self.b):
            require(
                side.primary_encoding == self.profile.encoding
                and side.compare_encoding == self.compare_encoding,
                "Observed role encodings disagree with the profile.",
            )
            side.check_side(self.rows, self.repetitions, self.warmups, dual=dual)
        require(self.a.arguments == self.b.arguments, "Compared canonical arguments differ.")
        observations = [*self.a.observations, *self.b.observations]
        require(
            sum(p.raw.utf8_bytes for p in observations) <= MAX_RAW_BYTES
            and sum(p.content_count for p in observations) <= MAX_TOTAL_BLOCKS,
            "Cumulative diagnostic resource limit exceeded.",
        )
        require(self.original == self.reconstruct_decision(), "Original decision differs.")
        return self

    def reconstruct_decision(self) -> DecisionReceipt:
        rows = tuple(
            decision_row(shape, a, b)[0]
            for shape, a, b in zip(self.rows, self.a.trials, self.b.trials, strict=True)
        )
        outcome, exit_code = resolve_decision(rows, self.require_reduction)
        policy = all(r.policy_passed for r in rows)
        state = policy_state((shape.candidate_budget for shape in self.rows), policy)
        return DecisionReceipt(
            decision="fail" if exit_code else "pass",
            outcome=outcome,
            exit_code=1 if exit_code else 0,
            reason=decision_reason(outcome, state, self.require_reduction),
            candidate_policy_passed=policy,
            candidate_policy_state=state,
            reduction_goal_state=(
                "not_configured"
                if not self.require_reduction
                else "passed"
                if outcome == "reduced"
                else "failed"
            ),
        )
