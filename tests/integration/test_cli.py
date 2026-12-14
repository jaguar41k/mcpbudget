"""End-to-end inspection through the installed entry point and real transports."""

import asyncio
import json
import os
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from importlib.metadata import entry_points, metadata, version
from pathlib import Path
from threading import Thread
from typing import Any

import pytest

from mcpbudget import DISTRIBUTION_NAME, package_version
from mcpbudget.config import StdioServer
from mcpbudget.transports import discover

TESTS = Path(__file__).resolve().parents[1]
DEMO = TESTS.parent / "examples" / "demo_server.py"
PEER = TESTS / "fixtures" / "wire_server.py"
CLI = Path(sys.executable).with_name("mcpbudget.exe" if os.name == "nt" else "mcpbudget")


def stdio(script: Path, *args: str) -> str:
    return (
        'transport = "stdio"\n'
        f"command = {json.dumps(sys.executable, ensure_ascii=False)}\n"
        f"args = {json.dumps([str(script), *args], ensure_ascii=False)}\n"
    )


def inspect_server(tmp_path: Path, server: str, *, error: str | None = None) -> dict[str, Any]:
    config = tmp_path / "server.toml"
    config.write_text(f"version = 1\n[server]\n{server}", encoding="utf-8")
    run = subprocess.run(
        [CLI, "inspect", "--config", config, "--json"],
        capture_output=True,
        encoding="utf-8",
        cwd=tmp_path,
        timeout=30,
    )
    assert "PRIVATE" not in run.stdout + run.stderr
    assert "Traceback" not in run.stderr
    assert run.returncode == (2 if error else 0), (run.stdout, run.stderr)
    report: dict[str, Any] = json.loads(run.stdout)
    if error:
        assert report["error"]["code"] == error, report
        assert report["error"]["message"]
        assert "tools" not in report
    return report


def test_version_flag_outputs_package_version() -> None:
    assert DISTRIBUTION_NAME == "mcpbudget-cli"
    dist_meta = metadata(DISTRIBUTION_NAME)
    assert dist_meta["Name"] == "mcpbudget-cli"
    assert package_version() == version(DISTRIBUTION_NAME)
    cli_eps = entry_points(group="console_scripts", name="mcpbudget")
    assert any(ep.value == "mcpbudget.cli:app" for ep in cli_eps)

    run = subprocess.run([CLI, "--version"], capture_output=True, encoding="utf-8", timeout=15)
    assert run.returncode == 0, (run.stdout, run.stderr)
    assert run.stdout.strip() == f"mcpbudget {package_version()}"
    assert run.stderr == ""


def test_demo_is_repeatable(tmp_path: Path) -> None:
    first = inspect_server(tmp_path, stdio(DEMO))
    assert inspect_server(tmp_path, stdio(DEMO)) == first
    assert first["measurement"] == "estimated_serialized_json"
    assert first["encoding"] == "o200k_base"
    assert first["tool_count"] == 2
    assert first["total_schema_tokens"] > 0
    assert [tool["name"] for tool in first["tools"]] == ["search", "status"]
    assert first["tools"][0]["output_schema_tokens"] > 0


def test_follows_empty_cursor_and_never_calls_tools(tmp_path: Path) -> None:
    log = tmp_path / "requests.jsonl"
    report = inspect_server(tmp_path, stdio(PEER, "pages", str(log)))
    assert [json.loads(line) for line in log.read_text().splitlines()] == [
        ["server/discover", None],
        ["tools/list", None],
        ["tools/list", ""],
    ]
    assert [tool["name"] for tool in report["tools"]] == ["alpha", "zulu"]
    assert all(tool["description_tokens"] > 0 for tool in report["tools"])
    assert report["protocol_version"] == "2026-07-28"
    # Keep wire aliases and explicitly set metadata. Omit unset SDK defaults.
    expected = (
        '{"annotations":{"readOnlyHint":true},"description":"PRIVATE résumé <|endoftext|>",'
        '"inputSchema":{"type":"object"},"name":"alpha"}'
    )
    assert report["tools"][0]["bytes"] == len(expected.encode("utf-8"))


@pytest.mark.parametrize(
    ("mode", "option", "code"),
    [
        ("pages", "max_pages = 1", "page_limit"),
        ("duplicate", "", "duplicate_tool"),
        ("rpc-error", "", "transport"),
        ("incomplete", "", "transport"),
        ("no-tools", "", "transport"),
        ("wait", "timeout_seconds = 1.0", "timeout"),
        ("pages", "unknown = 'PRIVATE value'", "config"),
    ],
)
def test_failures_never_return_partial_measurements(
    tmp_path: Path, mode: str, option: str, code: str
) -> None:
    log = tmp_path / "requests.jsonl"
    inspect_server(tmp_path, stdio(PEER, mode, str(log)) + option, error=code)
    if code == "config":
        assert not log.exists()
    elif mode == "no-tools":
        assert "tools/list" not in log.read_text()
    elif code == "page_limit":
        assert len(log.read_text().splitlines()) == 2


@pytest.mark.asyncio
async def test_size_bound_stops_before_requesting_next_page(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from mcpbudget.models import InspectionError

    log = tmp_path / "requests.jsonl"
    monkeypatch.setattr("mcpbudget.inspection.MAX_CATALOG_BYTES", 100)
    server = StdioServer(
        transport="stdio", command=sys.executable, args=[str(PEER), "pages", str(log)]
    )
    with pytest.raises(InspectionError) as problem:
        await discover(server)
    assert problem.value.code == "measurement"
    assert len(log.read_text().splitlines()) == 2


@pytest.mark.asyncio
async def test_caller_can_cancel_pending_discovery(tmp_path: Path) -> None:
    log = tmp_path / "requests.jsonl"
    server = StdioServer(
        transport="stdio", command=sys.executable, args=[str(PEER), "wait", str(log)]
    )
    async with asyncio.timeout(10), asyncio.TaskGroup() as group:
        discovery = group.create_task(discover(server))
        # A separate stdio process cannot signal an asyncio.Event.
        while not log.exists() or "tools/list" not in log.read_text():  # noqa: ASYNC110
            await asyncio.sleep(0.01)
        discovery.cancel()
        with pytest.raises(asyncio.CancelledError):
            await discovery


def test_streamable_http_with_legacy_negotiation(tmp_path: Path) -> None:
    methods: list[str] = []

    class LegacyServer(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            method = request["method"]
            methods.append(method)
            if "id" not in request:
                self.send_response(202)
                self.end_headers()
                return
            response: dict[str, Any] = {"jsonrpc": "2.0", "id": request["id"]}
            if method == "initialize":
                response["result"] = {
                    "protocolVersion": "2025-11-25",
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "legacy", "version": "1"},
                }
            elif method == "tools/list":
                response["result"] = {"tools": []}
            else:
                response["error"] = {"code": -32601, "message": "Method not found"}
            body = json.dumps(response).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    with HTTPServer(("127.0.0.1", 0), LegacyServer) as server:
        thread = Thread(target=server.serve_forever, args=(0.05,), daemon=True)
        thread.start()
        try:
            report = inspect_server(
                tmp_path,
                'transport = "streamable_http"\n'
                f'url = "http://127.0.0.1:{server.server_port}/mcp"\n',
            )
        finally:
            server.shutdown()
            thread.join()
    assert methods == ["server/discover", "initialize", "notifications/initialized", "tools/list"]
    assert report["protocol_version"] == "2025-11-25"
    assert report["tool_count"] == 0
    assert report["tools"] == []
    assert report["total_schema_bytes"] == len(b"[]")
