"""Generalized, correctness-aware MCP workload runner, baselines, and comparisons.

Executes only explicitly configured, allowlisted tools when --allow-calls is passed.
Keeps deterministic workload measurements separate from volatile monotonic timings.

Trust boundary note:
Structural validation of workload artifacts enforces schema, range, and internal
consistency invariants, but it does not cryptographically authenticate externally
supplied JSON files. Treat baseline and candidate artifacts from untrusted sources
as untrusted data. Workload JSON artifacts record configured ``canonical_arguments``
for contract verification; use synthetic, non-sensitive arguments only.
"""

from __future__ import annotations

import asyncio
import csv
import hashlib
import io
import json
import math
import os
import time
from contextlib import AsyncExitStack
from dataclasses import dataclass, field, replace
from fractions import Fraction
from importlib.metadata import version
from pathlib import Path
from typing import Annotated, Any, Generic, Literal, Self, TypeVar

import anyio
import httpx2
from anyio import CancelScope, fail_after
from mcp import Client, StdioServerParameters, stdio_client
from mcp.client import Transport
from mcp.client.streamable_http import streamable_http_client
from mcp.types import CallToolResult
from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)

from . import package_version
from ._cost_observation import (
    CallCapture,
    CallCoordinate,
    StructuredState,
    TextCapture,
    WorkloadObserver,
)
from ._io import atomic_write_bytes
from .assertions import (
    AssertionSpec,
    ExtractConfig,
    PageCounts,
    _validate_json_value,
    _values_equal,
    check_text_structured_json_equivalence,
    compose_assertions,
    evaluate_assertions,
    evaluate_cross_page,
    extract_records,
    validate_shared_projection,
)
from .config import (
    Count,
    HttpServer,
    Label,
    ServerConfig,
    StdioServer,
    TokenizerConfig,
    read_toml_file,
)
from .inspection import canonical_json
from .models import InspectionError, safe_identifier, unwrap_exception
from .snapshots import MAX_FILE_BYTES, Identifier
from .tokenizers import Tiktoken, Tokenizer, resolve_encoding
from .transports import _list_tools

BENCHMARK_VERSION = 2
SERIALIZATION_ID = "sdk-call-result-no-meta-v1"
MEASUREMENT_ID = "estimated_serialized_json"
MAX_RESPONSE_LIMIT_BYTES = 16 * 1024 * 1024

TIMING_METHOD_NOTE = (
    "Round-trip latency covers client JSON-RPC serialization, transport IPC, server processing, "
    "and SDK decoding; it is not pure server processing time. Tokenization timing also includes "
    "canonical JSON serialization, extraction, and assertion evaluation. Nearest-rank "
    "small-sample percentiles are descriptive only."
)


def _finite_nonneg_number(value: float) -> float:
    if isinstance(value, bool) or not math.isfinite(value) or value < 0:
        raise ValueError("Expected a finite nonnegative number")
    return float(value)


FiniteNonNegNumber = Annotated[float, AfterValidator(_finite_nonneg_number)]


def _safe_note(value: str) -> str:
    if not value or len(value) > 2048 or not value.isprintable():
        raise ValueError("Invalid timing note")
    return value


SafeNote = Annotated[str, AfterValidator(_safe_note)]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class WorkloadBudget(_Strict):
    max_response_tokens: Count | None = None
    max_growth_tokens: Count | None = None
    max_growth_percent: float | None = Field(default=None, ge=0)
    max_tokens_per_useful_result: float | None = Field(default=None, gt=0)

    def merged_with(self, override: WorkloadBudget | None) -> WorkloadBudget:
        if override is None:
            return self
        merged = self.model_dump()
        merged.update(override.model_dump(exclude_none=True))
        return WorkloadBudget(**merged)


class WorkloadSettings(_Strict):
    fixture_id: Label
    fixture_manifest: str | None = Field(default=None, min_length=1)
    fixture_fingerprint: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    allowed_tools: list[str] = Field(min_length=1, max_length=64)
    repetitions: int = Field(default=3, ge=1, le=50)
    warmup_runs: int = Field(default=1, ge=0, le=10)
    request_timeout_seconds: float = Field(default=15.0, gt=0, le=300)
    max_response_bytes: int = Field(default=524288, ge=1, le=MAX_RESPONSE_LIMIT_BYTES)
    max_total_calls: int | None = Field(default=None, ge=1, le=2**53 - 1)
    max_total_duration_seconds: float | None = Field(default=None, gt=0)

    @field_validator("allowed_tools")
    @classmethod
    def check_allowed_tools(cls, tools: list[str]) -> list[str]:
        if len(tools) != len(set(tools)) or not all(safe_identifier(name) for name in tools):
            raise ValueError("Invalid allowed_tools list")
        return tools


class SecondaryCheckConfig(_Strict):
    """Additional declarative extract+assert check evaluated on the same tool call response."""

    name: Label
    extract: ExtractConfig
    assertions: AssertionSpec = Field(alias="assert")


class ScenarioConfig(_Strict):
    name: Label
    tool: str = Field(min_length=1)
    sizes: list[int] = Field(min_length=1, max_length=20)
    arguments: dict[str, Any] = Field(default_factory=dict)
    size_arg: str | None = Field(default=None, min_length=1)
    pages: list[dict[str, Any]] | None = Field(default=None, min_length=1, max_length=50)
    allow_duplicate_calls: bool = False
    extract: ExtractConfig
    assertions: AssertionSpec = Field(alias="assert")
    checks: list[SecondaryCheckConfig] = Field(default_factory=list, max_length=10)
    require_text_structured_equivalence: bool = False
    budgets: WorkloadBudget | None = None

    @field_validator("sizes")
    @classmethod
    def check_sizes(cls, sizes: list[int]) -> list[int]:
        if any(isinstance(n, bool) or n < 1 or n > 2**53 - 1 for n in sizes):
            raise ValueError("Sizes must be positive integers within safe JSON bounds")
        if sizes != sorted(set(sizes)):
            raise ValueError("Sizes must be strictly increasing and distinct")
        return sizes

    @model_validator(mode="after")
    def check_secondary_checks(self) -> Self:
        _validate_json_value(self.arguments)
        _validate_json_value(self.pages)
        check_names = [check.name for check in self.checks]
        if len(check_names) != len(set(check_names)):
            raise ValueError("Duplicate secondary check name within scenario")
        return self


class WorkloadSuiteConfig(_Strict):
    version: int = Field(ge=1, le=1)
    server_id: Label = "local"
    revision: Label | None = None
    synthetic: bool = False
    server: ServerConfig
    tokenizer: TokenizerConfig = Field(default_factory=TokenizerConfig)
    workload: WorkloadSettings
    budgets: WorkloadBudget = Field(default_factory=WorkloadBudget)
    scenarios: list[ScenarioConfig] = Field(min_length=1, max_length=50)

    @model_validator(mode="after")
    def check_scenarios(self) -> Self:
        names = [scenario.name for scenario in self.scenarios]
        if len(names) != len(set(names)):
            raise ValueError("Duplicate scenario name")
        allowed = set(self.workload.allowed_tools)
        for scenario in self.scenarios:
            if scenario.tool not in allowed:
                raise ValueError("Scenario tool is not in workload.allowed_tools")
        return self


CheckRole = Literal["primary", "secondary"]


@dataclass(frozen=True, slots=True)
class PlanIssue:
    code: str
    severity: Literal["error", "warning", "info"]
    message: str
    hint: str
    scenario: str | None = None
    size: int | None = None
    check: str | None = None
    role: CheckRole | None = None


class PlanRejected(InspectionError):
    def __init__(self, issue: PlanIssue) -> None:
        super().__init__("config", issue.message)
        self.issue = issue


_Model = TypeVar("_Model", bound=BaseModel)


@dataclass(frozen=True, slots=True)
class _FrozenModel(Generic[_Model]):
    """An immutable snapshot; every materialization is owned by its consumer."""

    model: type[_Model]
    payload: str = field(repr=False)

    def thaw(self) -> _Model:
        return self.model.model_validate_json(self.payload)


def _freeze(model: _Model) -> _FrozenModel[_Model]:
    return _FrozenModel(type(model), canonical_json(model.model_dump()))


@dataclass(frozen=True, slots=True)
class PlannedSecondaryCheck:
    name: str
    extraction: _FrozenModel[ExtractConfig]
    assertion: _FrozenModel[AssertionSpec]

    @property
    def extract(self) -> ExtractConfig:
        return self.extraction.thaw()

    @property
    def assertions(self) -> AssertionSpec:
        return self.assertion.thaw()


@dataclass(frozen=True, slots=True)
class PlannedSize:
    size: int
    call_count: int
    canonical_arguments: str = field(repr=False)
    assertion: _FrozenModel[AssertionSpec]
    secondary_checks: tuple[PlannedSecondaryCheck, ...]

    @property
    def assertions(self) -> AssertionSpec:
        return self.assertion.thaw()

    def materialize_calls(self) -> tuple[dict[str, Any], ...]:
        """Return the exact ordered calls, with fresh nested dictionaries and lists."""
        decoded = json.loads(self.canonical_arguments)
        return (decoded,) if self.call_count == 1 else tuple(decoded)


@dataclass(frozen=True, slots=True)
class PlannedScenario:
    name: str
    tool: str
    sizes: tuple[int, ...]
    extraction: _FrozenModel[ExtractConfig]
    require_text_structured_equivalence: bool
    extract_fingerprint: str
    assert_fingerprint: str
    size_plans: tuple[PlannedSize, ...]
    budget: _FrozenModel[WorkloadBudget] | None

    @property
    def extract(self) -> ExtractConfig:
        return self.extraction.thaw()

    @property
    def budgets(self) -> WorkloadBudget | None:
        return self.budget.thaw() if self.budget is not None else None


@dataclass(frozen=True, slots=True)
class WorkloadExecutionPlan:
    """Single deeply immutable contract shared by live runs and offline checks."""

    benchmark_version: int
    server_id: str
    fixture_id: str
    fixture_fingerprint: str
    transport: Literal["stdio", "streamable_http"]
    encoding: str
    serialization: str
    measurement: str
    budget: _FrozenModel[WorkloadBudget]
    connection: _FrozenModel[StdioServer | HttpServer] = field(repr=False)
    tokenizer: _FrozenModel[TokenizerConfig]
    revision: str | None
    synthetic: bool
    repetitions: int
    warmup_runs: int
    request_timeout_seconds: float
    max_response_bytes: int
    max_total_calls: int | None
    max_total_duration_seconds: float | None
    allowed_tools: tuple[str, ...]
    scenarios: tuple[PlannedScenario, ...]
    issues: tuple[PlanIssue, ...]

    @property
    def pages(self) -> int:
        return sum(size.call_count for scenario in self.scenarios for size in scenario.size_plans)

    @property
    def total_calls(self) -> int:
        return self.pages * (self.repetitions + self.warmup_runs)

    @property
    def default_budget(self) -> WorkloadBudget:
        return self.budget.thaw()

    def with_default_budget(self, budget: WorkloadBudget) -> WorkloadExecutionPlan:
        """Return a new policy for the same measurement contract."""
        return replace(self, budget=_freeze(budget))


def _unique_json_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Duplicate JSON key")
    return obj


def _reject_json_constant(token: str) -> Any:
    raise ValueError(f"Unsupported JSON constant: {token}")


def _sha256_canonical(value: object) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def _substitute_placeholders(value: Any, *, size: int, page_index: int | None = None) -> Any:
    """Apply safe literal {size} and {page} substitution to strings without eval."""
    if isinstance(value, str):
        rendered = value.replace("{size}", str(size))
        if page_index is not None:
            rendered = rendered.replace("{page}", str(page_index))
        return rendered
    if isinstance(value, list):
        return [_substitute_placeholders(item, size=size, page_index=page_index) for item in value]
    if isinstance(value, dict):
        return {
            key: _substitute_placeholders(val, size=size, page_index=page_index)
            for key, val in value.items()
        }
    return value


def _has_unresolved_page(value: Any) -> bool:
    if isinstance(value, str):
        return "{page}" in value
    if isinstance(value, list):
        return any(_has_unresolved_page(child) for child in value)
    if isinstance(value, dict):
        return any(_has_unresolved_page(child) for child in value.values())
    return False


