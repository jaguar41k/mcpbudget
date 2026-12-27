"""Actual CLI/SDK subprocess tests. All peers and method traces are local synthetic data."""

from __future__ import annotations

import asyncio
import json
import os
import signal
import subprocess
import sys
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import pytest

from mcpbudget import _stability, _stability_collect
from mcpbudget._stability_collect import Series
from mcpbudget._stability_model import Settings
from mcpbudget._stability_report import StabilityReport, build, load_report, render_markdown
from mcpbudget.config import StdioServer
from mcpbudget.models import InspectionError
from mcpbudget.transports import _open_client

ROOT = Path(__file__).resolve().parents[2]
PEER = ROOT / "tests/fixtures/stability_peer.py"
NATIVE = ROOT / "tests/fixtures/stability_native.py"
CLI = Path(sys.executable).with_name("mcpbudget.exe" if os.name == "nt" else "mcpbudget")
MARKER = "STABILITY_" + "CONTROL_MARKER_DO_NOT_DISCLOSE"


def config(
    folder: Path,
    mode: str,
    *,
    timeout: float = 15,
    max_pages: int = 100,
    peer: Path = PEER,
    budgets: str = "",
) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "config.toml"
    path.write_text(
        'version=1\n[server]\ntransport="stdio"\ncommand='
        + json.dumps(sys.executable)
        + "\nargs="
        + json.dumps([str(peer), mode, str(folder)])
        + f"\ntimeout_seconds={timeout}\nmax_pages={max_pages}\n"
        + budgets,
        encoding="utf-8",
    )
    return path


def command(
    folder: Path,
    mode: str,
    *,
    n: int = 2,
    k: int = 1,
    policy: tuple[str, ...] = (),
    timeout: float = 15,
    max_pages: int = 100,
    total: float = 300,
    peer: Path = PEER,
    extra: tuple[str, ...] = (),
    out: bool = False,
) -> tuple[list[str], Path]:
    path = config(folder, mode, timeout=timeout, max_pages=max_pages, peer=peer)
    args = [
        str(CLI),
        "--json",
        "stability",
        "-c",
        str(path),
        "--runs",
        str(n),
        "--in-process",
        str(k),
        "--max-total-seconds",
        str(total),
        *extra,
    ]
    for key in policy:
        args += ["--fail-on", key]
    if out:
        args += ["--output", str(folder / "out.json"), "--markdown", str(folder / "out.md")]
    return args, path


def env() -> dict[str, str]:
    result = dict(
        os.environ,
        PATH=str(CLI.parent) + os.pathsep + os.environ.get("PATH", ""),
        NO_COLOR="1",
        COLUMNS="120",
        PYTHONDONTWRITEBYTECODE="1",
    )
    result.pop("PYTHONPATH", None)
    return result


