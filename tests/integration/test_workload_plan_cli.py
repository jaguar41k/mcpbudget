"""Black-box planning, exact execution and cancellation against local synthetic MCP peers."""

import json
import os
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Event, Thread
from typing import Any
from unittest.mock import patch

import pytest
from typer.testing import CliRunner

from mcpbudget import assertions, suite
from mcpbudget.cli import app

ROOT = Path(__file__).resolve().parents[2]
PEER = ROOT / "tests" / "fixtures" / "workload_plan_server.py"
CLI = Path(sys.executable).with_name("mcpbudget.exe" if os.name == "nt" else "mcpbudget")
ARGUMENT_MARKER = "synthetic-argument-marker"


def _invoke(*args: str | Path, code: int = 0) -> str:
    result = subprocess.run(
        [CLI, *args],
        cwd=ROOT,
        capture_output=True,
        encoding="utf-8",
        timeout=35,
        env={**os.environ, "PATH": os.pathsep.join((str(CLI.parent), os.environ.get("PATH", "")))},
    )
    assert result.returncode == code, result
    assert not result.stderr, result.stderr
    return result.stdout


def _json(*args: str | Path, code: int = 0) -> dict[str, Any]:
    raw = _invoke("workload", *args, "--json", code=code)
    assert len(raw.splitlines()) == 1
    doc: dict[str, Any] = json.loads(raw)
    return doc


def _config(
    tmp: Path,
    *,
    requested: tuple[int, int] = (2, 2),
    assertions: str = "expected_count=4\nexpected_page_counts=[2,2]",
    limits: str = "",
    sizes: str = "[4]",
    stall: bool = False,
    add_secondary: bool = False,
    repeats: int = 2,
    warmup: int = 1,
    name: str = "plan.toml",
) -> tuple[Path, Path]:
    path = tmp / name
    trace = tmp / f"{name}.jsonl"
    extra = (
        """
[[scenarios.checks]]
name = "sizes"
extract = { adapter = "structured_json", path = ["items"] }
assert = { expected_page_counts = [2, 2] }
"""
        if add_secondary
        else ""
    )
    stall_str = "true" if stall else "false"
    path.write_text(
        f"""
version = 1
synthetic = true
[server]
transport = "stdio"
command = {json.dumps(sys.executable)}
args = [{json.dumps(str(PEER))}, {json.dumps(str(trace))}]
[workload]
fixture_id = "plan-fixture"
allowed_tools = ["fetch"]
repetitions = {repeats}
warmup_runs = {warmup}
request_timeout_seconds = 20
{limits}
[[scenarios]]
name = "fixture"
tool = "fetch"
sizes = {sizes}
size_arg = "size"
arguments = {{ key = "{ARGUMENT_MARKER}-{{size}}", stall = {stall_str} }}
pages = [{{page=0, requested={requested[0]}, tag="p{{page}}"}},
         {{page=1, requested={requested[1]}, tag="p{{page}}"}}]
[scenarios.extract]
adapter = "structured_json"
path = ["items"]
[scenarios.assert]
{assertions}
{extra}
""",
        encoding="utf-8",
    )
    return path, trace


def _trace(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text().splitlines()]


def test_preview_is_offline_and_run_uses_the_same_order_including_warmup(tmp_path: Path) -> None:
    cfg, trace = _config(tmp_path, sizes="[4,8]", add_secondary=True, limits="max_total_calls=12")
    default_report = _json("plan", "-c", cfg, "--strict")
    assert default_report["valid"] and default_report["server_verified"] is False
    assert default_report["estimated_calls"] == {"measured": 8, "warmup": 4, "total": 12}
    assert default_report["scenario_count"] == 1
    assert default_report["workload_sizes"] == 2
    assert default_report["pages"] == 4
    assert ARGUMENT_MARKER not in json.dumps(default_report)
    assert not trace.exists()
    assert "excludes startup/discovery" in _invoke("workload", "plan", "-c", cfg)

    explicit = _json("plan", "-c", cfg, "--show-arguments")
    expected = [
        call
        for row in explicit["scenarios"][0]["sizes"]
        for _ in range(explicit["repetitions"] + explicit["warmup_runs"])
        for call in row["ordered_arguments"]
    ]
    assert [row["tag"] for row in expected[:2]] == ["p0", "p1"]
    assert ARGUMENT_MARKER in expected[0]["key"]
    assert not trace.exists()

    result = _json("run", "-c", cfg, "--strict", "--allow-calls")
    events = _trace(trace)
    assert [entry["event"] for entry in events].count("start") == 1
    assert [entry["arguments"] for entry in events if entry["event"] == "tools/call"] == expected
    for row in result["scenarios"][0]["results"]:
        assert row["correct"] and row["warmup_runs"] == 1
        assert [trial["page_record_counts"] for trial in row["trials"]] == [[2, 2], [2, 2]]
        assert row["trials"][0]["secondary_page_record_counts"] == {"sizes": [2, 2]}