def _build_call_arguments(scenario: ScenarioConfig, size: int) -> list[dict[str, Any]]:
    base = _substitute_placeholders(scenario.arguments, size=size)
    if scenario.size_arg is not None:
        if scenario.size_arg in base or any(
            scenario.size_arg in page for page in scenario.pages or []
        ):
            raise PlanRejected(
                PlanIssue(
                    "arguments.size_arg_conflict",
                    "error",
                    f"Scenario '{scenario.name}': size_arg must not also be set in "
                    "arguments or pages.",
                    "Remove the duplicate key from arguments and page overrides.",
                    scenario.name,
                    size,
                )
            )
        base[scenario.size_arg] = size

    calls = (
        [base]
        if scenario.pages is None
        else [
            {**base, **_substitute_placeholders(overlay, size=size, page_index=index)}
            for index, overlay in enumerate(scenario.pages)
        ]
    )
    if any(_has_unresolved_page(call) for call in calls):
        raise PlanRejected(
            PlanIssue(
                "arguments.unresolved_template",
                "error",
                f"Scenario '{scenario.name}': unresolved {{page}} in effective arguments. "
                "Put the template in a page override.",
                "Only values in explicit page overrides receive a page index.",
                scenario.name,
                size,
            )
        )
    return calls


def nearest_rank_percentile(values: list[float], percentile: float) -> float:
    """Compute documented nearest-rank percentile on a non-empty list."""
    ordered = sorted(values)
    rank = max(1, min(len(ordered), math.ceil(percentile / 100.0 * len(ordered))))
    return ordered[rank - 1]


def nearest_rank_int(values: list[int], percentile: float) -> int:
    ordered = sorted(values)
    rank = max(1, min(len(ordered), math.ceil(percentile / 100.0 * len(ordered))))
    return ordered[rank - 1]


def summarize_timing(samples_ms: list[float]) -> dict[str, Any]:
    rounded = [round(sample, 3) for sample in samples_ms]
    return {
        "sample_count": len(rounded),
        "min": round(min(samples_ms), 3),
        "p50": round(nearest_rank_percentile(samples_ms, 50.0), 3),
        "p95": round(nearest_rank_percentile(samples_ms, 95.0), 3),
        "max": round(max(samples_ms), 3),
        "samples": rounded,
    }


def resolve_manifest_path(config_path: Path, settings: WorkloadSettings) -> Path | None:
    """Resolve and validate the fixture_manifest path inside the configuration directory."""
    if settings.fixture_manifest is None:
        return None
    raw_manifest_ref = settings.fixture_manifest
    if any(ch == "\0" or not ch.isprintable() for ch in raw_manifest_ref):
        raise InspectionError("config", "Invalid fixture_manifest path.")
    manifest_rel = Path(raw_manifest_ref)
    if manifest_rel.is_absolute():
        raise InspectionError(
            "config", "fixture_manifest must be a relative path inside the config directory."
        )
    try:
        config_dir = config_path.resolve().parent
        manifest_path = (config_dir / manifest_rel).resolve()
        if not manifest_path.is_relative_to(config_dir):
            raise InspectionError(
                "config", "fixture_manifest must stay within the configuration directory."
            )
    except InspectionError:
        raise
    except (OSError, RuntimeError):
        raise InspectionError("config", "Cannot resolve fixture_manifest path.") from None
    return manifest_path


def suite_input_paths(config_path: Path, config: WorkloadSuiteConfig) -> list[Path]:
    """Return all input paths referenced by a loaded workload config (including manifest)."""
    paths = [config_path]
    manifest_path = resolve_manifest_path(config_path, config.workload)
    if manifest_path is not None:
        paths.append(manifest_path)
    return paths


def _load_manifest(
    manifest_path: Path | None, settings: WorkloadSettings
) -> tuple[dict[str, Any] | None, str]:
    if manifest_path is None:
        fingerprint = settings.fixture_fingerprint or _sha256_canonical(
            {"fixture_id": settings.fixture_id, "inline": True}
        )
        return None, fingerprint
    try:
        with manifest_path.open("rb") as stream:
            raw = stream.read(MAX_FILE_BYTES + 1)
        if len(raw) > MAX_FILE_BYTES:
            raise InspectionError("config", "Fixture manifest exceeds 32 MiB.")
        parsed = json.loads(
            raw.decode("utf-8"),
            object_pairs_hook=_unique_json_pairs,
            parse_constant=_reject_json_constant,
        )
        if not isinstance(parsed, dict):
            raise ValueError("Expected JSON object")
        _validate_json_value(parsed, max_depth=72)
        computed = _sha256_canonical(parsed)
    except InspectionError:
        raise
    except (OSError, ValueError, RecursionError):
        raise InspectionError(
            "config", "Cannot load fixture_manifest. Check path and strict JSON syntax."
        ) from None
    if settings.fixture_fingerprint is not None and settings.fixture_fingerprint != computed:
        raise InspectionError(
            "config", "fixture_fingerprint does not match the canonical fixture_manifest digest."
        )
    return parsed, computed


def _resolve_manifest_entry_for_spec(
    manifest: dict[str, Any] | None, spec: AssertionSpec, size: int
) -> dict[str, Any] | None:
    key = spec.manifest_key
    if key is None:
        return None
    if manifest is None:
        raise InspectionError("config", "Scenario sets manifest_key without fixture_manifest.")
    scenarios_map = manifest.get("scenarios")
    if not isinstance(scenarios_map, dict) or key not in scenarios_map:
        raise InspectionError("config", "Scenario manifest_key not found in fixture_manifest.")
    size_map = scenarios_map[key]
    if not isinstance(size_map, dict) or str(size) not in size_map:
        raise InspectionError("config", "Requested scenario size missing from fixture_manifest.")
    entry = size_map[str(size)]
    if not isinstance(entry, dict):
        raise InspectionError("config", "Invalid manifest entry; expected a JSON object.")
    return entry


def _resolve_manifest_entry(
    manifest: dict[str, Any] | None, scenario: ScenarioConfig, size: int
) -> dict[str, Any] | None:
    return _resolve_manifest_entry_for_spec(manifest, scenario.assertions, size)


def _extract_contract(extract: ExtractConfig) -> dict[str, Any]:
    """Describe the effective extractor; do not reuse pre-fix tree evidence."""
    options = extract.model_dump(exclude={"tree_metadata_fields", "line_whitespace"})
    if extract.line_whitespace != "strip":
        options["line_whitespace"] = extract.line_whitespace
    if extract.flatten_children is not None:
        options["tree_metadata_policy"] = "no-overwrite-v1"
        options["tree_metadata_fields"] = extract.metadata_names().model_dump()
    return options


def _projection_key(extract: ExtractConfig) -> str:
    """Compare effective options without changing unrelated format 2 fingerprints."""
    options = _extract_contract(extract)
    if extract.flatten_children is None:
        options.pop("name_field")
    if extract.adapter != "text_lines":
        options.pop("ignore_blank")
    else:
        options["ignore_prefixes"] = sorted(extract.ignore_prefixes)
        if not extract.prefix_tags:
            options.pop("trailing_size")
    return canonical_json(options)


def _assert_contract(spec: AssertionSpec) -> dict[str, Any]:
    """Describe new opt-in predicates without changing historical contracts."""
    options = spec.model_dump(exclude={"expected_page_counts", "exact_records_mode"})
    if spec.exact_records_mode != "listed_fields":
        options["exact_records_mode"] = spec.exact_records_mode
    if spec.expected_page_counts is not None:
        options["expected_page_counts"] = spec.expected_page_counts
    return options


def _compose_for_plan(
    spec: AssertionSpec,
    entry: dict[str, Any] | None,
    scenario: str,
    size: int,
    name: str,
    *,
    role: CheckRole = "primary",
) -> AssertionSpec:
    try:
        return compose_assertions(spec, entry, size)
    except InspectionError as exc:
        raise PlanRejected(
            PlanIssue(
                "assertions.invalid_contract",
                "error",
                exc.message,
                "Check the inline assertions and resolved manifest constraints.",
                scenario,
                size,
                name,
                role,
            )
        ) from None


def _require_page_shape(
    spec: AssertionSpec,
    call_count: int,
    scenario: str,
    size: int,
    name: str,
    *,
    role: CheckRole = "primary",
) -> None:
    if spec.expected_page_counts is not None and len(spec.expected_page_counts) != call_count:
        raise PlanRejected(
            PlanIssue(
                "assertions.page_count_length",
                "error",
                "expected_page_counts must contain one entry per planned call, in page order.",
                "Set one count for every configured page or remove the per-page assertion.",
                scenario,
                size,
                name,
                role,
            )
        )


def _quality_issues(
    scenario: str,
    size: int,
    name: str,
    extract: ExtractConfig,
    spec: AssertionSpec,
    *,
    role: CheckRole = "primary",
) -> list[PlanIssue]:
    issues = []
    if spec.expected_count is None:
        issues.append(
            PlanIssue(
                "assertions.completeness_not_verified",
                "warning",
                "Per-record checks alone do not rule out an empty or incomplete result.",
                "Set an expected count, per-page counts, count_equals_size, exact records or IDs.",
                scenario,
                size,
                name,
                role,
            )
        )
    if extract.adapter == "text_lines" and extract.trailing_size and not extract.prefix_tags:
        issues.append(
            PlanIssue(
                "extract.trailing_size_inactive",
                "warning",
                "trailing_size has no effect without prefix_tags.",
                "Set prefix_tags or remove trailing_size.",
                scenario,
                size,
                name,
                role,
            )
        )
    if extract.adapter == "text_lines" and "line_whitespace" not in extract.model_fields_set:
        issues.append(
            PlanIssue(
                "extract.implicit_whitespace_normalization",
                "warning",
                "The default text_lines adapter trims leading and trailing whitespace.",
                "Set line_whitespace to 'strip' explicitly, or choose 'preserve'.",
                scenario,
                size,
                name,
                role,
            )
        )
    if extract.adapter != "text_lines" and (
        {"line_whitespace", "ignore_blank"} & extract.model_fields_set
    ):
        issues.append(
            PlanIssue(
                "extract.line_options_inactive",
                "warning",
                "Line whitespace or blank-line options do not affect a JSON adapter.",
                "Remove the inapplicable line-only settings.",
                scenario,
                size,
                name,
                role,
            )
        )
    if extract.flatten_children is None and extract.name_field != "name":
        issues.append(
            PlanIssue(
                "extract.name_field_inactive",
                "warning",
                "name_field has no effect unless the adapter flattens a tree.",
                "Remove name_field or configure flatten_children.",
                scenario,
                size,
                name,
                role,
            )
        )
    if spec.exact_records_mode == "full" and spec.exact_records is None:
        issues.append(
            PlanIssue(
                "assertions.exact_records_mode_inactive",
                "warning",
                "Full-field matching is configured, but no exact_records are selected.",
                "Supply inline or manifest exact_records, or remove exact_records_mode.",
                scenario,
                size,
                name,
                role,
            )
        )
    return issues


def _is_template_key(key: str) -> bool:
    return "{size}" in key or "{page}" in key


def _has_template_keys(value: Any) -> bool:
    if isinstance(value, dict):
        return any(
            _is_template_key(key) or _has_template_keys(child) for key, child in value.items()
        )
    return isinstance(value, list) and any(_has_template_keys(child) for child in value)


def blocking_plan_issues(plan: WorkloadExecutionPlan, *, strict: bool) -> tuple[PlanIssue, ...]:
    return tuple(
        issue
        for issue in plan.issues
        if issue.severity == "error" or (strict and issue.severity == "warning")
    )


def require_valid_plan(plan: WorkloadExecutionPlan, *, strict: bool = False) -> None:
    issues = blocking_plan_issues(plan, strict=strict)
    if issues:
        first = next((issue for issue in issues if issue.severity == "error"), issues[0])
        if first.severity == "warning":
            raise InspectionError(
                "strict_plan", f"Strict workload plan rejected: {first.code}. {first.hint}"
            )
        raise PlanRejected(first)


