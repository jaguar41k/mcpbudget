"""Portable, deterministic catalog snapshots. Never persist connection parameters."""

import hashlib
import json
import os
import tempfile
from dataclasses import asdict
from pathlib import Path
from typing import Annotated, Any, Literal, Self

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

from .config import Config, Count, Label
from .inspection import MAX_CATALOG_BYTES, canonical_json, measure
from .models import Catalog, InspectionError, safe_identifier
from .tokenizers import Tokenizer

SNAPSHOT_VERSION = 1
MAX_FILE_BYTES = 32 * 1024 * 1024


def _identifier(value: str) -> str:
    if not safe_identifier(value):
        raise ValueError("Invalid identifier")
    return value


Identifier = Annotated[str, AfterValidator(_identifier)]


def _digest(definition: dict[str, Any]) -> str:
    return hashlib.sha256(canonical_json(definition).encode("utf-8")).hexdigest()


class _Record(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True, allow_inf_nan=False)


class SnapshotTool(_Record):
    name: Identifier
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    tokens: Count
    bytes: int = Field(gt=0, le=MAX_CATALOG_BYTES)
    name_tokens: Count
    description_tokens: Count
    input_schema_tokens: Count
    output_schema_tokens: Count


class Snapshot(_Record):
    snapshot_version: int
    server_id: Label
    server_name: Identifier | None
    server_version: Identifier | None
    fixture_id: Label | None
    revision: Label | None
    protocol_version: Identifier
    transport: Literal["stdio", "streamable_http"]
    tokenizer: Identifier
    encoding: Identifier
    serialization: Identifier
    measurement: Identifier
    sdk_version: Identifier
    mcpbudget_version: Identifier
    max_pages: int = Field(ge=1, le=1000)
    timeout_seconds: float = Field(gt=0, le=300)
    tool_count: Count
    total_schema_tokens: Count
    total_schema_bytes: int = Field(ge=2, le=MAX_CATALOG_BYTES)
    tools: list[SnapshotTool]
    definitions: list[dict[str, Any]] | None = None

    @model_validator(mode="after")
    def check_catalog(self) -> Self:
        if self.snapshot_version != SNAPSHOT_VERSION:
            raise ValueError("Unknown format")
        names = [tool.name for tool in self.tools]
        if names != sorted(set(names)) or len(names) != self.tool_count:
            raise ValueError("Invalid tool inventory")
        size = 2 + sum(tool.bytes for tool in self.tools) + max(0, self.tool_count - 1)
        if size != self.total_schema_bytes:
            raise ValueError("Inconsistent catalog size")
        if self.definitions is not None:
            for tool, definition in zip(self.tools, self.definitions, strict=True):
                if (
                    definition.get("name") != tool.name
                    or not isinstance(definition.get("inputSchema"), dict)
                    or _digest(definition) != tool.sha256
                    or len(canonical_json(definition).encode()) != tool.bytes
                ):
                    raise ValueError("Inconsistent tool definition")
        return self

    def payload(self) -> dict[str, Any]:
        return self.model_dump(exclude={"definitions"} if self.definitions is None else set())


def capture(
    catalog: Catalog, tokenizer: Tokenizer, config: Config, *, include_definitions: bool = False
) -> Snapshot:
    report = measure(
        catalog, tokenizer, server_id=config.server_id, transport=config.server.transport
    )
    data = asdict(report)
    # The inspection report and snapshot evolve independently.
    del data["format_version"]
    ordered = sorted(catalog.tools, key=lambda tool: tool["name"])
    for row, definition in zip(data["tools"], ordered, strict=True):
        row["sha256"] = _digest(definition)
    try:
        return Snapshot(
            **data,
            snapshot_version=SNAPSHOT_VERSION,
            server_name=catalog.server_name,
            server_version=catalog.server_version,
            fixture_id=config.fixture_id,
            revision=config.revision,
            timeout_seconds=config.server.timeout_seconds,
            max_pages=config.server.max_pages,
            definitions=ordered if include_definitions else None,
        )
    except ValueError:
        raise InspectionError(
            "snapshot", "Check server identifiers and catalog consistency."
        ) from None


def _unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Duplicate JSON key")
    return obj


def _reject_json_constant(token: str) -> Any:
    raise ValueError(f"Unsupported JSON constant: {token}")


def read_snapshot(path: Path) -> Snapshot:
    try:
        with path.open("rb") as stream:
            raw = stream.read(MAX_FILE_BYTES + 1)
        if len(raw) > MAX_FILE_BYTES:
            raise InspectionError("snapshot", "Snapshot exceeds 32 MiB.")
        data = json.loads(
            raw.decode("utf-8"),
            object_pairs_hook=_unique,
            parse_constant=_reject_json_constant,
        )
        if isinstance(data, dict):
            for key, expected in (
                ("snapshot_version", SNAPSHOT_VERSION),
                ("serialization", "sdk-tool-array-v1"),
                ("measurement", "estimated_serialized_json"),
            ):
                if key in data and type(data[key]) is type(expected) and data[key] != expected:
                    raise InspectionError(
                        "incompatible",
                        f"Unsupported {key}. Expected {expected}. Regenerate the file.",
                    )
        return Snapshot.model_validate(data)
    except OSError:
        raise InspectionError(
            "snapshot", "Cannot read snapshot. Check the path and permissions."
        ) from None
    except (ValueError, RecursionError, OverflowError):
        raise InspectionError(
            "snapshot", "Invalid snapshot. Check JSON, required measurements and tool inventory."
        ) from None


def write_snapshot(path: Path, snapshot: Snapshot) -> None:
    """Replace only after the complete file has been flushed on the same filesystem."""
    raw = (canonical_json(snapshot.payload()) + "\n").encode()
    if len(raw) > MAX_FILE_BYTES:
        raise InspectionError("snapshot", "Snapshot exceeds 32 MiB.")
    try:
        stream = tempfile.NamedTemporaryFile(
            dir=path.parent, prefix=".mcpbudget-", suffix=".tmp", delete=False
        )
        temp = Path(stream.name)
        try:
            with stream:
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)
    except OSError:
        raise InspectionError(
            "snapshot", "Cannot write snapshot. Check the output directory and permissions."
        ) from None