def test_preflight_hard_errors_do_not_start_stdio(tmp_path: Path) -> None:
    cap, trace = _config(tmp_path, limits="max_total_calls=5")
    report = _json("plan", "-c", cap, code=2)
    assert not report["valid"] and report["estimated_calls"]["total"] == 6
    assert [issue["code"] for issue in report["issues"]] == ["workload.call_budget_exceeded"]
    failure = _json("run", "-c", cap, "--allow-calls", code=2)
    assert failure["error"]["code"] == "config"
    assert not trace.exists()

    config = cap.read_text()
    cap.write_text(config.replace("arguments = { key = ", "arguments = { size = 1, key = "))
    bad = _json("plan", "-c", cap, code=2)
    assert [issue["code"] for issue in bad["issues"]] == ["arguments.size_arg_conflict"]
    assert ARGUMENT_MARKER not in json.dumps(bad)
    assert not trace.exists()

    cap.write_text(config.replace("{size}", "{page}"))
    bad = _json("plan", "-c", cap, code=2)
    assert [issue["code"] for issue in bad["issues"]] == ["arguments.unresolved_template"]
    assert _json("run", "-c", cap, "--allow-calls", code=2)["error"]["code"] == "config"
    assert not trace.exists()


def test_explicit_duplicate_opt_in_does_not_fail_strict(tmp_path: Path) -> None:
    cfg, trace = _config(tmp_path, sizes="[4,8]")
    config = cfg.read_text().replace('size_arg = "size"', "allow_duplicate_calls = true")
    cfg.write_text(config.replace("{size}", "fixed"))
    plan = _json("plan", "-c", cfg, "--strict")
    assert plan["valid"] and not trace.exists()
    assert [(issue["code"], issue["severity"]) for issue in plan["issues"]] == [
        ("arguments.duplicate_call_sequence", "info")
    ]


def test_empty_result_stays_legal_only_as_defined_by_the_contract(tmp_path: Path) -> None:
    weak, trace = _config(
        tmp_path, requested=(0, 0), assertions='required_fields=["id"]', repeats=1, warmup=0
    )
    assert _json("plan", "-c", weak)["valid"]
    strict = _json("plan", "-c", weak, "--strict", code=2)
    assert [item["code"] for item in strict["issues"]] == ["assertions.completeness_not_verified"]
    assert not trace.exists()
    assert _json("run", "-c", weak, "--allow-calls")["passed"]

    empty, _ = _config(
        tmp_path,
        requested=(0, 0),
        assertions="expected_count=0",
        repeats=1,
        warmup=0,
        name="empty.toml",
    )
    assert _json("plan", "-c", empty, "--strict")["valid"]
    assert _json("run", "-c", empty, "--allow-calls")["passed"]

    nonempty, _ = _config(
        tmp_path,
        requested=(0, 0),
        assertions="expected_count=1",
        repeats=1,
        warmup=0,
        name="nonempty.toml",
    )
    failure = _json("run", "-c", nonempty, "--allow-calls", code=1)
    assert failure["scenarios"][0]["results"][0]["errors"] == ["count"]


def test_page_evidence_is_required_offline_and_does_not_appear_for_dynamic_pages(
    tmp_path: Path,
) -> None:
    guarded, _ = _config(tmp_path, add_secondary=True)
    artifact = tmp_path / "guarded.json"
    good = _json("run", "-c", guarded, "--allow-calls", "-o", artifact, "--omit-timing")
    _json("check", "-c", guarded, "--baseline", artifact, "--current", artifact)
    trials = good["scenarios"][0]["results"][0]["trials"]
    assert len(trials) == 2
    for trial in trials:
        del trial["page_record_counts"]
    missing = tmp_path / "missing-evidence.json"
    missing.write_text(json.dumps(good))
    error = _json("check", "-c", guarded, "--baseline", artifact, "--current", missing, code=2)
    assert "per-page record evidence" in error["error"]["message"]

    bad, _ = _config(tmp_path, requested=(4, 0), name="wrong.toml")
    trial_summary = _json("run", "-c", bad, "--allow-calls", code=1)
    row = trial_summary["scenarios"][0]["results"][0]
    assert row["returned_record_count"] == 4
    assert row["failure_reasons"] == ["correctness"]
    assert row["errors"] == ["page_counts"]
    assert row["trials"][1]["page_record_counts"] == [4, 0]

    loose, _ = _config(tmp_path, requested=(4, 0), assertions="expected_count=4", name="loose.toml")
    dynamic_file = tmp_path / "dynamic.json"
    dynamic = _json("run", "-c", loose, "--allow-calls", "-o", dynamic_file)
    assert (
        dynamic["passed"]
        and "page_record_counts" not in dynamic["scenarios"][0]["results"][0]["trials"][0]
    )
    error = _json("check", "-c", guarded, "--baseline", dynamic_file, "--current", artifact, code=2)
    assert error["error"]["code"] == "incompatible"