def build_workload_plan(
    config: WorkloadSuiteConfig,
    manifest: dict[str, Any] | None,
    fixture_fingerprint: str,
) -> WorkloadExecutionPlan:
    """Build the deterministic workload contract plan without starting any MCP server.

    Budgets travel with the plan but are excluded from measurement identity.
    """
    encoding = resolve_encoding(config.tokenizer)
    planned_scenarios: list[PlannedScenario] = []
    issues: list[PlanIssue] = []

    for scenario in config.scenarios:
        if (
            (scenario.size_arg is not None and _is_template_key(scenario.size_arg))
            or _has_template_keys(scenario.arguments)
            or _has_template_keys(scenario.pages)
        ):
            issues.append(
                PlanIssue(
                    "arguments.literal_template_key",
                    "warning",
                    "Argument keys are literal; supported templates are only expanded in values.",
                    "Use a template in an argument value or rename the key.",
                    scenario.name,
                )
            )
        manifest_slice = {
            str(size): _resolve_manifest_entry(manifest, scenario, size) for size in scenario.sizes
        }

        secondary_extract_payload: list[dict[str, Any]] = []
        secondary_assert_payload: list[dict[str, Any]] = []
        per_size_secondary: dict[int, list[PlannedSecondaryCheck]] = {
            size: [] for size in scenario.sizes
        }
        extraction = _freeze(scenario.extract)
        original_checks = {check.name: check.extract for check in scenario.checks}
        for check in scenario.checks:
            secondary_extraction = _freeze(check.extract)
            check_manifest_slice = {
                str(size): _resolve_manifest_entry_for_spec(manifest, check.assertions, size)
                for size in scenario.sizes
            }
            secondary_extract_payload.append(
                {"name": check.name, "extract": _extract_contract(check.extract)}
            )
            secondary_assert_payload.append(
                {
                    "name": check.name,
                    "spec": _assert_contract(check.assertions),
                    "manifest": check_manifest_slice,
                }
            )
            for size in scenario.sizes:
                per_size_secondary[size].append(
                    PlannedSecondaryCheck(
                        name=check.name,
                        extraction=secondary_extraction,
                        assertion=_freeze(
                            _compose_for_plan(
                                check.assertions,
                                check_manifest_slice[str(size)],
                                scenario.name,
                                size,
                                check.name,
                                role="secondary",
                            )
                        ),
                    )
                )

        if not scenario.checks and not scenario.require_text_structured_equivalence:
            extract_fp = _sha256_canonical(_extract_contract(scenario.extract))
            assert_fp = _sha256_canonical(
                {"spec": _assert_contract(scenario.assertions), "manifest": manifest_slice}
            )
        else:
            extract_fp = _sha256_canonical(
                {
                    "primary": _extract_contract(scenario.extract),
                    "checks": secondary_extract_payload,
                }
            )
            assert_fp = _sha256_canonical(
                {
                    "spec": _assert_contract(scenario.assertions),
                    "manifest": manifest_slice,
                    "checks": secondary_assert_payload,
                    "require_text_structured_equivalence": (
                        scenario.require_text_structured_equivalence
                    ),
                }
            )

        size_plans: list[PlannedSize] = []
        first_size_by_call_sequence: dict[str, int] = {}
        for size in scenario.sizes:
            # Materializing this identical canonical string gives the actual map and page order.
            calls = _build_call_arguments(scenario, size)
            canonical_args = canonical_json(calls[0] if len(calls) == 1 else calls)
            previous_size = first_size_by_call_sequence.setdefault(canonical_args, size)
            if previous_size != size:
                issue = PlanIssue(
                    "arguments.duplicate_call_sequence",
                    "info" if scenario.allow_duplicate_calls else "error",
                    f"Scenario '{scenario.name}': sizes {previous_size} and {size} resolve to "
                    "identical call sequences. Use distinct arguments or set "
                    "allow_duplicate_calls.",
                    "Keep allow_duplicate_calls only when the repetition is intentional.",
                    scenario.name,
                    size,
                )
                if not scenario.allow_duplicate_calls:
                    raise PlanRejected(issue)
                issues.append(issue)
            primary = _compose_for_plan(
                scenario.assertions, manifest_slice[str(size)], scenario.name, size, "primary"
            )
            _require_page_shape(primary, len(calls), scenario.name, size, "primary")
            issues.extend(
                _quality_issues(scenario.name, size, "primary", scenario.extract, primary)
            )
            projections = {_projection_key(scenario.extract): [primary]}
            for secondary in per_size_secondary[size]:
                extract, spec = original_checks[secondary.name], secondary.assertions
                _require_page_shape(
                    spec, len(calls), scenario.name, size, secondary.name, role="secondary"
                )
                issues.extend(
                    _quality_issues(
                        scenario.name, size, secondary.name, extract, spec, role="secondary"
                    )
                )
                projections.setdefault(_projection_key(extract), []).append(spec)
            for specs in projections.values():
                if len(specs) > 1:
                    validate_shared_projection(specs)
            size_plans.append(
                PlannedSize(
                    size=size,
                    call_count=len(calls),
                    canonical_arguments=canonical_args,
                    assertion=_freeze(primary),
                    secondary_checks=tuple(per_size_secondary[size]),
                )
            )

        planned_scenarios.append(
            PlannedScenario(
                name=scenario.name,
                tool=scenario.tool,
                sizes=tuple(scenario.sizes),
                extraction=extraction,
                require_text_structured_equivalence=scenario.require_text_structured_equivalence,
                extract_fingerprint=extract_fp,
                assert_fingerprint=assert_fp,
                size_plans=tuple(size_plans),
                budget=_freeze(scenario.budgets) if scenario.budgets is not None else None,
            )
        )

    pages = sum(size.call_count for scenario in planned_scenarios for size in scenario.size_plans)
    total = pages * (config.workload.repetitions + config.workload.warmup_runs)
    call_limit = config.workload.max_total_calls
    if call_limit is not None and total > call_limit:
        issues.append(
            PlanIssue(
                "workload.call_budget_exceeded",
                "error",
                f"The plan requires {total} tools/call operations; "
                f"max_total_calls is {call_limit}.",
                "Reduce the scope or explicitly raise the reviewed call budget.",
            )
        )
    elif total > 10_000:
        issues.append(
            PlanIssue(
                "workload.large_call_count",
                "warning" if call_limit is None else "info",
                f"The plan contains {total} tools/call operations, including warmups.",
                "Consider an explicit max_total_calls before running a large plan."
                if call_limit is None
                else "An explicit call budget covers this workload.",
            )
        )

    return WorkloadExecutionPlan(
        benchmark_version=BENCHMARK_VERSION,
        server_id=config.server_id,
        fixture_id=config.workload.fixture_id,
        fixture_fingerprint=fixture_fingerprint,
        transport=config.server.transport,
        encoding=encoding,
        serialization=SERIALIZATION_ID,
        measurement=MEASUREMENT_ID,
        budget=_freeze(config.budgets),
        connection=_freeze(config.server),
        tokenizer=_freeze(config.tokenizer),
        revision=config.revision,
        synthetic=config.synthetic,
        repetitions=config.workload.repetitions,
        warmup_runs=config.workload.warmup_runs,
        request_timeout_seconds=config.workload.request_timeout_seconds,
        max_response_bytes=config.workload.max_response_bytes,
        max_total_calls=call_limit,
        max_total_duration_seconds=config.workload.max_total_duration_seconds,
        allowed_tools=tuple(config.workload.allowed_tools),
        scenarios=tuple(planned_scenarios),
        issues=tuple(issues),
    )


def _read_suite_inputs(
    path: Path,
    *,
    require_regular: bool = False,
) -> tuple[WorkloadSuiteConfig, dict[str, Any] | None, str, tuple[Path, ...]]:
    if require_regular and not path.is_file():
        raise InspectionError("config", "Workload configuration must be a regular file.")
    try:
        config = WorkloadSuiteConfig.model_validate(read_toml_file(path))
    except InspectionError:
        raise
    except OSError:
        raise InspectionError(
            "config", "Cannot read the specified workload configuration."
        ) from None
    except ValidationError as exc:
        error = exc.errors(include_input=False, include_context=False)[0]
        loc = error["loc"]
        if error["type"] == "extra_forbidden":
            message = "Unknown workload configuration option. Check allowed keys."
        elif "server" in loc:
            message = "Check [server] transport, command/url, timeout_seconds, and max_pages."
        elif "workload" in loc:
            message = (
                "Check [workload] fixture_id, allowed_tools, repetitions, warmup_runs, "
                "request_timeout_seconds, max_response_bytes and optional total limits."
            )
        elif "scenarios" in loc:
            message = (
                "Check [[scenarios]] names, allowlisted tools, increasing sizes, extract, "
                "and assert blocks."
            )
        elif "budgets" in loc:
            message = "Check [budgets] nonnegative token and percentage limits."
        else:
            message = "Invalid workload TOML configuration. Check field names and types."
        raise InspectionError("config", message) from None
    except (ValueError, RecursionError):
        raise InspectionError(
            "config", "Expected valid UTF-8 TOML without duplicate keys."
        ) from None

    paths = tuple(suite_input_paths(path, config))
    if require_regular and len(paths) > 1 and not paths[1].is_file():
        raise InspectionError("config", "Fixture manifest must be a regular file.")
    manifest, fingerprint = _load_manifest(paths[1] if len(paths) > 1 else None, config.workload)
    return config, manifest, fingerprint, paths


def _compile_workload(
    config: WorkloadSuiteConfig, manifest: dict[str, Any] | None, fingerprint: str
) -> WorkloadExecutionPlan:
    try:
        return build_workload_plan(config, manifest, fingerprint)
    except (ValueError, RecursionError):
        raise InspectionError("config", "Invalid workload contract or arguments.") from None


def load_suite_config(path: Path) -> tuple[WorkloadSuiteConfig, dict[str, Any] | None, str]:
    """Compatibility loader for callers needing checked, editable input models."""
    config, manifest, fingerprint, _ = _read_suite_inputs(path)
    require_valid_plan(_compile_workload(config, manifest, fingerprint))
    return config, manifest, fingerprint


def _prepare_workload_details(
    path: Path,
    *,
    require_regular: bool = False,
) -> tuple[WorkloadExecutionPlan, tuple[Path, ...], WorkloadSuiteConfig, dict[str, Any] | None]:
    """Compile once, retaining already-read provenance for the stricter A/B boundary."""
    config, manifest, fingerprint, paths = _read_suite_inputs(path, require_regular=require_regular)
    return _compile_workload(config, manifest, fingerprint), paths, config, manifest


def prepare_workload(path: Path) -> tuple[WorkloadExecutionPlan, tuple[Path, ...]]:
    """Read local inputs and compile once; return the input paths protected from writes."""
    plan, paths, _, _ = _prepare_workload_details(path)
    return plan, paths


def _measure_call_result(
    result: CallToolResult,
    max_response_bytes: int,
    tokenizer: Tokenizer,
    extract: ExtractConfig,
) -> tuple[dict[str, int], list[dict[str, Any]], list[str]]:
    metrics, records, extract_errors, _ = _measure_call_result_with_digest(
        result, max_response_bytes, tokenizer, extract
    )
    return metrics, records, extract_errors


