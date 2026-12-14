"""Bounded local workload tests. Never call an external MCP server."""

import csv
import json
import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from mcp import ClientSession
from typer.testing import CliRunner

from mcpbudget import workload
from mcpbudget.cli import app
from mcpbudget.models import Catalog, InspectionError

CONFIG = Path(__file__).resolve().parents[2] / "examples" / "workload.toml"
CLI = Path(sys.executable).with_name("mcpbudget.exe" if os.name == "nt" else "mcpbudget")


def test_benchmark_exposes_regressions_hidden_by_identical_catalogs() -> None:
    result = CliRunner().invoke(app, ["benchmark", "-c", str(CONFIG), "--allow-calls", "--json"])
    assert result.exit_code == 1, (result.exception, result.output)
    report = json.loads(result.stdout)
    assert report["synthetic"] and not report["passed"]
    assert report["catalogs_identical"]
    assert len({c["sha256"] for c in report["catalogs"].values()}) == 1
    assert "Synthetic excerpt" not in result.output
    assert "Record 1" not in result.output
    assert [s["limit"] for s in report["scenarios"]] == [1, 10, 25, 50, 100]
    previous = None
    for scenario in report["scenarios"]:
        limit = scenario["limit"]
        base, inflated, missing = (scenario[name] for name in ("baseline", "inflated", "missing"))
        assert base["passed"] and inflated["correct"] and not inflated["passed"]
        assert (
            base["result_ids"]
            == inflated["result_ids"]
            == [f"doc-{i:03d}" for i in range(1, limit + 1)]
        )
        for metric in ("response_tokens", "response_bytes", "structured_tokens", "text_tokens"):
            assert inflated[metric] > base[metric] > missing[metric] > 0
        delta = inflated["response_tokens"] - base["response_tokens"]
        assert inflated["delta_tokens"] == delta
        assert inflated["delta_percent"] == round(100 * delta / base["response_tokens"], 2)
        assert inflated["tokens_per_useful_result"] == round(inflated["response_tokens"] / limit, 2)
        assert not missing["correct"] and not missing["passed"]
        assert missing["tokens_per_useful_result"] is None
        assert missing["result_count"] == limit - 1
        assert "count" in missing["errors"] and "ids_or_order" in missing["errors"]
        if previous is not None:
            assert inflated["step_tokens"] == inflated["response_tokens"] - previous > 0
        previous = inflated["response_tokens"]
    text = workload.render(report)
    assert "FAIL growth" in text and "FAIL count" in text


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ('allow_tools = ["search"]', ""),
        ('["search"]', '["search", "other"]'),
        ('["search"]', '["PRIVATE"]'),
        ("1, 10, 25", "1, 10, 10"),
        ("50, 100", "50, 101"),
        ("1, 10, 25", "1, true, 25"),
        ("version = 1", 'command = "PRIVATE"\nversion = 1'),
    ],
)
def test_invalid_workload_never_starts_server(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, before: str, after: str
) -> None:
    monkeypatch.setattr(workload, "stdio_client", lambda *a, **k: pytest.fail("server launched"))
    path = tmp_path / "example.toml"
    path.write_text(CONFIG.read_text(encoding="utf-8").replace(before, after), encoding="utf-8")
    with pytest.raises(InspectionError) as error:
        workload.run(path, allow_calls=True)
    assert error.value.code == "config"
    assert "PRIVATE" not in str(error.value)