def call(
    folder: Path, args: list[str], extra_env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[bytes]:
    values = env()
    values.update(extra_env or {})
    return subprocess.run(
        args, cwd=folder, env=values, capture_output=True, timeout=80, check=False
    )


def trace(folder: Path) -> list[list[str]]:
    return [
        p.read_text(encoding="utf-8").splitlines() for p in sorted(folder.glob("process-*.txt"))
    ]


def verify(cp: subprocess.CompletedProcess[bytes], code: int) -> StabilityReport:
    if MARKER.encode() in cp.stdout or MARKER.encode() in cp.stderr:
        raise AssertionError("privacy marker escaped")
    assert cp.returncode == code and not cp.stderr
    result = load_report(cp.stdout)
    assert result.exit_code == code
    assert result.decision == ("pass", "fail", "inconclusive")[code]
    return result


@pytest.mark.parametrize(
    "mode,n,k,policy,code,changed,lists",
    [
        ("stable", 2, 2, (), 0, (), 4),
        ("swap", 2, 2, (), 0, ("order",), 4),
        ("swap", 2, 2, ("order",), 1, ("order",), 4),
        ("late", 3, 1, ("order",), 1, ("membership", "order", "pagination"), 3),
        (
            "late-schema",
            3,
            1,
            ("input_schema",),
            1,
            ("input_schema", "membership", "pagination"),
            3,
        ),
        (
            "inner-schema",
            2,
            3,
            ("input_schema",),
            1,
            ("input_schema", "membership", "pagination"),
            6,
        ),
        ("insert", 2, 1, ("order",), 0, ("membership", "pagination"), 2),
        (
            "membership-order",
            2,
            1,
            ("order", "membership"),
            1,
            ("membership", "order", "pagination"),
            2,
        ),
        ("inner", 2, 2, ("order",), 1, ("order",), 4),
        ("fresh", 2, 2, ("order",), 1, ("order",), 4),
        ("both", 2, 2, ("order",), 1, ("order",), 4),
        ("singleton-common", 3, 1, ("order",), 2, ("membership",), 3),
        ("no-common", 2, 1, ("description",), 2, ("membership",), 2),
        ("empty", 2, 1, (), 0, (), 2),
        ("empty", 2, 1, ("order",), 2, (), 2),
        ("null", 2, 1, ("description",), 1, ("description",), 2),
        ("empty-description", 2, 1, ("description",), 1, ("description",), 2),
        ("empty-output", 2, 1, ("output_schema",), 1, ("output_schema",), 2),
        ("falsy", 2, 1, ("tool_metadata",), 1, ("tool_metadata",), 2),
        ("true-one", 2, 1, ("input_schema",), 1, ("input_schema",), 2),
        ("keys", 2, 1, ("input_schema",), 0, (), 2),
        ("enum-order", 2, 1, ("input_schema",), 1, ("input_schema",), 2),
        ("wire-only", 2, 1, (), 0, (), 2),
        ("title", 2, 1, ("tool_metadata",), 1, ("tool_metadata",), 2),
        ("result-meta", 2, 1, ("tool_metadata",), 0, ("result_metadata",), 2),
        ("ttl", 3, 2, (), 0, ("cache_metadata",), 6),
        ("scope", 2, 1, (), 0, ("cache_metadata",), 2),
        ("instructions", 2, 1, (), 0, ("server_metadata",), 2),
        ("partition", 2, 1, (), 0, ("pagination",), 4),
        ("empty-cursor", 3, 2, (), 0, (), 12),
        ("repeat-cursor", 2, 1, (), 0, (), 6),
        ("cursor-only", 2, 1, (), 0, (), 4),
        ("legacy", 2, 2, (), 0, (), 4),
        ("legacy-swap", 2, 1, ("order",), 1, ("order",), 2),
        ("version", 2, 1, (), 0, ("server_metadata",), 2),
    ],
)
def test_actual_sdk_catalog_cases(
    tmp_path: Path,
    mode: str,
    n: int,
    k: int,
    policy: tuple[str, ...],
    code: int,
    changed: tuple[str, ...],
    lists: int,
) -> None:
    args, _ = command(tmp_path, mode, n=n, k=k, policy=policy, out=True)
    (tmp_path / "out.json").write_bytes(b"old-json")
    (tmp_path / "out.md").write_bytes(b"old-md")
    cp = call(tmp_path, args)
    doc = verify(cp, code)
    assert {key for key, group in doc.dimensions.items() if group.status == "changed"} == set(
        changed
    )
    methods = trace(tmp_path)
    assert len(methods) == n and sum(row.count("tools/list") for row in methods) == lists
    assert all(row.count("server/discover") == 1 and "tools/call" not in row for row in methods)
    if mode.startswith("legacy"):
        assert doc.method.protocol_versions == ["2025-11-25"]
        assert all(
            row.count("initialize") == 1 and row.count("notifications/initialized") == 1
            for row in methods
        )
        assert doc.dimensions["cache_metadata"].status == "not_assessed"
    else:
        assert doc.method.protocol_versions == ["2026-07-28"]
    assert doc.completeness.pages_requested == doc.completeness.pages_received == lists
    assert doc.completeness.traversals.completed == n * k
    if code in (0, 1):
        assert (tmp_path / "out.json").read_bytes() == cp.stdout
        assert (tmp_path / "out.md").read_text(encoding="utf-8") == render_markdown(doc)
    else:
        assert (tmp_path / "out.json").read_bytes() == b"old-json" and (
            tmp_path / "out.md"
        ).read_bytes() == b"old-md"


@pytest.mark.parametrize(
    "mode,n,k,reason,lists,changed",
    [
        ("no-tools", 2, 1, "no_tools_capability", 0, ()),
        ("input-required", 2, 1, "input_required", 2, ()),
        ("unknown-result", 2, 1, "unknown_result", 2, ()),
        ("invalid-sdk", 2, 1, "transport", 2, ()),
        ("unsafe-name", 2, 1, "unsafe_tool_name", 2, ()),
        ("unique-pages", 2, 1, "page_limit", 6, ()),
        ("endless-duplicate", 3, 1, "duplicate_tool", 6, ()),
        ("partial-error", 3, 1, "transport", 6, ()),
        ("crash", 3, 1, "transport", 6, ()),
        ("dup-last", 3, 2, "duplicate_tool", 12, ("order",)),
        ("protocol-mix", 3, 1, "protocol_mismatch", 3, ("order",)),
        ("secret-fields", 3, 1, "transport", 3, ("description", "server_metadata")),
    ],
)
def test_actual_sdk_incomplete(
    tmp_path: Path, mode: str, n: int, k: int, reason: str, lists: int, changed: tuple[str, ...]
) -> None:
    args, _ = command(
        tmp_path, mode, n=n, k=k, max_pages=3 if mode == "unique-pages" else 100, out=True
    )
    (tmp_path / "out.md").write_bytes(b"old-pass")
    result = verify(call(tmp_path, args), 2)
    assert reason in result.completeness.reasons and not result.completeness.complete
    assert {key for key, group in result.dimensions.items() if group.status == "changed"} == set(
        changed
    )
    assert sum(row.count("tools/list") for row in trace(tmp_path)) == lists
    assert all("tools/call" not in row for row in trace(tmp_path))
    assert (tmp_path / "out.md").read_bytes() == b"old-pass" and not (
        tmp_path / "out.json"
    ).exists()


@pytest.mark.parametrize("mode,code", [("big-exact", 0), ("big-plus", 2)])
def test_live_catalog_size_boundary(tmp_path: Path, mode: str, code: int) -> None:
    args, _ = command(tmp_path, mode)
    doc = verify(call(tmp_path, args), code)
    assert len(trace(tmp_path)) == 2
    if code == 0:
        assert doc.completeness.bytes_consumed == 2 * 4 * 1024 * 1024
    else:
        assert doc.completeness.reasons == ["catalog_limit"]


@pytest.mark.parametrize("mode,changed", [("stable", False), ("swap", True), ("inner", True)])
def test_official_sdk_on_both_sides(tmp_path: Path, mode: str, changed: bool) -> None:
    args, _ = command(tmp_path, mode, n=2, k=2, policy=("order",), peer=NATIVE)
    doc = verify(call(tmp_path, args), int(changed))
    assert doc.method.protocol_versions == ["2026-07-28"]
    assert sum(row.count("tools/list") for row in trace(tmp_path)) == 4
    assert all("tools/call" not in row for row in trace(tmp_path))
    assert (doc.dimensions["order"].status == "changed") is changed


@pytest.mark.parametrize(
    "extra",
    [
        ("--runs", "1"),
        ("--runs", "2.0"),
        ("--in-process", "0"),
        ("--profile", "unknown"),
        ("--assume-swap-probability", "NaN"),
        ("--assume-swap-probability", "1"),
        ("--max-total-seconds", "inf"),
        ("--fail-on", "key_order"),
        ("--fail-on", "server_metadata"),
        ("--runs=3",),
        ("--in-process=2",),
        ("--unknown-" + MARKER,),
    ],
)
def test_bad_flags_start_nothing(tmp_path: Path, extra: tuple[str, ...]) -> None:
    args, _ = command(tmp_path, "stable", extra=extra)
    cp = call(tmp_path, args)
    if MARKER.encode() in cp.stdout + cp.stderr:
        raise AssertionError("usage leaked marker")
    assert cp.returncode == 2 and not cp.stderr and "error" in json.loads(cp.stdout)
    assert not trace(tmp_path)


def test_option_grammar_precedence_and_literal_json(tmp_path: Path) -> None:
    folder = tmp_path / "good"
    path = config(folder, "stable")
    cp = call(
        folder,
        [
            str(CLI),
            "stability",
            "--runs=2",
            "--in-process=1",
            "--profile",
            "deep",
            "--json",
            "-c" + str(path),
            "--fail-on",
            "order",
            "--fail-on=order",
        ],
    )
    doc = verify(cp, 0)
    assert (doc.method.runs, doc.method.in_process) == (2, 1) and doc.policy.fail_on == ["order"]
    folder = tmp_path / "duplicate"
    path = config(folder, "stable")
    cp = call(folder, [str(CLI), "--json", "stability", "-c", str(path), "--config", str(path)])
    assert cp.returncode == 2 and not trace(folder) and "error" in json.loads(cp.stdout)
    cp = call(folder, [str(CLI), "stability", "-c", "--json"])
    assert cp.returncode == 2 and not cp.stdout and b"MCPBudget [" in cp.stderr
    cp = call(folder, [str(CLI), "--json", "stability", "-c", "--json"])
    assert cp.returncode == 2 and not cp.stderr and "error" in json.loads(cp.stdout)


@pytest.mark.parametrize(
    "bad",
    [
        ("version = true", "config"),
        ("version = 1.0", "config"),
        ("version=1\n[stability]\nruns=3", "config"),
        ('version=1\n[server]\ntransport="streamable_http"\nurl="http://127.0.0.1:9"', "config"),
        ('version=1\n[server]\ntransport="stdio"\ncommand="python"\nargs=[["x"]]', "config"),
    ],
)
def test_bad_config_no_start(tmp_path: Path, bad: tuple[str, str]) -> None:
    path = tmp_path / "config.toml"
    path.write_text(bad[0])
    cp = call(tmp_path, [str(CLI), "--json", "stability", "-c", str(path)])
    assert (
        cp.returncode == 2
        and json.loads(cp.stdout)["error"]["code"] == bad[1]
        and not trace(tmp_path)
    )


def test_actual_path_collisions(tmp_path: Path) -> None:
    peer = tmp_path / "Peer.py"
    peer.write_bytes(PEER.read_bytes())
    before = peer.read_bytes()
    path = config(tmp_path, "stable", peer=peer)
    aliased = tmp_path / "hard"
    aliased.hardlink_to(peer)
    alias = tmp_path / "alias"
    alias.symlink_to(peer)
    (tmp_path / "sub").mkdir()
    for target in (
        peer,
        aliased,
        alias,
        tmp_path / "peer.py",
        tmp_path / "sub" / ".." / "Peer.py",
        tmp_path,
    ):
        cp = call(
            tmp_path, [str(CLI), "--json", "stability", "-c", str(path), "--output", str(target)]
        )
        assert cp.returncode == 2 and "error" in json.loads(cp.stdout) and not trace(tmp_path)
    cp = call(
        tmp_path,
        [
            str(CLI),
            "--json",
            "stability",
            "-c",
            str(path),
            "--output",
            str(tmp_path / "same"),
            "--markdown",
            str(tmp_path / "same"),
        ],
    )
    assert cp.returncode == 2 and not trace(tmp_path)
    assert peer.read_bytes() == before


def _gone(folder: Path) -> None:
    if os.name == "nt":
        return
    for p in folder.glob("pid-*.txt"):
        pid = int(p.read_text())
        with pytest.raises(ProcessLookupError):
            os.kill(pid, 0)


@pytest.mark.skipif(os.name == "nt", reason="POSIX direct-child liveness test")
@pytest.mark.parametrize(
    "mode,expected",
    [
        ("timeout-handshake", "process_timeout"),
        ("timeout-page", "process_timeout"),
        ("late-timeout", "process_timeout"),
    ],
)
def test_timeout_and_direct_cleanup(tmp_path: Path, mode: str, expected: str) -> None:
    n = 3 if mode == "late-timeout" else 2
    args, _ = command(tmp_path, mode, n=n, k=1, timeout=0.7, total=30)
    doc = verify(call(tmp_path, args), 2)
    assert expected in doc.completeness.reasons
    if mode == "late-timeout":
        assert doc.dimensions["order"].status == "changed"
    assert len(trace(tmp_path)) == n
    _gone(tmp_path)


@pytest.mark.skipif(os.name == "nt", reason="POSIX SIGINT and direct-child liveness")
def test_total_deadline_and_user_cancellation(tmp_path: Path) -> None:
    folder = tmp_path / "deadline"
    args, _ = command(folder, "timeout-handshake", n=3, timeout=30, total=1)
    doc = verify(call(folder, args), 2)
    assert doc.completeness.reasons == ["total_deadline"] and len(trace(folder)) == 1
    assert doc.completeness.processes.not_started == 2 and doc.timing.total_seconds >= 1
    _gone(folder)
    folder = tmp_path / "cancel"
    args, _ = command(folder, "timeout-page", n=3, timeout=30, total=60)
    with subprocess.Popen(
        args, cwd=folder, env=env(), stdout=subprocess.PIPE, stderr=subprocess.PIPE
    ) as process:
        try:
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline and not any(
                row.count("tools/list") >= 2 for row in trace(folder)
            ):
                time.sleep(0.03)
            assert any(row.count("tools/list") >= 2 for row in trace(folder))
            process.send_signal(signal.SIGINT)
            stdout, stderr = process.communicate(timeout=15)
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
        doc = verify(subprocess.CompletedProcess(args, process.returncode, stdout, stderr), 2)
    assert (
        "cancelled" in doc.completeness.reasons
        and "process_timeout" not in doc.completeness.reasons
    )
    assert len(trace(folder)) == 1
    _gone(folder)


def test_first_start_failure_late_pair(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls = 0

    @asynccontextmanager
    async def open_maybe(server: StdioServer, on_started: Any = None) -> Any:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise OSError("synthetic start failure")
        async with _open_client(server, on_started) as client:
            yield client

    monkeypatch.setattr(_stability_collect, "_open_client", open_maybe)
    server = StdioServer(
        transport="stdio", command=sys.executable, args=[str(PEER), "swap", str(tmp_path)]
    )
    series = Series(Settings.resolve("quick", 3, 1, 30, ["order"], None), server)
    asyncio.run(series.collect())
    doc = build(series)
    assert doc.exit_code == 2 and doc.dimensions["order"].status == "changed"
    assert doc.completeness.not_started_processes == [1]
    assert doc.completeness.failures[0].reason == "transport"
    assert len(trace(tmp_path)) == 2
    witnesses = doc.dimensions["order"].examples
    assert all(e.left.process == 2 and e.right.process == 3 for e in witnesses)


def test_second_atomic_replace_failure(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = config(tmp_path, "stable")
    output = tmp_path / "out.json"
    markdown = tmp_path / "out.md"
    output.write_bytes(b"old-json")
    markdown.write_bytes(b"old-md")
    real_replace = os.replace

    def replace(src: Any, dst: Any) -> None:
        if Path(dst) == markdown:
            raise OSError("synthetic failure")
        real_replace(src, dst)

    monkeypatch.setattr(os, "replace", replace)
    with pytest.raises(InspectionError, match="JSON was already replaced"):
        _stability.run(path, Settings.resolve("quick", 2, 1, 30, [], None), output, markdown)
    assert load_report(output.read_bytes()).exit_code == 0
    assert markdown.read_bytes() == b"old-md" and not list(tmp_path.glob(".mcpbudget-*.tmp"))


def test_stability_cold_tokenizer(tmp_path: Path) -> None:
    cache = tmp_path / "cold"
    cache.mkdir()
    args, _ = command(tmp_path, "stable")
    result = verify(call(tmp_path, args, {"TIKTOKEN_CACHE_DIR": str(cache)}), 0)
    assert result.completeness.traversals.completed == 2 and not list(cache.iterdir())


@pytest.mark.parametrize(
    "mode,policy,code", [("stable", (), 0), ("swap", ("order",), 1), ("partial", ("order",), 2)]
)
def test_job_summary_actual_process(
    tmp_path: Path, mode: str, policy: tuple[str, ...], code: int
) -> None:
    path = config(tmp_path, mode)
    summary = tmp_path / "github-summary.md"
    summary.write_bytes(b"prior\n")
    args = [
        sys.executable,
        str(ROOT / "scripts/stability_job_summary.py"),
        str(CLI),
        "stability",
        "-c",
        str(path),
        "--runs",
        "3",
        "--in-process",
        "2",
    ]
    for key in policy:
        args += ["--fail-on", key]
    result = call(tmp_path, args, {"GITHUB_STEP_SUMMARY": str(summary)})
    assert result.returncode == code
    if code in (0, 1):
        doc = load_report(result.stdout)
        assert doc.exit_code == code
        assert summary.read_bytes() == b"prior\n" + render_markdown(doc).encode()
    else:
        assert summary.read_bytes() == b"prior\n"
        assert load_report(result.stdout).exit_code == 2


def test_mixed_unassessed_and_violated_policy(tmp_path: Path) -> None:
    args, _ = command(tmp_path, "singleton-common", n=3, policy=("order", "membership"))
    report = verify(call(tmp_path, args), 2)
    assert report.policy.fail_on == ["membership", "order"]
    assert report.policy.violations == ["membership"] and report.policy.unassessed == ["order"]
    assert report.observation == "change_observed" and report.completeness.complete


@pytest.mark.parametrize("phase", ["render", "json-before", "json-after", "md-before", "md-after"])
def test_cli_late_output_cancellation(tmp_path: Path, phase: str) -> None:
    path = config(tmp_path, "stable")
    output = tmp_path / "out.json"
    markdown = tmp_path / "out.md"
    output.write_bytes(b"old-json")
    markdown.write_bytes(b"old-md")
    # Inject a cancellation at actual CLI output, after the real SDK observations.
    # The after-replace controls prove the diagnostic does not claim rollback.
    source = """
import sys
from mcpbudget import _stability
from mcpbudget.cli import app
phase=sys.argv[1]
real=_stability.atomic_write_bytes
if phase=='render':
    def interrupted(*args,**kwargs): raise KeyboardInterrupt
    _stability.render_markdown=interrupted
else:
    def write(path,raw,**kwargs):
        affected=path.suffix==('.json' if phase.startswith('json-') else '.md')
        if affected and phase.endswith('-before'): raise KeyboardInterrupt
        real(path,raw,**kwargs)
        if affected and phase.endswith('-after'): raise KeyboardInterrupt
    _stability.atomic_write_bytes=write
sys.argv=['mcpbudget',*sys.argv[2:]]
app()
"""
    argv = [
        sys.executable,
        "-I",
        "-c",
        source,
        phase,
        "--json",
        "stability",
        "-c",
        str(path),
        "--runs",
        "2",
        "--in-process",
        "1",
        "--output",
        str(output),
        "--markdown",
        str(markdown),
    ]
    cp = call(tmp_path, argv)
    assert cp.returncode == 2 and not cp.stderr
    error = json.loads(cp.stdout)["error"]
    assert error["code"] == "cancelled" and len(trace(tmp_path)) == 2
    if phase in ("render", "json-before"):
        assert output.read_bytes() == b"old-json" and markdown.read_bytes() == b"old-md"
    elif phase == "json-after":
        assert (
            load_report(output.read_bytes()).exit_code == 0 and markdown.read_bytes() == b"old-md"
        )
    elif phase == "md-before":
        assert (
            load_report(output.read_bytes()).exit_code == 0 and markdown.read_bytes() == b"old-md"
        )
    else:
        assert load_report(output.read_bytes()).exit_code == 0
        assert markdown.read_bytes().endswith(b"<!-- mcpbudget:stability-complete -->\n")
    if phase.startswith("md-"):
        assert "JSON was already replaced" in error["message"]
        assert "Markdown replacement was interrupted" in error["message"]
    elif phase.startswith("json-"):
        assert "JSON replacement was interrupted" in error["message"]
        assert "Markdown was not attempted" in error["message"]
    else:
        assert (
            "JSON was not attempted" in error["message"]
            and "Markdown was not attempted" in error["message"]
        )
    assert not list(tmp_path.glob(".mcpbudget-*.tmp"))