def _measure_call_result_with_digest(
    result: CallToolResult,
    max_response_bytes: int,
    tokenizer: Tokenizer,
    extract: ExtractConfig,
    *,
    observation: tuple[WorkloadObserver, CallCoordinate] | None = None,
) -> tuple[dict[str, int], list[dict[str, Any]], list[str], str]:
    if result.is_error or result.result_type != "complete":
        raise InspectionError("workload", "Tool call did not return a successful complete result.")
    _validate_json_value(result.structured_content)
    payload = result.model_dump(mode="json", by_alias=True, exclude_unset=True)
    # Retain exactly the pre-removal string only for the optional observer.
    # No extra SDK dump/serialization in either path.
    raw_serialized = canonical_json(payload)
    raw_bytes = len(raw_serialized.encode("utf-8"))
    if observation is None:
        raw_serialized = ""
    if raw_bytes > max_response_bytes:
        raise InspectionError("response_limit", "Tool response exceeded max_response_bytes.")
    if observation is not None:
        # The optional observer must agree with the SDK's actual serialized
        # content array as well as the SDK objects used by the legacy engine.
        # Default `type` may be absent from exclude_unset dumps. Non-text
        # entries may have an extra text field; the SDK discriminator, not
        # that field's mere presence, determines which text view is measured.
        from ._cost_model import sdk_content_required_keys

        # A structured value separately measured from the SDK object must
        # also be the value serialized in the response. Absence and explicit
        # null are distinguished from the actual dump; both map to a None SDK
        # value. Use the existing typed JSON equality (including -0.0), not
        # another serialization or tokenizer pass. A large unrelated field
        # could otherwise mask an omitted or substituted structured member.
        if not _values_equal(payload.get("structuredContent"), result.structured_content):
            raise InspectionError("ab_explain", "SDK structured observation is inconsistent.")
        dumped_blocks = payload.get("content")
        if not isinstance(dumped_blocks, list) or len(dumped_blocks) != len(result.content):
            raise InspectionError("ab_explain", "SDK content observation is inconsistent.")
        for original_block, dumped_block in zip(result.content, dumped_blocks, strict=True):
            if (
                not isinstance(dumped_block, dict)
                or not sdk_content_required_keys(type(original_block)).issubset(dumped_block)
                or ("type" in dumped_block and dumped_block["type"] != original_block.type)
                or (
                    original_block.type == "text"
                    and dumped_block.get("text") != original_block.text
                )
            ):
                raise InspectionError("ab_explain", "SDK content observation is inconsistent.")
        observation[0].reserve(observation[1], raw_bytes, len(result.content))
    top_meta = "_meta" in payload if observation is not None else False
    payload.pop("_meta", None)
    serialized = (
        raw_serialized if observation is not None and not top_meta else canonical_json(payload)
    )
    serialized_bytes = serialized.encode("utf-8")
    response_digest = hashlib.sha256(serialized_bytes).hexdigest()
    structured_bytes = 0
    structured_tokens = 0
    structured_json = None
    if result.structured_content is not None:
        structured_json = canonical_json(result.structured_content)
        structured_bytes = len(structured_json.encode("utf-8"))
        structured_tokens = tokenizer.count(structured_json)
    if observation is None:
        text_tokens = sum(
            tokenizer.count(block.text) for block in result.content if block.type == "text"
        )
    else:
        captured_text: list[TextCapture] = []
        for index, block in enumerate(result.content, 1):
            if block.type == "text":
                tokens = tokenizer.count(block.text)
                captured = TextCapture(index, block.text, tokens)
                if (captured.index, captured.text, captured.primary_tokens) != (
                    index,
                    block.text,
                    tokens,
                ):
                    raise InspectionError("ab_explain", "SDK text observation is inconsistent.")
                captured_text.append(captured)
        text_capture = tuple(captured_text)
        text_tokens = sum(block.primary_tokens for block in text_capture)
    metrics = {
        "response_bytes": len(serialized_bytes),
        "response_tokens": tokenizer.count(serialized),
        "structured_bytes": structured_bytes,
        "structured_tokens": structured_tokens,
        "text_tokens": text_tokens,
    }
    if observation is not None:
        observer, coordinate = observation
        structured_state: StructuredState = (
            "value"
            if structured_json is not None
            else "null"
            if "structuredContent" in payload
            else "absent"
        )
        capture = CallCapture(
            raw_serialized=raw_serialized,
            measured_serialized=serialized,
            structured_serialized=structured_json,
            structured_state=structured_state,
            top_meta=top_meta,
            content_present="content" in payload,
            content_count=len(result.content),
            text=text_capture,
            response_tokens=metrics["response_tokens"],
            structured_tokens=structured_tokens,
        )
        # The handoff itself is a mapping boundary. Check it while the SDK
        # values and canonical strings still exist; do not retain them beyond
        # this synchronous callback or measure them twice.
        if (
            capture.raw_serialized != raw_serialized
            or capture.measured_serialized != serialized
            or capture.structured_serialized != structured_json
            or capture.structured_state != structured_state
            or capture.top_meta != top_meta
            or capture.content_present != ("content" in payload)
            or capture.content_count != len(result.content)
            or capture.text != text_capture
            or capture.response_tokens != metrics["response_tokens"]
            or capture.structured_tokens != structured_tokens
        ):
            raise InspectionError("ab_explain", "SDK call observation is inconsistent.")
        observer.complete(coordinate, capture, tokenizer)
    records, extract_errors = extract_records(result, extract)
    return metrics, records, extract_errors, response_digest


def _exact_tokens_per_useful(
    response_tokens: int, valid_record_count: int, *, correct: bool
) -> Fraction | None:
    if not correct or valid_record_count <= 0:
        return None
    return Fraction(response_tokens, valid_record_count)


def _evaluate_absolute_budgets(
    response_tokens: int,
    exact_tokens_per_useful: Fraction | None,
    budget: WorkloadBudget,
) -> list[str]:
    violations: list[str] = []
    if budget.max_response_tokens is not None and response_tokens > budget.max_response_tokens:
        violations.append("max_response_tokens")
    if budget.max_tokens_per_useful_result is not None and (
        exact_tokens_per_useful is None
        or exact_tokens_per_useful > Fraction(str(budget.max_tokens_per_useful_result))
    ):
        violations.append("max_tokens_per_useful_result")
    return violations


def _evaluate_relative_budgets(
    base_tokens: int,
    current_tokens: int,
    exact_tokens_per_useful: Fraction | None,
    budget: WorkloadBudget,
) -> list[str]:
    violations = _evaluate_absolute_budgets(current_tokens, exact_tokens_per_useful, budget)
    delta = current_tokens - base_tokens
    if delta > 0:
        if budget.max_growth_tokens is not None and delta > budget.max_growth_tokens:
            violations.append("max_growth_tokens")
        if budget.max_growth_percent is not None and 100 * delta > base_tokens * Fraction(
            str(budget.max_growth_percent)
        ):
            violations.append("max_growth_percent")
    return violations


def _check_execution_deadline(deadline: float) -> None:
    if deadline != math.inf and anyio.current_time() >= deadline:
        raise InspectionError(
            "duration_budget", "Workload exceeded max_total_duration_seconds; no result saved."
        )


async def _run_suite_async(
    plan: WorkloadExecutionPlan,
    tokenizer: Tokenizer,
    observer: WorkloadObserver | None = None,
) -> dict[str, Any]:
    duration = plan.max_total_duration_seconds
    if duration is None:
        return await _run_with_connection(plan, tokenizer, math.inf, observer)

    # Cover startup, discovery, measured and warmup requests, processing and cleanup.
    # SDK cleanup may be cancel-shielded, so the final check also covers slow exit.
    deadline = anyio.current_time() + duration
    with CancelScope(deadline=deadline) as scope:
        result = await _run_with_connection(plan, tokenizer, deadline, observer)
        _check_execution_deadline(deadline)
    if scope.cancelled_caught:
        raise InspectionError(
            "duration_budget", "Workload exceeded max_total_duration_seconds; no result saved."
        )
    return result


async def _run_with_connection(
    plan: WorkloadExecutionPlan,
    tokenizer: Tokenizer,
    deadline: float,
    observer: WorkloadObserver | None = None,
) -> dict[str, Any]:
    server = plan.connection.thaw()
    _check_execution_deadline(deadline)
    with CancelScope(deadline=anyio.current_time() + server.timeout_seconds) as startup_scope:
        async with AsyncExitStack() as stack:
            transport: Transport
            if isinstance(server, StdioServer):
                params = StdioServerParameters(command=server.command, args=server.args)
                stderr = stack.enter_context(open(os.devnull, "w", encoding="utf-8"))  # noqa: ASYNC230
                transport = stdio_client(params, errlog=stderr)
            else:
                http = await stack.enter_async_context(
                    httpx2.AsyncClient(trust_env=False, timeout=None)
                )
                transport = streamable_http_client(
                    server.url, http_client=http, terminate_on_close=False
                )

            t_start = time.perf_counter_ns()
            async with Client(transport, cache=None) as client:
                startup_ms = (time.perf_counter_ns() - t_start) / 1_000_000.0
                # Startup completed; individual discovery and call deadlines govern from here.
                startup_scope.deadline = math.inf
                return await _run_connected_suite(
                    client, startup_ms, server, plan, tokenizer, deadline, observer
                )
    if startup_scope.cancelled_caught:
        raise InspectionError("timeout", "MCP server startup exceeded timeout_seconds.")
    raise InspectionError("workload", "Workload execution terminated unexpectedly.")


class _Trial(_Strict):
    """Bounded observation. content_group is a local equality class, never a body hash."""

    response_tokens: Count
    response_bytes: Count
    structured_tokens: Count
    structured_bytes: Count
    text_tokens: Count
    returned_record_count: Count
    valid_record_count: Count
    secondary_counts: dict[Label, Count]
    page_record_counts: PageCounts | None = Field(default=None, exclude_if=lambda v: v is None)
    secondary_page_record_counts: dict[Label, PageCounts] | None = Field(
        default=None, min_length=1, max_length=10, exclude_if=lambda v: v is None
    )
    errors: list[Identifier]
    content_group: int = Field(ge=0, lt=50)

    @model_validator(mode="after")
    def check_counts(self) -> Self:
        if not 0 < self.response_tokens <= self.response_bytes:
            raise ValueError("Invalid response size")
        if (
            self.structured_tokens > self.structured_bytes
            or bool(self.structured_tokens) != bool(self.structured_bytes)
            or self.structured_bytes + self.text_tokens >= self.response_bytes
        ):
            raise ValueError("Impossible channel metrics")
        if max([self.returned_record_count, *self.secondary_counts.values()]) > self.response_bytes:
            raise ValueError("More records than serialized bytes")
        if self.valid_record_count > self.returned_record_count or (
            not self.errors and self.valid_record_count != self.returned_record_count
        ):
            raise ValueError("Impossible trial counts")
        if self.page_record_counts is not None and (
            sum(self.page_record_counts) != self.returned_record_count
        ):
            raise ValueError("Page record counts must sum to the trial record count")
        for name, counts in (self.secondary_page_record_counts or {}).items():
            if sum(counts) != self.secondary_counts.get(name):
                raise ValueError("Secondary page record counts must sum to the check total")
        if len(set(self.errors)) != len(self.errors):
            raise ValueError("Duplicate trial errors")
        return self


def _summarize_trials(trials: list[_Trial]) -> dict[str, Any]:
    """The producer and the reader must agree on every aggregation rule."""
    groups: dict[int, _Trial] = {}
    for trial in trials:
        if (
            trial.content_group > len(groups)
            or groups.setdefault(trial.content_group, trial) != trial
        ):
            raise ValueError("Inconsistent content group")
    errors = list(dict.fromkeys(error for trial in trials for error in trial.errors))
    metrics = {
        key: nearest_rank_int([getattr(t, key) for t in trials], 50.0)
        for key in (
            "response_tokens",
            "response_bytes",
            "structured_tokens",
            "structured_bytes",
            "text_tokens",
            "returned_record_count",
        )
    }
    valid = min(t.valid_record_count for t in trials)
    tokens = [t.response_tokens for t in trials]
    stable = len({(t.response_tokens, t.response_bytes, bool(t.errors)) for t in trials}) == 1
    return {
        **metrics,
        "valid_record_count": valid,
        "tokens_per_useful_result": round(metrics["response_tokens"] / valid, 2)
        if valid and not errors
        else None,
        "size_stable_across_trials": stable,
        "content_stable_across_trials": len(groups) == 1,
        "deterministic_across_trials": stable and len(groups) == 1,
        "response_tokens_min": min(tokens),
        "response_tokens_median": metrics["response_tokens"],
        "response_tokens_max": max(tokens),
        "sample_count": len(trials),
        "correct": not errors,
        "errors": errors,
    }