def test_stdio_duration_expires_in_first_call_and_keeps_existing_output(tmp_path: Path) -> None:
    cfg, trace = _config(tmp_path, stall=True, limits="max_total_duration_seconds=3")
    result = tmp_path / "result.json"
    result.write_text("unchanged")
    error = _json("run", "-c", cfg, "--allow-calls", "-o", result, code=2)
    assert error["error"]["code"] == "duration_budget"
    events = _trace(trace)
    assert [event["event"] for event in events] == ["start", "tools/call"]
    assert result.read_text() == "unchanged"
    if os.name != "nt":
        with pytest.raises(ProcessLookupError):
            os.kill(events[0]["pid"], 0)


def test_streamable_http_plan_is_offline_and_duration_closes_request(tmp_path: Path) -> None:
    methods: list[str] = []
    disconnected = Event()

    class Peer(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def do_POST(self) -> None:
            incoming = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            method = incoming["method"]
            methods.append(method)
            if method == "tools/call":
                self.connection.settimeout(8)
                try:
                    if self.connection.recv(1) == b"":
                        disconnected.set()
                except ConnectionResetError:
                    disconnected.set()
                except TimeoutError:
                    pass
                self.close_connection = True
                return

            if "id" not in incoming:
                self.send_response(202)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            response: dict[str, Any] = {"jsonrpc": "2.0", "id": incoming["id"]}
            if method == "initialize":
                response["result"] = {
                    "protocolVersion": "2025-11-25",
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "local-deadline-fixture", "version": "1"},
                }
            elif method == "tools/list":
                response["result"] = {
                    "tools": [{"name": "fetch", "inputSchema": {"type": "object"}}]
                }
            else:
                response["error"] = {"code": -32601, "message": "Method not found"}
            body = json.dumps(response).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: Any) -> None:
            pass

    cfg, _ = _config(tmp_path, limits="max_total_duration_seconds=3")
    original = cfg.read_text()
    remainder = original[original.index("[workload]") :]
    with ThreadingHTTPServer(("127.0.0.1", 0), Peer) as server:
        thread = Thread(target=server.serve_forever, args=(0.05,), daemon=True)
        thread.start()
        try:
            cfg.write_text(
                'version=1\n[server]\ntransport="streamable_http"\n'
                f'url="http://127.0.0.1:{server.server_port}/mcp"\n' + remainder
            )
            assert _json("plan", "-c", cfg, "--strict")["valid"]
            assert not methods
            error = _json("run", "-c", cfg, "--allow-calls", code=2)
            assert error["error"]["code"] == "duration_budget"
            assert methods.count("tools/call") == 1
            assert disconnected.wait(4)
        finally:
            server.shutdown()
            thread.join()


def test_cli_compiles_once_and_reuses_identical_projection(tmp_path: Path) -> None:
    config, _ = _config(tmp_path, add_secondary=True)
    artifact = tmp_path / "run.json"
    commands = (
        ("plan", ["plan", "-c", str(config), "--strict"]),
        ("run", ["run", "-c", str(config), "--allow-calls", "-o", str(artifact)]),
        ("live", ["check", "-c", str(config), "--baseline", str(artifact), "--allow-calls"]),
        (
            "offline",
            ["check", "-c", str(config), "--baseline", str(artifact), "--current", str(artifact)],
        ),
    )
    runner = CliRunner()
    with (
        patch.object(suite, "build_workload_plan", wraps=suite.build_workload_plan) as build,
        patch.object(suite, "extract_records", wraps=assertions.extract_records) as extract,
    ):
        for label, args in commands:
            build.reset_mock()
            extract.reset_mock()
            result = runner.invoke(app, ["workload", *args, "--json"])
            assert result.exit_code == 0, (label, result.stdout, result.exception)
            assert build.call_count == 1
            assert extract.call_count == (6 if label in {"run", "live"} else 0)
