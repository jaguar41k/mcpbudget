"""One fixed, versioned description of the existing SDK response estimator.

No codec loading, file IO, new estimator or provider integration lives here.
"""

from __future__ import annotations

import re
from datetime import date
from importlib.metadata import PackageNotFoundError, version
from typing import Any, Final, Literal

from pydantic import BaseModel, ConfigDict, Field

from . import package_version, suite
from .inspection import canonical_json
from .models import InspectionError
from .tokenizers import Tiktoken

PROFILE_ID: Final = "verified-ab-sdk-response-v1"
# Independently enumerated ordinary vocabulary byte strings for the locked
# tiktoken 0.14.0 encodings: 199998 and 100256 entries, maximum 128 UTF-8 bytes.
# This is a fixed necessary bound of the admitted v1 method, not a loaded
# vocabulary or a new saved profile field. An unreviewed tokenizer version
# cannot silently inherit a measured byte limit.
_ORDINARY_TOKEN_BYTE_LIMITS: Final = {
    ("0.14.0", "o200k_base"): 128,
    ("0.14.0", "cl100k_base"): 128,
}
_VERSION = re.compile(r"[A-Za-z0-9._!+-]{1,80}\Z")
_PROTOCOL = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}\Z")


class MeasurementProfile(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True, allow_inf_nan=False)

    profile_version: Literal[1] = 1
    ab_method_version: Literal[1] = 1
    workload_format_version: Literal[2] = 2
    profile_id: Literal["verified-ab-sdk-response-v1"] = PROFILE_ID
    mcpbudget_version: str = Field(pattern=r"^[A-Za-z0-9._!+-]{1,80}$")
    sdk_version: str = Field(pattern=r"^[A-Za-z0-9._!+-]{1,80}$")
    mcp_types_version: str = Field(pattern=r"^[A-Za-z0-9._!+-]{1,80}$")
    pydantic_version: str = Field(pattern=r"^[A-Za-z0-9._!+-]{1,80}$")
    pydantic_core_version: str = Field(pattern=r"^[A-Za-z0-9._!+-]{1,80}$")
    tiktoken_version: str = Field(pattern=r"^[A-Za-z0-9._!+-]{1,80}$")
    tokenizer: str = Field(pattern=r"^tiktoken/[A-Za-z0-9._!+-]{1,80}$")
    encoding: Literal["o200k_base", "cl100k_base"]
    protocol_version: str = Field(pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
    observation: Literal["sdk-call-tool-result-complete"] = "sdk-call-tool-result-complete"
    sdk_dump: Literal["json-by-alias-exclude-unset"] = "json-by-alias-exclude-unset"
    serialization: Literal["sdk-call-result-no-meta-v1"] = "sdk-call-result-no-meta-v1"
    measurement: Literal["estimated_serialized_json"] = "estimated_serialized_json"
    canonicalization: Literal["sorted-keys-compact-utf8-no-ascii-escape-finite"] = (
        "sorted-keys-compact-utf8-no-ascii-escape-finite"
    )
    response_limit: Literal["before-removing-top-level-meta"] = "before-removing-top-level-meta"
    excluded_metadata: Literal["top-level-_meta-only"] = "top-level-_meta-only"
    tokenization: Literal["encode_ordinary"] = "encode_ordinary"
    primary_metric: Literal["serialized-response-tokens"] = "serialized-response-tokens"
    response_bytes: Literal["utf8"] = "utf8"
    structured_scope: Literal["separate-canonical-structured-content"] = (
        "separate-canonical-structured-content"
    )
    text_scope: Literal["sum-of-individual-text-block-tokens"] = (
        "sum-of-individual-text-block-tokens"
    )
    channels: Literal["overlapping-not-additive"] = "overlapping-not-additive"
    per_trial: Literal["sum-pages-before-aggregation"] = "sum-pages-before-aggregation"
    aggregation: Literal["independent-nearest-rank-p50-lower-even"] = (
        "independent-nearest-rank-p50-lower-even"
    )
    useful_results: Literal["minimum-valid-count-all-trials"] = "minimum-valid-count-all-trials"
    exclusions: Literal["warmup-timing-catalog-arguments-transport-provider"] = (
        "warmup-timing-catalog-arguments-transport-provider"
    )


def environment_fields(encoding: str) -> dict[str, str]:
    """Read installation metadata only; this deliberately never instantiates Tiktoken."""
    try:
        fields = {
            "mcpbudget_version": package_version(),
            "sdk_version": version("mcp"),
            "mcp_types_version": version("mcp-types"),
            "pydantic_version": version("pydantic"),
            "pydantic_core_version": version("pydantic-core"),
            "tiktoken_version": version("tiktoken"),
        }
    except (PackageNotFoundError, ValueError, OSError):
        raise InspectionError(
            "ab_profile", "Required measurement package metadata missing."
        ) from None
    if (
        any(_VERSION.fullmatch(v) is None for v in fields.values())
        or Tiktoken.name != f"tiktoken/{fields['tiktoken_version']}"
        or (fields["tiktoken_version"], encoding) not in _ORDINARY_TOKEN_BYTE_LIMITS
        or suite.SERIALIZATION_ID != "sdk-call-result-no-meta-v1"
        or suite.MEASUREMENT_ID != "estimated_serialized_json"
    ):
        raise InspectionError("ab_profile", "Unsupported measurement environment.")
    return {**fields, "tokenizer": Tiktoken.name, "encoding": encoding}


def expected_profile(encoding: str, protocol: str) -> MeasurementProfile:
    try:
        if _PROTOCOL.fullmatch(protocol) is None:
            raise ValueError
        date.fromisoformat(protocol)
    except (ValueError, TypeError):
        raise InspectionError(
            "ab_profile", "Unsupported or missing MCP protocol version."
        ) from None
    return MeasurementProfile.model_validate(
        {**environment_fields(encoding), "protocol_version": protocol}
    )


def max_ordinary_token_bytes(profile: MeasurementProfile) -> int:
    """Necessary ordinary-token byte ceiling, without opening the vocabulary."""
    try:
        return _ORDINARY_TOKEN_BYTE_LIMITS[profile.tiktoken_version, profile.encoding]
    except KeyError:
        raise InspectionError("ab_profile", "Unsupported ordinary-token byte bound.") from None


def pending_profile(encoding: str) -> dict[str, Any]:
    # Use the same frozen profile defaults but never represent a guessed protocol as observed.
    fields: dict[str, Any] = {
        k: f.default for k, f in MeasurementProfile.model_fields.items() if not f.is_required()
    }
    fields.update(environment_fields(encoding))
    fields["protocol_version"] = None
    return fields


def verify_profile(
    raw: object,
    reference: suite.WorkloadBaseline,
    candidate: suite.WorkloadBaseline,
) -> MeasurementProfile:
    """Compare a recorded protocol to both artifacts, not to an imaginary current session."""
    expected = expected_profile(reference.encoding, reference.protocol_version)
    if canonical_json(raw) != canonical_json(expected.model_dump()):
        # Canonical typed comparison also rejects bool/float aliases of integer version fields,
        # unknown/missing constants and unexpected normalization of otherwise valid model input.
        raise InspectionError("ab_profile", "Measurement profile is unsupported or incompatible.")
    for side in (reference, candidate):
        if (
            side.protocol_version != expected.protocol_version
            or side.sdk_version != expected.sdk_version
            or side.mcpbudget_version != expected.mcpbudget_version
            or side.tokenizer != expected.tokenizer
            or side.encoding != expected.encoding
            or side.benchmark_version != expected.workload_format_version
            or side.serialization != expected.serialization
            or side.measurement != expected.measurement
        ):
            raise InspectionError("ab_profile", "Recorded run disagrees with measurement profile.")
    return expected