async def _run_connected_suite(
    client: Client,
    startup_ms: float,
    server: StdioServer | HttpServer,
    plan: WorkloadExecutionPlan,
    tokenizer: Tokenizer,
    deadline: float,
    observer: WorkloadObserver | None = None,
) -> dict[str, Any]:
    _check_execution_deadline(deadline)
    t_disc = time.perf_counter_ns()
    with fail_after(server.timeout_seconds):
        catalog = await _list_tools(client, server.max_pages)
    discovery_ms = (time.perf_counter_ns() - t_disc) / 1_000_000.0

    for meta_value in (catalog.server_name, catalog.server_version):
        if meta_value is not None and not safe_identifier(meta_value):
            raise InspectionError("workload", "Unsafe or oversized server metadata.")

    ordered_tools = sorted(catalog.tools, key=lambda tool: tool["name"])
    by_name = {tool["name"]: tool for tool in ordered_tools}
    missing_tools = [name for name in plan.allowed_tools if name not in by_name]
    if missing_tools:
        raise InspectionError(
            "workload", "One or more allowed_tools are missing from the server catalog."
        )

    catalog_json = canonical_json(ordered_tools)
    allowed_defs: dict[str, dict[str, Any]] = {}
    for name in plan.allowed_tools:
        defn_json = canonical_json(by_name[name])
        allowed_defs[name] = {
            "tokens": tokenizer.count(defn_json),
            "bytes": len(defn_json.encode("utf-8")),
            "sha256": hashlib.sha256(defn_json.encode("utf-8")).hexdigest(),
        }

    catalog_tokens = tokenizer.count(catalog_json)
    catalog_summary = {
        "tool_count": len(ordered_tools),
        "total_schema_tokens": catalog_tokens,
        "total_schema_bytes": len(catalog_json.encode("utf-8")),
        "catalog_sha256": hashlib.sha256(catalog_json.encode("utf-8")).hexdigest(),
        "allowed_tool_definitions": allowed_defs,
    }

    if observer is not None:
        observer.catalog(catalog_json, catalog_tokens, len(ordered_tools))

    scenario_reports: list[dict[str, Any]] = []
    timing_scenarios: dict[str, dict[str, Any]] = {}
    all_passed = True

    for scenario_index, sc_plan in enumerate(plan.scenarios, 1):
        effective_budget = plan.default_budget.merged_with(sc_plan.budgets)
        extraction = sc_plan.extract
        extraction_key = _projection_key(extraction)
        size_rows: list[dict[str, Any]] = []
        timing_sizes: dict[str, Any] = {}
        previous_tokens: int | None = None

        for sz_plan in sc_plan.size_plans:
            arg_tokens = tokenizer.count(sz_plan.canonical_arguments)
            if observer is not None:
                observer.arguments(
                    scenario_index, sz_plan.size, sz_plan.canonical_arguments, arg_tokens
                )
            calls = sz_plan.materialize_calls()
            primary = sz_plan.assertions
            secondary = tuple(
                (check.name, _projection_key(adapter), adapter, check.assertions)
                for check in sz_plan.secondary_checks
                for adapter in (check.extract,)
            )

            # Unmeasured warmup runs still enforce timeout and response byte bounds.
            for trial_index in range(1, plan.warmup_runs + 1):
                for page_index, call_args in enumerate(calls, 1):
                    _check_execution_deadline(deadline)
                    if observer is not None:
                        coordinate = CallCoordinate(
                            scenario_index, sz_plan.size, "warmup", trial_index, page_index
                        )
                        observer.begin(coordinate)
                    with fail_after(plan.request_timeout_seconds):
                        warm_res = await client.session.call_tool(sc_plan.tool, call_args)
                    if observer is None:
                        _measure_call_result_with_digest(
                            warm_res, plan.max_response_bytes, tokenizer, extraction
                        )
                    else:
                        _measure_call_result_with_digest(
                            warm_res,
                            plan.max_response_bytes,
                            tokenizer,
                            extraction,
                            observation=(observer, coordinate),
                        )

            trials: list[_Trial] = []
            groups: dict[str, int] = {}
            trial_rt_ms: list[float] = []
            trial_tok_ms: list[float] = []

            for trial_index in range(1, plan.repetitions + 1):
                rt_ns = 0
                tok_ns = 0
                sum_resp_tokens = 0
                sum_resp_bytes = 0
                sum_struct_tokens = 0
                sum_struct_bytes = 0
                sum_text_tokens = 0
                call_digests: list[str] = []
                all_records: list[dict[str, Any]] = []
                page_records: list[list[dict[str, Any]]] = []
                combined_extract_errors: list[str] = []
                channel_errors: list[str] = []
                sec_page_records: dict[str, list[list[dict[str, Any]]]] = {
                    name: [] for name, _, _, _ in secondary
                }
                sec_all_records: dict[str, list[dict[str, Any]]] = {
                    name: [] for name, _, _, _ in secondary
                }
                sec_extract_errors: dict[str, list[str]] = {name: [] for name, _, _, _ in secondary}

                for page_index, call_args in enumerate(calls, 1):
                    _check_execution_deadline(deadline)
                    if observer is not None:
                        coordinate = CallCoordinate(
                            scenario_index, sz_plan.size, "measured", trial_index, page_index
                        )
                        observer.begin(coordinate)
                    t0 = time.perf_counter_ns()
                    with fail_after(plan.request_timeout_seconds):
                        call_result = await client.session.call_tool(sc_plan.tool, call_args)
                    rt_ns += time.perf_counter_ns() - t0

                    t1 = time.perf_counter_ns()
                    if observer is None:
                        metrics, records, extract_errors, digest = _measure_call_result_with_digest(
                            call_result, plan.max_response_bytes, tokenizer, extraction
                        )
                    else:
                        metrics, records, extract_errors, digest = _measure_call_result_with_digest(
                            call_result,
                            plan.max_response_bytes,
                            tokenizer,
                            extraction,
                            observation=(observer, coordinate),
                        )
                    if sc_plan.require_text_structured_equivalence:
                        channel_errors.extend(check_text_structured_json_equivalence(call_result))
                    projected = {extraction_key: (records, extract_errors)}
                    for name, adapter_key, adapter, _ in secondary:
                        if adapter_key not in projected:
                            projected[adapter_key] = extract_records(call_result, adapter)
                        chk_recs, chk_errs = projected[adapter_key]
                        sec_page_records[name].append(chk_recs)
                        sec_all_records[name].extend(chk_recs)
                        sec_extract_errors[name].extend(chk_errs)
                    tok_ns += time.perf_counter_ns() - t1

                    sum_resp_tokens += metrics["response_tokens"]
                    sum_resp_bytes += metrics["response_bytes"]
                    sum_struct_tokens += metrics["structured_tokens"]
                    sum_struct_bytes += metrics["structured_bytes"]
                    sum_text_tokens += metrics["text_tokens"]
                    call_digests.append(digest)
                    page_records.append(records)
                    all_records.extend(records)
                    combined_extract_errors.extend(extract_errors)

                t2 = time.perf_counter_ns()
                outcome = evaluate_assertions(
                    all_records,
                    primary,
                    size=sz_plan.size,
                    extract_errors=combined_extract_errors,
                )
                # Always evaluate expected_total_ids and cross_page_unique, including single-call.
                cross_errors = evaluate_cross_page(
                    page_records,
                    primary,
                )
                secondary_errors: list[str] = []
                for name, _, _, spec in secondary:
                    chk_outcome = evaluate_assertions(
                        sec_all_records[name],
                        spec,
                        size=sz_plan.size,
                        extract_errors=sec_extract_errors[name],
                    )
                    chk_cross = evaluate_cross_page(
                        sec_page_records[name],
                        spec,
                    )
                    for err in [*chk_outcome.errors, *chk_cross]:
                        secondary_errors.append(f"check:{name}:{err}")
                tok_ns += time.perf_counter_ns() - t2

                merged_errors = list(
                    dict.fromkeys(
                        [*outcome.errors, *cross_errors, *secondary_errors, *channel_errors]
                    )
                )
                digest = _sha256_canonical(call_digests)
                trials.append(
                    _Trial(
                        response_tokens=sum_resp_tokens,
                        response_bytes=sum_resp_bytes,
                        structured_tokens=sum_struct_tokens,
                        structured_bytes=sum_struct_bytes,
                        text_tokens=sum_text_tokens,
                        returned_record_count=outcome.returned_record_count,
                        valid_record_count=outcome.valid_record_count,
                        secondary_counts={
                            name: len(rows) for name, rows in sec_all_records.items()
                        },
                        page_record_counts=(
                            [len(page) for page in page_records]
                            if primary.expected_page_counts is not None
                            else None
                        ),
                        secondary_page_record_counts={
                            name: [len(page) for page in sec_page_records[name]]
                            for name, _, _, spec in secondary
                            if spec.expected_page_counts is not None
                        }
                        or None,
                        errors=merged_errors,
                        content_group=groups.setdefault(digest, len(groups)),
                    )
                )
                trial_rt_ms.append(rt_ns / 1_000_000.0)
                trial_tok_ms.append(tok_ns / 1_000_000.0)

            summary = _summarize_trials(trials)
            median_tokens = summary["response_tokens"]
            all_trials_correct = summary["correct"]
            exact_per_useful = _exact_tokens_per_useful(
                median_tokens, summary["valid_record_count"], correct=all_trials_correct
            )
            budget_violations = _evaluate_absolute_budgets(
                median_tokens, exact_per_useful, effective_budget
            )
            budget_passed = not budget_violations
            failure_reasons: list[str] = []
            if not all_trials_correct:
                failure_reasons.append("correctness")
            if not budget_passed:
                failure_reasons.append("budget")
            row_passed = not failure_reasons
            all_passed = all_passed and row_passed

            step_tokens = median_tokens - previous_tokens if previous_tokens is not None else None
            previous_tokens = median_tokens

            size_rows.append(
                {
                    "size": sz_plan.size,
                    "call_count": sz_plan.call_count,
                    "canonical_arguments": sz_plan.canonical_arguments,
                    "argument_tokens": arg_tokens,
                    **summary,
                    "trials": [trial.model_dump() for trial in trials],
                    "step_tokens": step_tokens,
                    "warmup_runs": plan.warmup_runs,
                    "budget_passed": budget_passed,
                    "budget_violations": budget_violations,
                    "failure_reasons": failure_reasons,
                    "passed": row_passed,
                }
            )
            timing_sizes[str(sz_plan.size)] = {
                "sample_count": plan.repetitions,
                "round_trip_ms": summarize_timing(trial_rt_ms),
                "tokenization_ms": summarize_timing(trial_tok_ms),
            }

        scenario_reports.append(
            {
                "name": sc_plan.name,
                "tool": sc_plan.tool,
                "sizes": list(sc_plan.sizes),
                "extract_fingerprint": sc_plan.extract_fingerprint,
                "assert_fingerprint": sc_plan.assert_fingerprint,
                "results": size_rows,
                "run_budget": effective_budget.model_dump(),
            }
        )
        timing_scenarios[sc_plan.name] = timing_sizes

    return {
        "benchmark_version": BENCHMARK_VERSION,
        "synthetic": plan.synthetic,
        "server_id": plan.server_id,
        "server_name": catalog.server_name,
        "server_version": catalog.server_version,
        "revision": plan.revision,
        "transport": plan.transport,
        "protocol_version": catalog.protocol_version,
        "sdk_version": version("mcp"),
        "mcpbudget_version": package_version(),
        "tokenizer": tokenizer.name,
        "encoding": tokenizer.encoding,
        "serialization": SERIALIZATION_ID,
        "measurement": MEASUREMENT_ID,
        "fixture_id": plan.fixture_id,
        "fixture_fingerprint": plan.fixture_fingerprint,
        "allowed_tools": list(plan.allowed_tools),
        "max_response_bytes": plan.max_response_bytes,
        "request_timeout_seconds": plan.request_timeout_seconds,
        "catalog": catalog_summary,
        "scenarios": scenario_reports,
        "passed": all_passed,
        "timing": {
            "clock": "time.perf_counter_ns",
            "percentile_method": "nearest_rank",
            "note": TIMING_METHOD_NOTE,
            "startup_ms": round(startup_ms, 3),
            "discovery_ms": round(discovery_ms, 3),
            "scenarios": timing_scenarios,
        },
    }


def run_suite(path: Path, *, allow_calls: bool, omit_timing: bool = False) -> dict[str, Any]:
    """Execute a generalized workload suite against an explicitly configured MCP server."""
    if not allow_calls:
        raise InspectionError(
            "config", "Active workload execution requires explicit --allow-calls."
        )
    plan, _ = prepare_workload(path)
    return execute_workload(plan, allow_calls=allow_calls, omit_timing=omit_timing)


def measure_suite(
    config: WorkloadSuiteConfig,
    manifest: dict[str, Any] | None,
    fingerprint: str,
    *,
    allow_calls: bool,
    omit_timing: bool,
) -> dict[str, Any]:
    """Compile and run from already-loaded mutable input models."""
    if not allow_calls:
        raise InspectionError(
            "config", "Active workload execution requires explicit --allow-calls."
        )
    plan = _compile_workload(config, manifest, fingerprint)
    return execute_workload(plan, allow_calls=allow_calls, omit_timing=omit_timing)