def test_cli_requires_explicit_opt_in(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(workload, "stdio_client", lambda *a, **k: pytest.fail("server launched"))
    result = CliRunner().invoke(app, ["benchmark", "-c", str(CONFIG), "--json"])
    assert result.exit_code == 2
    assert "--allow-calls" in json.loads(result.stdout)["error"]["message"]


def test_unexpected_discovery_stops_before_execution(monkeypatch: pytest.MonkeyPatch) -> None:
    catalog = Catalog("2026-07-28", [{"name": "search"}, {"name": "other"}])
    monkeypatch.setattr(workload, "_list_tools", AsyncMock(return_value=catalog))
    call = AsyncMock()
    monkeypatch.setattr(ClientSession, "call_tool", call)
    with pytest.raises(InspectionError, match="exactly one search"):
        workload.run(CONFIG, allow_calls=True)
    call.assert_not_awaited()


def test_call_error_is_redacted_and_never_retried(monkeypatch: pytest.MonkeyPatch) -> None:
    call = AsyncMock(side_effect=RuntimeError("PRIVATE"))
    monkeypatch.setattr(ClientSession, "call_tool", call)
    with pytest.raises(InspectionError) as error:
        workload.run(CONFIG, allow_calls=True)
    call.assert_awaited_once_with("search", {"query": "record", "limit": 1})
    assert error.value.code == "workload"
    assert "PRIVATE" not in str(error.value)


@pytest.mark.parametrize(
    ("before", "after", "code"),
    [("262144", "32", "response_limit"), ("15.0", "0.001", "timeout")],
)
def test_bounded_execution(tmp_path: Path, before: str, after: str, code: str) -> None:
    path = tmp_path / "limits.toml"
    path.write_text(CONFIG.read_text(encoding="utf-8").replace(before, after), encoding="utf-8")
    with pytest.raises(InspectionError) as error:
        workload.run(path, allow_calls=True)
    assert error.value.code == code


def test_matching_count_alone_does_not_pass() -> None:
    results = [{"id": "PRIVATE", "title": "Record 1"}, {"id": "doc-002"}]
    checks = workload._check_records({"results": results}, 2)
    assert not checks["correct"]
    assert checks["errors"] == ["ids_or_order", "title"]
    assert checks["result_ids"] == [None, "doc-002"]
    assert "PRIVATE" not in json.dumps(checks)


def test_duplicate_records_fail_correctness_with_matching_count() -> None:
    results = [
        {"id": "doc-001", "title": "Record 1"},
        {"id": "doc-001", "title": "Record 2"},
    ]
    checks = workload._check_records({"results": results}, 2)
    assert not checks["correct"]
    assert checks["errors"] == ["duplicates", "ids_or_order"]


def test_benchmark_subprocess_exit_codes_and_failure_categories() -> None:
    passing = subprocess.run(
        [CLI, "benchmark", "-c", str(CONFIG), "--allow-calls", "--revision", "baseline", "--json"],
        capture_output=True,
        encoding="utf-8",
        timeout=30,
    )
    assert passing.returncode == 0, (passing.stdout, passing.stderr)
    assert "\x1b[" not in passing.stdout and passing.stderr == ""
    pass_report = json.loads(passing.stdout)
    assert pass_report["passed"] is True
    assert pass_report["revisions"] == ["baseline"]
    assert all(
        s["baseline"]["correct"]
        and s["baseline"]["budget_passed"]
        and s["baseline"]["failure_reasons"] == []
        for s in pass_report["scenarios"]
    )

    inflated = subprocess.run(
        [CLI, "benchmark", "-c", str(CONFIG), "--allow-calls", "--revision", "inflated", "--json"],
        capture_output=True,
        encoding="utf-8",
        timeout=30,
    )
    assert inflated.returncode == 1, (inflated.stdout, inflated.stderr)
    assert "\x1b[" not in inflated.stdout and inflated.stderr == ""
    inf_report = json.loads(inflated.stdout)
    assert inf_report["passed"] is False
    assert inf_report["catalogs_identical"] is True
    for scenario in inf_report["scenarios"]:
        row = scenario["inflated"]
        assert row["correct"] is True
        assert row["budget_passed"] is False
        assert row["failure_reasons"] == ["budget"]
        assert row["budget_violations"] == ["max_growth_tokens"]

    missing = subprocess.run(
        [CLI, "benchmark", "-c", str(CONFIG), "--allow-calls", "--revision", "missing", "--json"],
        capture_output=True,
        encoding="utf-8",
        timeout=30,
    )
    assert missing.returncode == 1, (missing.stdout, missing.stderr)
    assert "\x1b[" not in missing.stdout and missing.stderr == ""
    miss_report = json.loads(missing.stdout)
    assert miss_report["passed"] is False
    assert miss_report["catalogs_identical"] is True
    for scenario in miss_report["scenarios"]:
        row = scenario["missing"]
        assert row["correct"] is False
        assert row["budget_passed"] is True
        assert row["delta_tokens"] < 0
        assert row["failure_reasons"] == ["correctness"]
        assert row["errors"] == ["count", "ids_or_order"]

    bad_rev = subprocess.run(
        [CLI, "benchmark", "-c", str(CONFIG), "--allow-calls", "--revision", "unknown", "--json"],
        capture_output=True,
        encoding="utf-8",
        timeout=30,
    )
    assert bad_rev.returncode == 2
    assert json.loads(bad_rev.stdout)["error"]["code"] == "config"


def test_configurable_response_budget_and_csv_export(tmp_path: Path) -> None:
    permissive = tmp_path / "permissive.toml"
    permissive.write_text(
        CONFIG.read_text(encoding="utf-8").replace(
            "max_growth_tokens = 0", "max_growth_percent = 200.0"
        ),
        encoding="utf-8",
    )
    csv_path = tmp_path / "results.csv"
    run = subprocess.run(
        [
            CLI,
            "benchmark",
            "-c",
            str(permissive),
            "--allow-calls",
            "--revision",
            "inflated",
            "--csv",
            str(csv_path),
            "--json",
        ],
        capture_output=True,
        encoding="utf-8",
        timeout=30,
    )
    assert run.returncode == 0, (run.stdout, run.stderr)
    report = json.loads(run.stdout)
    assert report["passed"] is True
    with csv_path.open(encoding="utf-8") as stream:
        rows = list(csv.DictReader(stream))
    assert len(rows) == 10
    assert all(row["synthetic"] == "true" for row in rows)
    assert rows[-1]["limit"] == "100" and rows[-1]["revision"] == "inflated"
    assert rows[-1]["response_tokens"] == "10643" and rows[-1]["passed"] == "true"

    tight = tmp_path / "tight.toml"
    tight.write_text(
        CONFIG.read_text(encoding="utf-8").replace(
            "max_growth_tokens = 0", "max_response_tokens = 1000"
        ),
        encoding="utf-8",
    )
    ceiling = workload.run(tight, allow_calls=True, revision="baseline")
    assert ceiling["passed"] is False
    assert ceiling["scenarios"][0]["baseline"]["passed"] is True
    assert ceiling["scenarios"][-1]["baseline"]["budget_violations"] == ["max_response_tokens"]
    assert ceiling["scenarios"][-1]["baseline"]["failure_reasons"] == ["budget"]

    guard = subprocess.run(
        [CLI, "benchmark", "-c", str(tight), "--allow-calls", "--csv", str(tight), "--json"],
        capture_output=True,
        encoding="utf-8",
        timeout=30,
    )
    assert guard.returncode == 2
    assert json.loads(guard.stdout)["error"]["code"] == "config"


def test_render_reports_combined_correctness_and_budget_failures() -> None:
    report = {
        "encoding": "o200k_base",
        "revisions": ["baseline", "inflated"],
        "catalogs": {"baseline": {"tokens": 106}, "inflated": {"tokens": 106}},
        "scenarios": [
            {
                "limit": 10,
                "baseline": {
                    "result_count": 10,
                    "response_bytes": 1000,
                    "response_tokens": 400,
                    "delta_percent": 0.0,
                    "tokens_per_useful_result": 40.0,
                    "errors": [],
                    "budget_passed": True,
                    "passed": True,
                },
                "inflated": {
                    "result_count": 9,
                    "response_bytes": 2000,
                    "response_tokens": 800,
                    "delta_percent": 100.0,
                    "tokens_per_useful_result": None,
                    "errors": ["count", "ids_or_order"],
                    "budget_passed": False,
                    "passed": False,
                },
            }
        ],
    }
    rendered = workload.render(report)
    assert "FAIL count, ids_or_order; growth" in rendered


def test_oversized_workload_toml_is_rejected(tmp_path: Path) -> None:
    huge = tmp_path / "huge.toml"
    huge.write_bytes(b"#" * (1024 * 1024 + 16))
    with pytest.raises(InspectionError, match="1 MiB") as err:
        workload.run(huge, allow_calls=True)
    assert err.value.code == "config"
