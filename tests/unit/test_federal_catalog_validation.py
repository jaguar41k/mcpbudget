"""Inspect reports are validated, not reconstructed from unavailable definitions."""

import copy
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "benchmarks/federal-regulations/summarize.py"
META = {
    "format_version": 1,
    "server_id": "catalog-fixture",
    "transport": "stdio",
    "protocol_version": "2026-07-28",
    "sdk_version": "2.3.0",
    "mcpbudget_version": "0.1.1",
    "measurement": "estimated_serialized_json",
    "serialization": "sdk-tool-array-v1",
    "tokenizer": "tiktoken/0.14.0",
    "encoding": "o200k_base",
}
TOOL = {
    "name": "local_fixture",
    "tokens": 7,
    "bytes": 50,
    "name_tokens": 2,
    "input_schema_tokens": 2,
    "output_schema_tokens": 0,
    "description_tokens": 0,
}
BASE = {
    **META,
    "tools": [TOOL],
    "tool_count": 1,
    "total_schema_bytes": 52,
    "total_schema_tokens": 8,
}
TOOL_FIELDS = tuple(field for field in TOOL if field != "name")
READ_MANY = """\
import json, runpy, sys
from pathlib import Path
module = runpy.run_path(sys.argv[1])
read = module.get("_read_catalog") or module["_load"]
results = []
for path in json.load(sys.stdin):
    try:
        read(Path(path))
    except (ValueError, KeyError, TypeError):
        results.append(False)
    else:
        results.append(True)
print(json.dumps(results))
"""


@pytest.mark.parametrize("optimized", [False, True])
def test_catalog_numeric_matrix(tmp_path: Path, optimized: bool) -> None:
    cases: dict[str, tuple[object, bool]] = {
        "valid-independent-token-totals": (BASE, True),
        "valid-empty": (
            {
                **META,
                "tools": [],
                "tool_count": 0,
                "total_schema_bytes": 2,
                "total_schema_tokens": 1,
            },
            True,
        ),
        "no-version": ({k: v for k, v in BASE.items() if k != "format_version"}, False),
        "wrong-version": ({**BASE, "format_version": 2}, False),
        "bool-version": ({**BASE, "format_version": True}, False),
        "not-an-object": ([], False),
        "wrong-tool-structure": ({**BASE, "tools": {}}, False),
        "duplicate-names": (
            {**BASE, "tools": [TOOL, TOOL], "tool_count": 2, "total_schema_bytes": 103},
            False,
        ),
    }
    for field in ("tool_count", "total_schema_bytes", "total_schema_tokens", *TOOL_FIELDS):
        tool_field = field in TOOL_FIELDS
        for tag, value in {
            "zero": 0,
            "negative": -123,
            "fraction": 1.25,
            "text": "1",
            "true": True,
            "false": False,
            "null": None,
        }.items():
            data: dict[str, Any] = copy.deepcopy(BASE)
            target = data["tools"][0] if tool_field else data
            target[field] = value
            valid_zero = field not in ("tool_count", "total_schema_bytes", "bytes")
            cases[f"{field}-{tag}"] = (data, tag == "zero" and valid_zero)
        data = copy.deepcopy(BASE)
        del (data["tools"][0] if tool_field else data)[field]
        cases[f"{field}-missing"] = (data, False)

        data = copy.deepcopy(BASE)
        target = data["tools"][0] if tool_field else data
        target[field] = (
            51
            if tool_field
            else {"tool_count": 2, "total_schema_bytes": 53, "total_schema_tokens": 53}[field]
        )
        cases[f"{field}-inconsistent"] = (data, False)

    malformed = tmp_path / "malformed.json"
    malformed.write_text("{", encoding="utf-8")
    files = [str(malformed)]
    expected = [False]
    for name, (payload, accepted) in cases.items():
        path = tmp_path / f"{name}.json"
        path.write_text(json.dumps(payload), encoding="utf-8")
        files.append(str(path))
        expected.append(accepted)

    proc = subprocess.run(
        [sys.executable, *(["-O"] if optimized else []), "-c", READ_MANY, SCRIPT],
        input=json.dumps(files),
        capture_output=True,
        encoding="utf-8",
        timeout=30,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    actual = json.loads(proc.stdout)
    assert [Path(f).stem for f, a, b in zip(files, actual, expected, strict=True) if a != b] == []


@pytest.mark.parametrize("optimized", [False, True])
@pytest.mark.parametrize(
    ("which", "change", "diagnostic"),
    [
        ("upstream", {"total_schema_tokens": -123}, "total_schema_tokens"),
        ("experimental", {"total_schema_tokens": -123}, "total_schema_tokens"),
        ("upstream", {"total_schema_bytes": 53}, "byte total"),
        ("experimental", {"tool_count": 2}, "tool inventory"),
        ("experimental", {"encoding": "cl100k_base"}, "different encoding"),
        ("experimental", {"tokenizer": "tiktoken/0.13.0"}, "different tokenizer"),
    ],
)
def test_invalid_catalog_does_not_replace_summary(
    tmp_path: Path,
    optimized: bool,
    which: str,
    change: dict[str, object],
    diagnostic: str,
) -> None:
    for label in ("upstream", "experimental"):
        value = {**BASE, **(change if label == which else {})}
        (tmp_path / f"inspect-{label}.json").write_text(json.dumps(value), encoding="utf-8")
    summary = tmp_path / "summary.json"
    summary.write_bytes(b"existing accepted summary")
    proc = subprocess.run(
        [sys.executable, *(["-O"] if optimized else []), SCRIPT, tmp_path],
        capture_output=True,
        encoding="utf-8",
        timeout=30,
        check=False,
    )
    assert proc.returncode == 1, proc.stdout
    assert not proc.stdout
    assert diagnostic in proc.stderr
    assert f"inspect-{which}.json" in proc.stderr or "catalogs use different" in proc.stderr
    assert summary.read_bytes() == b"existing accepted summary"