def execute_workload(
    plan: WorkloadExecutionPlan,
    *,
    allow_calls: bool,
    omit_timing: bool,
    observer: WorkloadObserver | None = None,
) -> dict[str, Any]:
    """Execute exactly the compiled plan, then check evidence against the same object."""
    if not allow_calls:
        raise InspectionError(
            "config", "Active workload execution requires explicit --allow-calls."
        )
    if observer is not None:
        observer.start()
    try:
        require_valid_plan(plan)
        tokenizer = Tiktoken(plan.tokenizer.thaw())
        try:
            report = asyncio.run(_run_suite_async(plan, tokenizer, observer))
            ensure_artifact_matches_plan(
                WorkloadBaseline.model_validate(report), plan, label="live"
            )
        except Exception as exc:
            exc = unwrap_exception(exc)
            if isinstance(exc, InspectionError):
                raise exc from None
            if isinstance(exc, TimeoutError):
                raise InspectionError(
                    "timeout", "Workload operation exceeded configured timeout."
                ) from None
            raise InspectionError(
                "workload", "Workload execution failed. Check server configuration and protocol."
            ) from None
        if omit_timing:
            report.pop("timing", None)
        return report
    except BaseException as exc:
        if observer is not None:
            observer.abort()
            # AnyIO task-group cleanup can wrap a KeyboardInterrupt or
            # cancellation in BaseExceptionGroup rather than ExceptionGroup.
            # Do not let a diagnostic attempt escape with a traceback or
            # an accidental successful SystemExit. Keep the old path intact.
            if isinstance(exc, BaseExceptionGroup):
                pending: list[BaseException] = [exc]
                while pending:
                    cause = pending.pop()
                    if isinstance(cause, BaseExceptionGroup):
                        pending.extend(cause.exceptions)
                    elif isinstance(cause, (KeyboardInterrupt, asyncio.CancelledError)):
                        raise KeyboardInterrupt from None
                raise InspectionError(
                    "ab_explain", "Cost observation terminated unexpectedly."
                ) from None
            if isinstance(exc, asyncio.CancelledError):
                raise KeyboardInterrupt from None
            if not isinstance(exc, (Exception, KeyboardInterrupt)):
                raise InspectionError(
                    "ab_explain", "Cost observation terminated unexpectedly."
                ) from None
        raise


class _ToolDefSummary(_Strict):
    tokens: Count
    bytes: Count
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")


class _CatalogSummary(_Strict):
    tool_count: Count
    total_schema_tokens: Count
    total_schema_bytes: Count
    catalog_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    allowed_tool_definitions: dict[str, _ToolDefSummary]


class _TimingStats(_Strict):
    sample_count: int = Field(ge=1, le=2**53 - 1)
    min: FiniteNonNegNumber
    p50: FiniteNonNegNumber
    p95: FiniteNonNegNumber
    max: FiniteNonNegNumber
    samples: list[FiniteNonNegNumber] = Field(min_length=1)

    @model_validator(mode="after")
    def check_timing_stats(self) -> Self:
        if len(self.samples) != self.sample_count:
            raise ValueError("Timing samples length must match sample_count")
        if self.model_dump() != summarize_timing(self.samples):
            raise ValueError("Timing summaries disagree with samples")
        return self


class _SizeTiming(_Strict):
    sample_count: int = Field(ge=1, le=2**53 - 1)
    round_trip_ms: _TimingStats
    tokenization_ms: _TimingStats

    @model_validator(mode="after")
    def check_sample_counts(self) -> Self:
        if (
            self.round_trip_ms.sample_count != self.sample_count
            or self.tokenization_ms.sample_count != self.sample_count
        ):
            raise ValueError("Mismatched timing sample_count")
        return self


class _TimingMetadata(_Strict):
    clock: Literal["time.perf_counter_ns"]
    percentile_method: Literal["nearest_rank"]
    note: SafeNote
    startup_ms: FiniteNonNegNumber
    discovery_ms: FiniteNonNegNumber
    scenarios: dict[Label, dict[str, _SizeTiming]]


class _SizeResult(_Strict):
    size: int = Field(ge=1, le=2**53 - 1)
    call_count: int = Field(ge=1, le=50)
    canonical_arguments: str = Field(min_length=2)
    argument_tokens: Count
    response_tokens: Count
    response_bytes: Count
    structured_tokens: Count
    structured_bytes: Count
    text_tokens: Count
    returned_record_count: Count
    valid_record_count: Count
    tokens_per_useful_result: FiniteNonNegNumber | None
    step_tokens: int | None = Field(ge=-(2**53 - 1), le=2**53 - 1)
    trials: list[_Trial] = Field(min_length=1, max_length=50)
    size_stable_across_trials: bool
    content_stable_across_trials: bool
    deterministic_across_trials: bool
    response_tokens_min: Count
    response_tokens_median: Count
    response_tokens_max: Count
    sample_count: int = Field(ge=1, le=2**53 - 1)
    warmup_runs: int = Field(ge=0, le=10)
    correct: bool
    errors: list[Identifier]
    budget_passed: bool
    budget_violations: list[Identifier]
    failure_reasons: list[Identifier]
    passed: bool

    @model_validator(mode="after")
    def check_invariants(self) -> Self:
        # Validate canonical_arguments is strict JSON matching call_count shape.
        try:
            parsed_args = json.loads(
                self.canonical_arguments,
                object_pairs_hook=_unique_json_pairs,
                parse_constant=_reject_json_constant,
            )
        except (ValueError, RecursionError):
            raise ValueError("canonical_arguments must be valid strict JSON") from None
        if self.call_count == 1:
            if not isinstance(parsed_args, dict):
                raise ValueError("Single-call canonical_arguments must be a JSON object")
        else:
            if (
                not isinstance(parsed_args, list)
                or len(parsed_args) != self.call_count
                or not all(isinstance(item, dict) for item in parsed_args)
            ):
                raise ValueError("Multi-call canonical_arguments must be an array of call objects")

        if canonical_json(parsed_args) != self.canonical_arguments:
            raise ValueError("Arguments are not canonical JSON")
        if not 0 < self.argument_tokens <= len(self.canonical_arguments.encode("utf-8")):
            raise ValueError("Impossible argument token count")
        for trial in self.trials:
            page_counts = list((trial.secondary_page_record_counts or {}).values())
            if trial.page_record_counts is not None:
                page_counts.append(trial.page_record_counts)
            if any(len(counts) != self.call_count for counts in page_counts):
                raise ValueError("Page record evidence must match the row call count")
            if (
                not 2 * self.call_count
                <= trial.response_bytes
                <= self.call_count * MAX_RESPONSE_LIMIT_BYTES
            ):
                raise ValueError("Impossible trial byte count")
        for key, value in _summarize_trials(self.trials).items():
            if getattr(self, key) != value:
                raise ValueError(f"Inconsistent trial aggregate {key}")
        if len(set(self.budget_violations)) != len(self.budget_violations) or not set(
            self.budget_violations
        ) <= {"max_response_tokens", "max_tokens_per_useful_result"}:
            raise ValueError("Unknown or duplicate absolute budget violations")
        if self.budget_passed != (len(self.budget_violations) == 0):
            raise ValueError("Inconsistent budget_passed flag and budget_violations list")
        expected_reasons: list[str] = []
        if not self.correct:
            expected_reasons.append("correctness")
        if not self.budget_passed:
            expected_reasons.append("budget")
        if self.failure_reasons != expected_reasons:
            raise ValueError("Inconsistent failure_reasons")
        if self.passed != (self.correct and self.budget_passed):
            raise ValueError("Inconsistent passed flag")

        return self


class _ScenarioReport(_Strict):
    name: Label
    tool: Identifier
    sizes: list[int] = Field(min_length=1)
    extract_fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")
    assert_fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")
    run_budget: WorkloadBudget
    results: list[_SizeResult] = Field(min_length=1, max_length=20)

    @field_validator("sizes")
    @classmethod
    def check_sizes(cls, sizes: list[int]) -> list[int]:
        if any(isinstance(n, bool) or n < 1 or n > 2**53 - 1 for n in sizes):
            raise ValueError("Sizes must be positive integers within safe JSON bounds")
        if sizes != sorted(set(sizes)):
            raise ValueError("Sizes must be strictly increasing and distinct")
        return sizes

    @model_validator(mode="after")
    def check_results_match_sizes(self) -> Self:
        result_sizes = [row.size for row in self.results]
        if result_sizes != self.sizes:
            raise ValueError("Scenario results must match configured sizes 1:1 in order")
        prev_tokens: int | None = None
        for row in self.results:
            cost = _exact_tokens_per_useful(
                row.response_tokens, row.valid_record_count, correct=row.correct
            )
            if row.budget_violations != _evaluate_absolute_budgets(
                row.response_tokens, cost, self.run_budget
            ):
                raise ValueError("Recorded budget disagrees with measurements")
            if prev_tokens is None:
                if row.step_tokens is not None:
                    raise ValueError("First result row must have null step_tokens")
            else:
                if row.step_tokens != row.response_tokens - prev_tokens:
                    raise ValueError("Inconsistent step_tokens delta")
            prev_tokens = row.response_tokens
        return self


class WorkloadBaseline(_Strict):
    benchmark_version: int = Field(ge=BENCHMARK_VERSION, le=BENCHMARK_VERSION)
    synthetic: bool
    server_id: Label
    server_name: Identifier | None = None
    server_version: Identifier | None = None
    revision: Label | None = None
    transport: Literal["stdio", "streamable_http"]
    protocol_version: Identifier
    sdk_version: Identifier
    mcpbudget_version: Identifier
    tokenizer: Identifier
    encoding: Identifier
    serialization: Identifier
    measurement: Identifier
    fixture_id: Label
    fixture_fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")
    allowed_tools: list[Identifier] = Field(min_length=1)
    max_response_bytes: int = Field(ge=1, le=MAX_RESPONSE_LIMIT_BYTES)
    request_timeout_seconds: float = Field(gt=0, le=300)
    catalog: _CatalogSummary
    scenarios: list[_ScenarioReport] = Field(min_length=1, max_length=50)
    passed: bool
    timing: _TimingMetadata | None = None

    @model_validator(mode="after")
    def check_baseline_invariants(self) -> Self:
        if len(self.allowed_tools) != len(set(self.allowed_tools)):
            raise ValueError("Duplicate entries in allowed_tools")
        names = [sc.name for sc in self.scenarios]
        if len(names) != len(set(names)):
            raise ValueError("Duplicate scenario names in workload artifact")
        methods = {(r.sample_count, r.warmup_runs) for sc in self.scenarios for r in sc.results}
        if len(methods) != 1:
            raise ValueError("Inconsistent repetitions or warmups")
        allowed_set = set(self.allowed_tools)
        defs = self.catalog.allowed_tool_definitions
        count = self.catalog.tool_count
        minimum = sum(item.bytes for item in defs.values()) + count + 1
        if (
            set(defs) != allowed_set
            or count < len(defs)
            or any(not 0 < item.tokens <= item.bytes for item in defs.values())
            or not 0 < self.catalog.total_schema_tokens <= self.catalog.total_schema_bytes
            or self.catalog.total_schema_bytes < minimum + 2 * (count - len(defs))
            or (count == len(defs) and self.catalog.total_schema_bytes != minimum)
        ):
            raise ValueError("Incomplete or inconsistent catalog")
        for sc in self.scenarios:
            for row in sc.results:
                if any(
                    t.response_bytes > row.call_count * self.max_response_bytes for t in row.trials
                ):
                    raise ValueError("Trial exceeds recorded response limit")
            if sc.tool not in allowed_set:
                raise ValueError("Scenario tool is not in allowed_tools")
        all_rows_passed = all(row.passed for sc in self.scenarios for row in sc.results)
        if self.passed != all_rows_passed:
            raise ValueError("Top-level passed flag does not match scenario results")
        if self.timing is not None:
            expected_scenarios = {sc.name: sc for sc in self.scenarios}
            if set(self.timing.scenarios.keys()) != set(expected_scenarios.keys()):
                raise ValueError("Timing scenarios do not match workload scenarios")
            for sc_name, sc_report in expected_scenarios.items():
                size_timings = self.timing.scenarios[sc_name]
                if set(size_timings.keys()) != {str(sz) for sz in sc_report.sizes}:
                    raise ValueError("Timing sizes do not match scenario sizes")
                for row in sc_report.results:
                    if size_timings[str(row.size)].sample_count != row.sample_count:
                        raise ValueError("Timing sample_count does not match result sample_count")
        return self

    def to_payload(self, *, omit_timing: bool = False) -> dict[str, Any]:
        raw = self.model_dump()
        if omit_timing or self.timing is None:
            raw.pop("timing", None)
        return raw


def _validate_workload_baseline_payload(data: Any) -> WorkloadBaseline:
    """Apply the Format 2 reader's exact pre-model constants and invariants."""
    if isinstance(data, dict):
        for key, expected in (
            ("benchmark_version", BENCHMARK_VERSION),
            ("serialization", SERIALIZATION_ID),
            ("measurement", MEASUREMENT_ID),
        ):
            if type(data.get(key)) is not type(expected) or data[key] != expected:
                raise InspectionError(
                    "incompatible",
                    f"Unsupported {key}. Expected {expected}. Regenerate the baseline.",
                )
    return WorkloadBaseline.model_validate(data)


