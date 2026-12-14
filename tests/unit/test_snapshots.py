import json
from pathlib import Path
from typing import Any

import pytest

from mcpbudget.config import Config, StdioServer
from mcpbudget.models import Catalog, InspectionError
from mcpbudget.regression import compare
from mcpbudget.snapshots import Snapshot, capture, read_snapshot, write_snapshot
from mcpbudget.tokenizers import Tiktoken

SETTINGS = Config(
    version=1,
    server_id="example",
    fixture_id="items-v1",
    revision="1234",
    server=StdioServer(transport="stdio", command="PRIVATE", args=["PRIVATE"]),
)


def example(*, full: bool = False, reverse: bool = False) -> Snapshot:
    tools: list[dict[str, Any]] = [
        {"name": "a", "inputSchema": {"type": "object"}, "description": "PRIVATE"},
        {"name": "b", "inputSchema": {"type": "object"}, "outputSchema": {"type": "object"}},
    ]
    if reverse:
        tools = [dict(reversed(tool.items())) for tool in reversed(tools)]
    return capture(
        Catalog("2026-07-28", tools, "example", "1.0"),
        Tiktoken(SETTINGS.tokenizer),
        SETTINGS,
        include_definitions=full,
    )


def test_order_independent_snapshot_with_opt_in_definitions(tmp_path: Path) -> None:
    target = tmp_path / "snapshot.json"
    redacted = example()
    write_snapshot(target, redacted)
    raw = target.read_bytes()
    assert b"PRIVATE" not in raw and b"definitions" not in raw
    assert b"timestamp" not in raw and read_snapshot(target) == redacted
    write_snapshot(target, example(reverse=True))
    assert target.read_bytes() == raw
    complete = example(full=True)
    write_snapshot(target, complete)
    assert read_snapshot(target) == complete
    assert target.read_bytes().count(b"PRIVATE") == 1
    assert all(t.status == "unchanged" for t in compare(redacted, complete).tools)
    data = complete.payload()
    data["definitions"][0]["description"] = "changed"
    target.write_text(json.dumps(data))
    with pytest.raises(InspectionError, match="Invalid snapshot"):
        read_snapshot(target)


@pytest.mark.parametrize("operation", ["replace", "fsync"])
def test_failed_atomic_write_leaves_original_and_no_tempfile(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, operation: str
) -> None:
    path = tmp_path / "baseline.json"
    path.write_bytes(b"original")
    snapshot = example()

    def fail(*args: object) -> None:
        raise OSError("PRIVATE")

    monkeypatch.setattr(f"mcpbudget.snapshots.os.{operation}", fail)
    with pytest.raises(InspectionError) as error:
        write_snapshot(path, snapshot)
    assert "PRIVATE" not in str(error.value)
    assert path.read_bytes() == b"original"
    assert list(tmp_path.iterdir()) == [path]


@pytest.mark.parametrize(
    ("key", "invalid"),
    [
        ("snapshot_version", 2),
        ("snapshot_version", True),
        ("total_schema_tokens", -1),
        ("total_schema_tokens", 0.1),
        ("tool_count", 1),
        ("total_schema_bytes", 100),
        ("timeout_seconds", float("inf")),
        ("serialization", "unknown"),
        ("measurement", "provider"),
        ("unexpected", "PRIVATE"),
    ],
)
def test_malformed_snapshot_fails_closed(tmp_path: Path, key: str, invalid: object) -> None:
    path = tmp_path / "bad.json"
    path.write_text(json.dumps({**example().payload(), key: invalid}))
    with pytest.raises(InspectionError) as error:
        read_snapshot(path)
    assert "PRIVATE" not in str(error.value)


def test_duplicate_keys_names_or_missing_measurements_are_errors(tmp_path: Path) -> None:
    path = tmp_path / "bad.json"
    data = example().payload()
    path.write_text('{"tool_count": 2,' + json.dumps(data)[1:])
    with pytest.raises(InspectionError):
        read_snapshot(path)
    data["tools"][1]["name"] = "a"
    path.write_text(json.dumps(data))
    with pytest.raises(InspectionError):
        read_snapshot(path)
    data["tools"][1]["name"] = "b"
    del data["tools"][0]["output_schema_tokens"]
    path.write_text(json.dumps(data))
    with pytest.raises(InspectionError):
        read_snapshot(path)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("server_id", "other"),
        ("server_name", "other"),
        ("fixture_id", "items-v2"),
        ("transport", "streamable_http"),
        ("encoding", "cl100k_base"),
        ("tokenizer", "tiktoken/other"),
        ("sdk_version", "other"),
        ("protocol_version", "2025-11-25"),
        ("serialization", "unknown"),
        ("measurement", "billing"),
        ("snapshot_version", 2),
    ],
)
def test_compatibility_requires_matching_identity_and_method(field: str, value: object) -> None:
    before = example()
    after = before.model_copy(update={field: value})
    with pytest.raises(InspectionError) as error:
        compare(before, after)
    assert error.value.code == "incompatible"


def test_revisions_and_operational_limits_can_differ() -> None:
    before = example()
    after = before.model_copy(update={"revision": "new", "server_version": "2", "max_pages": 10})
    report = compare(before, after)
    assert report.passed and report.catalog.delta == 0
    assert (report.baseline_revision, report.current_revision) == ("1234", "new")


def test_rejects_non_rfc_constants_and_distinguishes_missing_headers(tmp_path: Path) -> None:
    path = tmp_path / "bad.json"
    path.write_text('{"hello": "world"}', encoding="utf-8")
    with pytest.raises(InspectionError) as missing_header:
        read_snapshot(path)
    assert missing_header.value.code == "snapshot"

    data = example(full=True).payload()
    data["definitions"][0]["inputSchema"]["default"] = float("nan")
    path.write_text(json.dumps(data, allow_nan=True), encoding="utf-8")
    with pytest.raises(InspectionError) as nan_err:
        read_snapshot(path)
    assert nan_err.value.code == "snapshot"

    v2 = {**example().payload(), "snapshot_version": 2}
    path.write_text(json.dumps(v2), encoding="utf-8")
    with pytest.raises(InspectionError) as version_err:
        read_snapshot(path)
    assert version_err.value.code == "incompatible"
