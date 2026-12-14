"""End-to-end integration tests for generalized M3 workload CLI and cancellation."""

import asyncio
import csv
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from mcpbudget.suite import _run_suite_async, load_suite_config
from mcpbudget.tokenizers import Tiktoken

CLI = Path(sys.executable).with_name("mcpbudget.exe" if os.name == "nt" else "mcpbudget")
SERVER = Path(__file__).resolve().parents[1] / "fixtures" / "general_workload_server.py"


def _write_config(
    directory: Path,
    mode: str,
    *,
    server_version: str = "1.0.0",
    revision: str = "rev-1",
    log_path: Path | None = None,
    timeout: float = 15.0,
    max_response_bytes: int = 262144,
    budgets: str = "max_growth_tokens = 0\nmax_growth_percent = 0.0\n",
) -> Path:
    server_args = [str(SERVER), mode, "--version", server_version]
    if log_path is not None:
        server_args.extend(["--log", str(log_path)])

    manifest = {
        "scenarios": {
            "listing": {
                "2": {"expected_count": 2, "expected_ids": ["item-001.txt", "item-002.txt"]},
                "5": {
                    "expected_count": 5,
                    "expected_ids": [f"item-{i:03d}.txt" for i in range(1, 6)],
                },
            },
            "paged": {
                "2": {
                    "expected_count": 4,
                    "expected_total_ids": ["rec-001", "rec-002", "rec-003", "rec-004"],
                }
            },
        }
    }
    (directory / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

    cfg = directory / f"workload-{mode}.toml"
    cfg.write_text(
        f"""version = 1
server_id = "general-test"
revision = {json.dumps(revision)}
synthetic = true

[server]
transport = "stdio"
command = {json.dumps(sys.executable, ensure_ascii=False)}
args = {json.dumps(server_args, ensure_ascii=False)}
timeout_seconds = 20.0

[tokenizer]
encoding = "o200k_base"

[workload]
fixture_id = "general-v1"
fixture_manifest = "manifest.json"
allowed_tools = ["list_items", "paged_items"]
repetitions = 3
warmup_runs = 1
request_timeout_seconds = {timeout}
max_response_bytes = {max_response_bytes}

[budgets]
{budgets}

[[scenarios]]
name = "text_listing"
tool = "list_items"
sizes = [2, 5]
size_arg = "limit"

[scenarios.extract]
adapter = "text_lines"
prefix_tags = {{ "[FILE] " = "file" }}
ignore_prefixes = ["Total:"]

[scenarios.assert]
count_equals_size = true
id_field = "name"
ordered = true
required_fields = ["name", "type"]
manifest_key = "listing"

[[scenarios]]
name = "paginated_items"
tool = "paged_items"
sizes = [2]
size_arg = "page_size"
pages = [{{ page_idx = 0 }}, {{ page_idx = 1 }}]

[scenarios.extract]
adapter = "text_json"
path = ["items"]

[scenarios.assert]
id_field = "id"
unique_ids = true
cross_page_unique = true
required_fields = ["id", "label"]
manifest_key = "paged"
""",
        encoding="utf-8",
    )
    return cfg


def _run_cli(*args: str | Path, expected_exit: int) -> dict[str, Any]:
    proc = subprocess.run(
        [CLI, *args, "--json"],
        capture_output=True,
        encoding="utf-8",
        timeout=30,
    )
    assert "\x1b[" not in proc.stdout
    assert proc.stderr == ""
    assert proc.returncode == expected_exit, (proc.stdout, proc.stderr)
    data: dict[str, Any] = json.loads(proc.stdout)
    return data


def test_workload_run_diff_and_check_end_to_end(tmp_path: Path) -> None:
    log_file = tmp_path / "calls.log"
    base_cfg = _write_config(
        tmp_path, "baseline", server_version="1.0.0", revision="rev-1", log_path=log_file
    )
    baseline_json = tmp_path / "baseline.json"
    csv_out = tmp_path / "baseline.csv"

    # Without --allow-calls -> exit 2 before launching server.
    err = _run_cli("workload", "run", "-c", base_cfg, expected_exit=2)
    assert err["error"]["code"] == "config"
    assert not log_file.exists()

    # Run baseline and save clean baseline without volatile timing.
    run_report = _run_cli(
        "workload",
        "run",
        "-c",
        base_cfg,
        "--allow-calls",
        "-o",
        baseline_json,
        "--csv",
        csv_out,
        expected_exit=0,
    )
    assert run_report["passed"] is True
    assert "timing" in run_report
    assert run_report["timing"]["startup_ms"] >= 0
    assert run_report["timing"]["discovery_ms"] >= 0
    assert run_report["timing"]["percentile_method"] == "nearest_rank"
    assert "forbidden_tool" not in log_file.read_text(encoding="utf-8")

    # Verify repeated-trial determinism & CSV output.
    listing_rows = run_report["scenarios"][0]["results"]
    assert [r["size"] for r in listing_rows] == [2, 5]
    assert all(r["deterministic_across_trials"] and r["sample_count"] == 3 for r in listing_rows)
    assert listing_rows[1]["step_tokens"] == (
        listing_rows[1]["response_tokens"] - listing_rows[0]["response_tokens"]
    )
    with csv_out.open(encoding="utf-8") as handle:
        csv_rows = list(csv.DictReader(handle))
    assert len(csv_rows) == 3
    assert csv_rows[0]["scenario"] == "text_listing" and csv_rows[0]["correct"] == "true"

    # Passing cross-revision check with a different server_version (2.0.0) -> exit 0!
    v2_cfg = _write_config(tmp_path, "baseline", server_version="2.0.0", revision="rev-2")
    pass_cmp = _run_cli(
        "workload",
        "check",
        "-c",
        v2_cfg,
        "--baseline",
        baseline_json,
        "--allow-calls",
        expected_exit=0,
    )
    assert pass_cmp["passed"] is True
    assert pass_cmp["baseline_server_version"] == "1.0.0"
    assert pass_cmp["current_server_version"] == "2.0.0"

    # Inflated response revision -> exit 1 with budget failure, correctness True.
    inf_cfg = _write_config(tmp_path, "inflated", server_version="2.1.0", revision="rev-inf")
    inf_out = tmp_path / "inflated.json"
    inf_cmp = _run_cli(
        "workload",
        "check",
        "-c",
        inf_cfg,
        "--baseline",
        baseline_json,
        "--allow-calls",
        "-o",
        inf_out,
        "--omit-timing",
        expected_exit=1,
    )
    assert inf_cmp["passed"] is False
    inf_listing = inf_cmp["scenarios"][0]["results"][1]
    assert inf_listing["current_correct"] is True
    assert inf_listing["budget_passed"] is False
    assert inf_listing["failure_reasons"] == ["budget"]
    assert "timing" not in json.loads(inf_out.read_text(encoding="utf-8"))

    # Offline diff & offline check do NOT need --allow-calls.
    offline_diff = _run_cli("workload", "diff", baseline_json, inf_out, expected_exit=0)
    assert offline_diff["scenarios"][0]["results"][1]["delta_tokens"] > 0
    offline_check = _run_cli(
        "workload",
        "check",
        "-c",
        inf_cfg,
        "--baseline",
        baseline_json,
        "--current",
        inf_out,
        expected_exit=1,
    )
    assert offline_check["passed"] is False

    # Cheaper but incomplete revision -> exit 1 with correctness failure, budget True.
    miss_cfg = _write_config(tmp_path, "missing", server_version="2.2.0", revision="rev-miss")
    wrong = tmp_path / "wrong.json"
    miss_cmp = _run_cli(
        "workload",
        "check",
        "-c",
        miss_cfg,
        "-o",
        wrong,
        "--baseline",
        baseline_json,
        "--allow-calls",
        expected_exit=1,
    )
    assert miss_cmp["passed"] is False
    miss_row = miss_cmp["scenarios"][0]["results"][1]
    assert miss_row["delta_tokens"] < 0
    assert miss_row["budget_passed"] is True
    assert miss_row["current_correct"] is False
    assert miss_row["failure_reasons"] == ["correctness"]

    replay = _run_cli(
        "workload",
        "check",
        "-c",
        miss_cfg,
        "--baseline",
        baseline_json,
        "--current",
        wrong,
        expected_exit=1,
    )
    assert replay == miss_cmp
    reversed_pair = _run_cli(
        "workload",
        "check",
        "-c",
        miss_cfg,
        "--baseline",
        wrong,
        "--current",
        baseline_json,
        expected_exit=1,
    )
    assert "baseline_correctness" in reversed_pair["scenarios"][0]["results"][1]["failure_reasons"]
    assert replay["current_method"]["repetitions"] == 3
    assert replay["baseline_method"]["warmup_runs"] == 1

    # Duplicate across single listing AND across pages -> exit 1 with duplicate errors.
    dup_cfg = _write_config(tmp_path, "duplicate", server_version="2.3.0", revision="rev-dup")
    dup_cmp = _run_cli(
        "workload",
        "check",
        "-c",
        dup_cfg,
        "--baseline",
        baseline_json,
        "--allow-calls",
        expected_exit=1,
    )
    assert "duplicates" in dup_cmp["scenarios"][0]["results"][0]["errors"]
    assert "cross_page_duplicates" in dup_cmp["scenarios"][1]["results"][0]["errors"]


def test_workload_timeout_response_limit_and_output_guards(tmp_path: Path) -> None:
    slow_cfg = _write_config(tmp_path, "slow", timeout=0.25)
    timeout_err = _run_cli("workload", "run", "-c", slow_cfg, "--allow-calls", expected_exit=2)
    assert timeout_err["error"]["code"] == "timeout"

    big_cfg = _write_config(tmp_path, "oversized", max_response_bytes=512)
    size_err = _run_cli("workload", "run", "-c", big_cfg, "--allow-calls", expected_exit=2)
    assert size_err["error"]["code"] == "response_limit"

    guard_err = _run_cli(
        "workload", "run", "-c", slow_cfg, "--allow-calls", "-o", slow_cfg, expected_exit=2
    )
    assert guard_err["error"]["code"] == "config"

    same_out = tmp_path / "same.out"
    same_err = _run_cli(
        "workload",
        "run",
        "-c",
        slow_cfg,
        "--allow-calls",
        "-o",
        same_out,
        "--csv",
        same_out,
        expected_exit=2,
    )
    assert same_err["error"]["code"] == "config"


@pytest.mark.asyncio
async def test_caller_can_cancel_running_workload_suite(tmp_path: Path) -> None:
    slow_cfg = _write_config(tmp_path, "slow", timeout=10.0)
    settings, manifest, fingerprint = load_suite_config(slow_cfg)
    tokenizer = Tiktoken(settings.tokenizer)
    async with asyncio.timeout(10), asyncio.TaskGroup() as group:
        task = group.create_task(_run_suite_async(settings, manifest, fingerprint, tokenizer))
        await asyncio.sleep(0.3)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