def read_workload_baseline(path: Path) -> WorkloadBaseline:
    try:
        with path.open("rb") as stream:
            raw = stream.read(MAX_FILE_BYTES + 1)
        if len(raw) > MAX_FILE_BYTES:
            raise InspectionError("baseline", "Workload baseline exceeds 32 MiB.")
        data = json.loads(
            raw.decode("utf-8"),
            object_pairs_hook=_unique_json_pairs,
            parse_constant=_reject_json_constant,
        )
        return _validate_workload_baseline_payload(data)
    except InspectionError:
        raise
    except OSError:
        raise InspectionError(
            "baseline", "Cannot read workload baseline. Check path and permissions."
        ) from None
    except (ValueError, RecursionError, OverflowError):
        raise InspectionError(
            "baseline", "Invalid workload baseline JSON. Check schema, invariants, and types."
        ) from None


def write_workload_baseline(
    path: Path, report: dict[str, Any], *, omit_timing: bool = False
) -> None:
    payload = {key: val for key, val in report.items() if not (omit_timing and key == "timing")}
    raw = (canonical_json(payload) + "\n").encode("utf-8")
    if len(raw) > MAX_FILE_BYTES:
        raise InspectionError("baseline", "Workload baseline exceeds 32 MiB.")
    atomic_write_bytes(
        path,
        raw,
        error_code="baseline",
        error_message="Cannot write workload baseline. Check directory and permissions.",
    )


def _trial_projections(
    scenario: PlannedScenario, size: PlannedSize
) -> tuple[tuple[str | None, str, str, AssertionSpec], ...]:
    configured = [
        (None, scenario.extract, size.assertions),
        *((check.name, check.extract, check.assertions) for check in size.secondary_checks),
    ]
    return tuple(
        (name, extract.adapter, _projection_key(extract), spec)
        for name, extract, spec in configured
    )


def _verify_trial_evidence(
    trial: _Trial,
    scenario: PlannedScenario,
    size: PlannedSize,
    projections: tuple[tuple[str | None, str, str, AssertionSpec], ...] | None = None,
) -> None:
    """Check observable implications without replaying predicates on absent records."""
    if projections is None:
        projections = _trial_projections(scenario, size)
    if set(trial.secondary_counts) != {check.name for check in size.secondary_checks}:
        raise InspectionError("baseline", "Missing or extra secondary checks.")
    observed_counts: dict[str, int] = {}
    observed_pages: dict[str, list[int]] = {}
    for name, _, projection, spec in projections:
        prefix = "" if name is None else f"check:{name}:"
        count = trial.returned_record_count if name is None else trial.secondary_counts[name]
        if observed_counts.setdefault(projection, count) != count:
            raise InspectionError("baseline", "Identical extractors returned inconsistent counts.")
        mismatch = spec.expected_count is not None and count != spec.expected_count
        if mismatch != (prefix + "count" in trial.errors):
            raise InspectionError("baseline", "Trial contradicts required record count.")
        pages = (
            trial.page_record_counts
            if name is None
            else (trial.secondary_page_record_counts or {}).get(name)
        )
        expected_pages = spec.expected_page_counts
        if (expected_pages is None) != (pages is None):
            raise InspectionError(
                "baseline", "Missing or unexpected per-page record evidence. Regenerate results."
            )
        if pages is not None and observed_pages.setdefault(projection, pages) != pages:
            raise InspectionError("baseline", "Identical extractors returned inconsistent pages.")
        if (expected_pages != pages) != (prefix + "page_counts" in trial.errors):
            raise InspectionError("baseline", "Trial contradicts required page counts.")
        if trial.errors:
            continue
        if (
            count > 1
            and (spec.unique_ids or spec.cross_page_unique)
            and spec.id_field in (spec.expected_values or {})
        ):
            raise InspectionError("baseline", "Duplicate fixed identifier in a successful trial.")
    if trial.errors:
        return

    # Successful extraction/equality is checked for each live call, before aggregation.
    # An offline v2 trial persists totals, not the original bodies or per-call sizes.
    # Enforce observable lower bounds without treating one-byte JSON numbers as missing.
    adapters = {adapter for _, adapter, _, _ in projections}
    require_array = "structured_json" in adapters
    require_structured = scenario.require_text_structured_equivalence or require_array
    require_text = scenario.require_text_structured_equivalence or "text_json" in adapters
    minimum_structured_bytes = (2 if require_array else 1) * size.call_count
    if (
        require_structured
        and (
            trial.structured_tokens < size.call_count
            or trial.structured_bytes < minimum_structured_bytes
        )
    ) or (require_text and trial.text_tokens < size.call_count):
        raise InspectionError("baseline", "Required channel metrics missing.")


def ensure_artifact_matches_plan(
    artifact: WorkloadBaseline,
    plan: WorkloadExecutionPlan,
    *,
    label: str,
) -> None:
    """Verify a saved workload artifact matches the current configuration contract exactly."""
    for key in (
        "benchmark_version",
        "server_id",
        "fixture_id",
        "fixture_fingerprint",
        "transport",
        "encoding",
        "serialization",
        "measurement",
    ):
        if getattr(artifact, key) != getattr(plan, key):
            raise InspectionError(
                "incompatible",
                f"Workload {label} does not match current configuration in {key}. "
                "Regenerate measurements instead of reusing stale artifacts.",
            )

    first = artifact.scenarios[0].results[0]
    if artifact.tokenizer != Tiktoken.name:
        raise InspectionError("incompatible", "Workload tokenizer version differs.")
    if set(artifact.allowed_tools) != set(plan.allowed_tools) or (
        first.sample_count,
        first.warmup_runs,
    ) != (plan.repetitions, plan.warmup_runs):
        raise InspectionError("incompatible", "Workload allowlist, repetitions or warmups changed.")
    if len(artifact.scenarios) != len(plan.scenarios):
        raise InspectionError(
            "incompatible",
            f"Workload {label} scenario count differs from current configuration. "
            "Regenerate measurements instead of reusing stale artifacts.",
        )

    for art_sc, plan_sc in zip(artifact.scenarios, plan.scenarios, strict=True):
        if art_sc.name != plan_sc.name:
            raise InspectionError(
                "incompatible",
                f"Workload {label} scenario '{art_sc.name}' does not match configured "
                f"scenario '{plan_sc.name}'. Regenerate measurements.",
            )
        if art_sc.tool != plan_sc.tool:
            raise InspectionError(
                "incompatible",
                f"Workload {label} scenario '{plan_sc.name}' tool differs from current "
                "configuration. Regenerate measurements.",
            )
        if tuple(art_sc.sizes) != plan_sc.sizes:
            raise InspectionError(
                "incompatible",
                f"Workload {label} scenario '{plan_sc.name}' sizes differ from current "
                "configuration. Regenerate measurements.",
            )
        if art_sc.extract_fingerprint != plan_sc.extract_fingerprint:
            raise InspectionError(
                "incompatible",
                f"Workload {label} scenario '{plan_sc.name}' extraction contract differs from "
                "current configuration. Regenerate measurements.",
            )
        if art_sc.assert_fingerprint != plan_sc.assert_fingerprint:
            raise InspectionError(
                "incompatible",
                f"Workload {label} scenario '{plan_sc.name}' assertion contract differs from "
                "current configuration. Regenerate measurements.",
            )
        if len(art_sc.results) != len(plan_sc.size_plans):
            raise InspectionError(
                "incompatible",
                f"Workload {label} scenario '{plan_sc.name}' result count does not match "
                "configured sizes. Regenerate measurements.",
            )
        for art_row, plan_sz in zip(art_sc.results, plan_sc.size_plans, strict=True):
            if art_row.size != plan_sz.size:
                raise InspectionError(
                    "incompatible",
                    f"Workload {label} scenario '{plan_sc.name}' size {art_row.size} does not "
                    f"match configured size {plan_sz.size}. Regenerate measurements.",
                )
            if art_row.call_count != plan_sz.call_count:
                raise InspectionError(
                    "incompatible",
                    f"Workload {label} scenario '{plan_sc.name}' size {plan_sz.size} pagination "
                    "call_count differs from current configuration. Regenerate measurements.",
                )
            if art_row.canonical_arguments != plan_sz.canonical_arguments:
                raise InspectionError(
                    "incompatible",
                    f"Workload {label} scenario '{plan_sc.name}' size {plan_sz.size} call "
                    "arguments differ from current configuration. Regenerate measurements.",
                )
            projections = _trial_projections(plan_sc, plan_sz)
            for trial in art_row.trials:
                _verify_trial_evidence(trial, plan_sc, plan_sz, projections)


def ensure_workloads_compatible(baseline: WorkloadBaseline, current: WorkloadBaseline) -> None:
    """Reject incompatible workload comparisons while allowing server revisions to differ."""
    for key in (
        "benchmark_version",
        "server_id",
        "fixture_id",
        "fixture_fingerprint",
        "transport",
        "tokenizer",
        "encoding",
        "serialization",
        "measurement",
    ):
        if getattr(baseline, key) != getattr(current, key):
            raise InspectionError(
                "incompatible",
                f"Workload baselines differ in {key}. Regenerate with matching settings.",
            )
    if set(baseline.allowed_tools) != set(current.allowed_tools):
        raise InspectionError("incompatible", "Workload allowlists differ.")
    if baseline.server_name and current.server_name and baseline.server_name != current.server_name:
        raise InspectionError("incompatible", "Workload baselines identify different server names.")
    if len(baseline.scenarios) != len(current.scenarios):
        raise InspectionError("incompatible", "Workload baselines define different scenario sets.")
    for base_sc, cur_sc in zip(baseline.scenarios, current.scenarios, strict=True):
        if (
            base_sc.name != cur_sc.name
            or base_sc.tool != cur_sc.tool
            or base_sc.sizes != cur_sc.sizes
            or base_sc.extract_fingerprint != cur_sc.extract_fingerprint
            or base_sc.assert_fingerprint != cur_sc.assert_fingerprint
        ):
            raise InspectionError(
                "incompatible",
                f"Scenario '{base_sc.name}' differs in tool, sizes, extract, or assertions.",
            )
        if len(base_sc.results) != len(cur_sc.results):
            raise InspectionError(
                "incompatible",
                f"Scenario '{base_sc.name}' has mismatched result row counts.",
            )
        for base_row, cur_row in zip(base_sc.results, cur_sc.results, strict=True):
            if (
                base_row.sample_count != cur_row.sample_count
                or base_row.warmup_runs != cur_row.warmup_runs
                or base_row.argument_tokens != cur_row.argument_tokens
                or base_row.size != cur_row.size
                or base_row.call_count != cur_row.call_count
                or base_row.canonical_arguments != cur_row.canonical_arguments
            ):
                raise InspectionError(
                    "incompatible",
                    f"Scenario '{base_sc.name}' size {base_row.size} has different arguments.",
                )


def _method(artifact: WorkloadBaseline) -> dict[str, Any]:
    row = artifact.scenarios[0].results[0]
    return {
        "repetitions": row.sample_count,
        "warmup_runs": row.warmup_runs,
        "max_response_bytes": artifact.max_response_bytes,
        "request_timeout_seconds": artifact.request_timeout_seconds,
        "sdk_version": artifact.sdk_version,
        "protocol_version": artifact.protocol_version,
        "mcpbudget_version": artifact.mcpbudget_version,
    }


def compare_workloads(
    baseline: WorkloadBaseline,
    current: WorkloadBaseline,
    *,
    enforce_budgets: bool = False,
    plan: WorkloadExecutionPlan | None = None,
) -> dict[str, Any]:
    """Compare two compatible workload runs across revisions, ignoring volatile timing."""
    if enforce_budgets:
        if plan is None:
            raise InspectionError("config", "Workload check requires the active contract plan.")
        ensure_artifact_matches_plan(baseline, plan, label="baseline")
        ensure_artifact_matches_plan(current, plan, label="current")
    ensure_workloads_compatible(baseline, current)
    base_budget = plan.default_budget if plan else WorkloadBudget()
    per_scenario = {sc.name: sc.budgets for sc in plan.scenarios} if plan else {}

    catalog_delta = current.catalog.total_schema_tokens - baseline.catalog.total_schema_tokens
    catalog_percent = (
        round(catalog_delta * 100.0 / baseline.catalog.total_schema_tokens, 2)
        if baseline.catalog.total_schema_tokens
        else None
    )

    compared_scenarios: list[dict[str, Any]] = []
    all_passed = True

    for base_sc, cur_sc in zip(baseline.scenarios, current.scenarios, strict=True):
        eff_budget = base_budget.merged_with(per_scenario.get(base_sc.name))
        rows: list[dict[str, Any]] = []
        for base_row, cur_row in zip(base_sc.results, cur_sc.results, strict=True):
            delta_tokens = cur_row.response_tokens - base_row.response_tokens
            delta_percent = (
                round(delta_tokens * 100.0 / base_row.response_tokens, 2)
                if base_row.response_tokens
                else None
            )
            delta_bytes = cur_row.response_bytes - base_row.response_bytes
            delta_per_useful = (
                round(cur_row.tokens_per_useful_result - base_row.tokens_per_useful_result, 2)
                if cur_row.tokens_per_useful_result is not None
                and base_row.tokens_per_useful_result is not None
                else None
            )
            exact_per_useful = _exact_tokens_per_useful(
                cur_row.response_tokens, cur_row.valid_record_count, correct=cur_row.correct
            )
            budget_violations = (
                _evaluate_relative_budgets(
                    base_row.response_tokens,
                    cur_row.response_tokens,
                    exact_per_useful,
                    eff_budget,
                )
                if enforce_budgets
                else []
            )
            budget_passed = not budget_violations
            failure_reasons: list[str] = []
            if not base_row.correct:
                failure_reasons.append("baseline_correctness")
            if not cur_row.correct:
                failure_reasons.append("correctness")
            if enforce_budgets and not budget_passed:
                failure_reasons.append("budget")
            row_passed = not failure_reasons
            if enforce_budgets:
                all_passed = all_passed and row_passed
            rows.append(
                {
                    "size": cur_row.size,
                    "baseline_tokens": base_row.response_tokens,
                    "current_tokens": cur_row.response_tokens,
                    "delta_tokens": delta_tokens,
                    "delta_percent": delta_percent,
                    "baseline_bytes": base_row.response_bytes,
                    "current_bytes": cur_row.response_bytes,
                    "delta_bytes": delta_bytes,
                    "baseline_tokens_per_useful_result": base_row.tokens_per_useful_result,
                    "current_tokens_per_useful_result": cur_row.tokens_per_useful_result,
                    "delta_tokens_per_useful_result": delta_per_useful,
                    "baseline_correct": base_row.correct,
                    "baseline_errors": list(base_row.errors),
                    "current_correct": cur_row.correct,
                    "valid_record_count": cur_row.valid_record_count,
                    "returned_record_count": cur_row.returned_record_count,
                    "errors": list(cur_row.errors),
                    "budget_passed": budget_passed if enforce_budgets else None,
                    "budget_violations": budget_violations,
                    "failure_reasons": failure_reasons,
                    "passed": row_passed if enforce_budgets else None,
                }
            )
        compared_scenarios.append(
            {
                "name": base_sc.name,
                "tool": base_sc.tool,
                "results": rows,
            }
        )

    return {
        "benchmark_version": BENCHMARK_VERSION,
        "server_id": baseline.server_id,
        "fixture_id": baseline.fixture_id,
        "fixture_fingerprint": baseline.fixture_fingerprint,
        "encoding": baseline.encoding,
        "baseline_method": _method(baseline),
        "current_method": _method(current),
        "baseline_revision": baseline.revision or baseline.server_version,
        "current_revision": current.revision or current.server_version,
        "baseline_server_version": baseline.server_version,
        "current_server_version": current.server_version,
        "baseline_synthetic": baseline.synthetic,
        "current_synthetic": current.synthetic,
        "catalog": {
            "baseline_tokens": baseline.catalog.total_schema_tokens,
            "current_tokens": current.catalog.total_schema_tokens,
            "delta_tokens": catalog_delta,
            "delta_percent": catalog_percent,
            "identical": baseline.catalog.catalog_sha256 == current.catalog.catalog_sha256,
        },
        "scenarios": compared_scenarios,
        "passed": all_passed if enforce_budgets else None,
    }


def render_suite_run(report: dict[str, Any]) -> str:
    label = "synthetic" if report.get("synthetic") else "measured"
    lines = [
        f"MCPBudget workload ({label}) | {report['server_id']} | "
        f"fixture={report['fixture_id']} | {report['encoding']} estimated tokens",
        f"Catalog: {report['catalog']['tool_count']} tools, "
        f"{report['catalog']['total_schema_tokens']} estimated tokens "
        f"({report['catalog']['total_schema_bytes']} bytes)",
        "Run evaluates correctness and absolute caps only. Use check for growth limits.",
        "Scenario                 Tool                      Size  Rows   Bytes"
        "  Tokens  Per row  Check",
    ]
    for scenario in report["scenarios"]:
        for row in scenario["results"]:
            if row["passed"]:
                status = "pass"
            else:
                parts: list[str] = []
                if row["errors"]:
                    parts.append(", ".join(row["errors"]))
                if row["budget_violations"]:
                    parts.append(", ".join(row["budget_violations"]))
                status = "FAIL " + ("; ".join(parts) or "failed")
            per_row = row["tokens_per_useful_result"]
            lines.append(
                f"{scenario['name'][:24]:24} {scenario['tool'][:25]:25} "
                f"{row['size']:>4} {row['valid_record_count']:>5} "
                f"{row['response_bytes']:>7} {row['response_tokens']:>7} "
                f"{per_row if per_row is not None else '-':>8}  {status}"
            )
    return "\n".join(lines)


def render_suite_comparison(report: dict[str, Any], *, checking: bool) -> str:
    lines = [
        f"MCPBudget workload diff | {report['server_id']} | "
        f"fixture={report['fixture_id']} | {report['encoding']} estimated tokens",
        f"Revisions: {report['baseline_revision'] or '-'} -> {report['current_revision'] or '-'} | "
        f"Catalog: {report['catalog']['baseline_tokens']} -> {report['catalog']['current_tokens']} "
        f"({report['catalog']['delta_tokens']:+d})",
        f"Baseline method {report['baseline_method']}",
        f"Current method {report['current_method']}",
        "Scenario                 Size  BaseTok  CurTok    Delta    Change  PerRow  Status",
    ]
    for scenario in report["scenarios"]:
        for row in scenario["results"]:
            pct = (
                f"{row['delta_percent']:>+7.2f}%" if row["delta_percent"] is not None else "    n/a"
            )
            per_row = row["current_tokens_per_useful_result"]
            if not checking:
                status = (
                    "unassessed"
                    if row["baseline_correct"] and row["current_correct"]
                    else "incorrect"
                )
            elif row["passed"]:
                status = "pass"
            else:
                parts = []
                if row["baseline_errors"]:
                    parts.append("baseline:" + ",".join(row["baseline_errors"]))
                if row["errors"]:
                    parts.append("correctness:" + ",".join(row["errors"]))
                if row["budget_violations"]:
                    parts.append("budget:" + ",".join(row["budget_violations"]))
                status = "FAIL " + "; ".join(parts)
            lines.append(
                f"{scenario['name'][:24]:24} {row['size']:>4} "
                f"{row['baseline_tokens']:>8} {row['current_tokens']:>7} "
                f"{row['delta_tokens']:>+8d} {pct} "
                f"{per_row if per_row is not None else '-':>7}  {status}"
            )
    if checking:
        lines.append(
            "PASS  All workload correctness and budget policies satisfied."
            if report["passed"]
            else "FAIL  Workload regression detected."
        )
    return "\n".join(lines)


SUITE_CSV_COLUMNS = (
    "synthetic",
    "server_id",
    "server_version",
    "revision",
    "fixture_id",
    "fixture_fingerprint",
    "encoding",
    "catalog_tokens",
    "scenario",
    "tool",
    "size",
    "call_count",
    "argument_tokens",
    "response_bytes",
    "response_tokens",
    "structured_bytes",
    "structured_tokens",
    "text_tokens",
    "returned_record_count",
    "valid_record_count",
    "tokens_per_useful_result",
    "step_tokens",
    "sample_count",
    "deterministic_across_trials",
    "round_trip_p50_ms",
    "round_trip_p95_ms",
    "tokenization_p50_ms",
    "correct",
    "budget_passed",
    "passed",
    "failure_reasons",
    "errors",
    "budget_violations",
)

_CSV_FORMULA_PREFIXES = ("=", "+", "-", "@")


def _safe_csv_text(value: str) -> str:
    """Neutralize spreadsheet formula prefixes (including leading-whitespace variants)."""
    if not value:
        return value
    stripped = value.lstrip(" \t\r\n")
    if value[0] in ("\t", "\r", "\n") or (stripped and stripped[0] in _CSV_FORMULA_PREFIXES):
        return f"'{value}"
    return value


def _validated_csv_timing(mapping: Any, key: str) -> float | str:
    if not isinstance(mapping, dict) or key not in mapping:
        return ""
    value = mapping[key]
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise InspectionError("baseline", "Malformed non-numeric timing metric in workload report.")
    if value < 0:
        raise InspectionError("baseline", "Negative timing metric in workload report.")
    return float(value)


def render_suite_csv(report: dict[str, Any]) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(SUITE_CSV_COLUMNS)
    raw_timing = report.get("timing")
    if raw_timing is not None and not isinstance(raw_timing, dict):
        raise InspectionError("baseline", "Malformed timing metadata in workload report.")
    timing_scenarios = (raw_timing or {}).get("scenarios", {})
    if not isinstance(timing_scenarios, dict):
        raise InspectionError("baseline", "Malformed timing scenarios metadata in workload report.")
    for scenario in report["scenarios"]:
        sc_timings = timing_scenarios.get(scenario["name"], {})
        if not isinstance(sc_timings, dict):
            raise InspectionError("baseline", "Malformed timing scenario entry in workload report.")
        for row in scenario["results"]:
            size_timing = sc_timings.get(str(row["size"]), {})
            if not isinstance(size_timing, dict):
                raise InspectionError("baseline", "Malformed timing size entry in workload report.")
            rt = size_timing.get("round_trip_ms")
            tok = size_timing.get("tokenization_ms")
            if rt is not None and not isinstance(rt, dict):
                raise InspectionError("baseline", "Malformed round_trip_ms entry in workload.")
            if tok is not None and not isinstance(tok, dict):
                raise InspectionError("baseline", "Malformed tokenization_ms entry in workload.")
            writer.writerow(
                [
                    "true" if report.get("synthetic") else "false",
                    _safe_csv_text(str(report["server_id"])),
                    _safe_csv_text(str(report.get("server_version") or "")),
                    _safe_csv_text(str(report.get("revision") or "")),
                    _safe_csv_text(str(report["fixture_id"])),
                    _safe_csv_text(str(report["fixture_fingerprint"])),
                    _safe_csv_text(str(report["encoding"])),
                    report["catalog"]["total_schema_tokens"],
                    _safe_csv_text(str(scenario["name"])),
                    _safe_csv_text(str(scenario["tool"])),
                    row["size"],
                    row["call_count"],
                    row["argument_tokens"],
                    row["response_bytes"],
                    row["response_tokens"],
                    row["structured_bytes"],
                    row["structured_tokens"],
                    row["text_tokens"],
                    row["returned_record_count"],
                    row["valid_record_count"],
                    ""
                    if row["tokens_per_useful_result"] is None
                    else row["tokens_per_useful_result"],
                    "" if row["step_tokens"] is None else row["step_tokens"],
                    row["sample_count"],
                    "true" if row["deterministic_across_trials"] else "false",
                    _validated_csv_timing(rt, "p50"),
                    _validated_csv_timing(rt, "p95"),
                    _validated_csv_timing(tok, "p50"),
                    "true" if row["correct"] else "false",
                    "true" if row["budget_passed"] else "false",
                    "true" if row["passed"] else "false",
                    _safe_csv_text(";".join(row["failure_reasons"])),
                    _safe_csv_text(";".join(row["errors"])),
                    _safe_csv_text(";".join(row["budget_violations"])),
                ]
            )
    return buffer.getvalue()


def write_suite_csv(path: Path, report: dict[str, Any]) -> None:
    raw = render_suite_csv(report).encode("utf-8")
    atomic_write_bytes(
        path,
        raw,
        error_code="workload",
        error_message="Cannot write workload CSV. Check directory and permissions.",
    )
