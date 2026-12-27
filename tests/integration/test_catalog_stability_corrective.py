"""Public CLI and CI stream-contract regressions for independent findings IA6-01/02."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from mcpbudget._stability_report import json_bytes, load_report, render_markdown
from tests.cli_help import visible_help
from tests.integration.test_catalog_stability_cli import (
    CLI,
    ROOT,
    call,
    command,
    config,
    env,
    trace,
)

_ENCODINGS = ("utf-8", "cp1251", "cp1252", "ascii")
_CASES = (
    ("stable", (), 2, 0),
    ("swap", (), 2, 0),
    ("swap", ("order",), 2, 1),
    ("dup-last", ("order",), 3, 2),
)


@pytest.mark.parametrize("encoding", _ENCODINGS)
@pytest.mark.parametrize("mode,policy,n,code", _CASES)
@pytest.mark.parametrize("save", [False, True])
def test_text_exit_and_witnesses_in_redirected_encodings(
    tmp_path: Path, encoding: str, mode: str, policy: tuple[str, ...], n: int, code: int, save: bool
) -> None:
    args, _ = command(tmp_path, mode, n=n, k=2, policy=policy, out=save)
    args.remove("--json")
    if save:
        (tmp_path / "out.json").write_bytes(b"old-json")
        (tmp_path / "out.md").write_bytes(b"old-md")
    result = call(tmp_path, args, {"PYTHONIOENCODING": encoding})
    assert result.returncode == code and not result.stderr
    output = result.stdout.decode(encoding)
    assert f"exit {code}" in output
    if mode != "stable":
        assert "Change observed:" in output and "relative_order" in output
    if save and code != 2:
        report = load_report((tmp_path / "out.json").read_bytes())
        assert report.exit_code == code
        assert (tmp_path / "out.md").read_bytes() == render_markdown(report).encode()
    elif save:
        assert (tmp_path / "out.json").read_bytes() == b"old-json"
        assert (tmp_path / "out.md").read_bytes() == b"old-md"
    else:
        assert not (tmp_path / "out.json").exists()


@pytest.mark.parametrize("newline", ["\n", "\r\n"])
@pytest.mark.parametrize("encoding", ["utf-8", "cp1251", "cp1252", "ascii", "utf-16"])
@pytest.mark.parametrize("global_json", [True, False])
@pytest.mark.parametrize("mode,policy,n,code", [_CASES[0], _CASES[2], _CASES[3]])
def test_json_bytes_are_canonical_regardless_of_text_wrapper(
    tmp_path: Path,
    newline: str,
    encoding: str,
    global_json: bool,
    mode: str,
    policy: tuple[str, ...],
    n: int,
    code: int,
) -> None:
    args, _ = command(tmp_path, mode, n=n, k=2, policy=policy, out=True)
    if not global_json:
        args.remove("--json")
        args.append("--json")
    (tmp_path / "out.json").write_bytes(b"old-json")
    source = (
        f"import sys;sys.stdout.reconfigure(encoding={encoding!r},newline={newline!r});"
        "from mcpbudget.cli import app;app()"
    )
    result = call(tmp_path, [sys.executable, "-c", source, *args[1:]])
    assert result.returncode == code and not result.stderr
    report = load_report(result.stdout)
    assert result.stdout == json_bytes(report) and b"\r" not in result.stdout
    assert report.exit_code == code
    if code != 2:
        assert result.stdout == (tmp_path / "out.json").read_bytes()
        assert (tmp_path / "out.md").read_bytes() == render_markdown(report).encode()
    else:
        assert (tmp_path / "out.json").read_bytes() == b"old-json"
        assert not (tmp_path / "out.md").exists()


@pytest.mark.parametrize("encoding", _ENCODINGS)
@pytest.mark.parametrize("json_flag", ["none", "global", "local"])
@pytest.mark.parametrize("usage", [False, True])
def test_prelaunch_failures_are_safe(
    tmp_path: Path, encoding: str, json_flag: str, usage: bool
) -> None:
    path = config(tmp_path, "stable")
    args = ["stability", "-c", str(path), "--runs", "one" if usage else "1"]
    if json_flag == "global":
        args.insert(0, "--json")
    elif json_flag == "local":
        args.append("--json")
    # Explicit strict wrapper avoids the locale-dependent Click ASCII fallback.
    source = (
        "import sys;"
        f"sys.stdout.reconfigure(encoding={encoding!r},newline='\\r\\n',errors='strict');"
        f"sys.stderr.reconfigure(encoding={encoding!r},errors='strict');"
        "from mcpbudget.cli import app;app()"
    )
    result = call(tmp_path, [sys.executable, "-c", source, *args])
    assert result.returncode == 2 and not trace(tmp_path)
    if json_flag != "none":
        assert not result.stderr and b"\r" not in result.stdout
        assert json.loads(result.stdout)["error"]["code"] == ("usage" if usage else "config")
    else:
        assert not result.stdout and b"MCPBudget [" in result.stderr
        assert b"Traceback" not in result.stderr
        result.stderr.decode(encoding)


@pytest.mark.parametrize("newline", ["\n", "\r\n"])
@pytest.mark.parametrize("prior", [False, True])
@pytest.mark.parametrize("mode,policy,n,code", [_CASES[0], _CASES[2], _CASES[3]])
def test_real_ci_adapter_exact_stream_and_summary(
    tmp_path: Path, newline: str, prior: bool, mode: str, policy: tuple[str, ...], n: int, code: int
) -> None:
    path = config(tmp_path, mode)
    summary = tmp_path / "summary.md"
    if prior:
        summary.write_bytes(b"prior\n")
    wrapper = (
        f"import sys;sys.stdout.reconfigure(newline={newline!r});"
        "from mcpbudget.cli import app;app()"
    )
    cmd = [
        sys.executable,
        str(ROOT / "scripts/stability_job_summary.py"),
        sys.executable,
        "-c",
        wrapper,
        "stability",
        "-c",
        str(path),
        "--runs",
        str(n),
        "--in-process",
        "2",
    ]
    for rule in policy:
        cmd += ["--fail-on", rule]
    result = call(tmp_path, cmd, {"GITHUB_STEP_SUMMARY": str(summary)})
    assert result.returncode == code
    report = load_report(result.stdout)
    assert result.stdout == json_bytes(report)
    assert report.exit_code == code
    if code != 2:
        assert not result.stderr
        assert (
            summary.read_bytes()
            == (b"prior\n" if prior else b"") + render_markdown(report).encode()
        )
    elif prior:
        assert summary.read_bytes() == b"prior\n"
    else:
        assert not summary.exists()


@pytest.mark.skipif(os.name == "nt", reason="POSIX pipe failure; no native Windows claim")
@pytest.mark.parametrize("mode,policy,n,code", [_CASES[1], _CASES[2], _CASES[3]])
@pytest.mark.parametrize("as_json", [False, True])
def test_closed_stdout_is_error_not_policy_failure(
    tmp_path: Path, mode: str, policy: tuple[str, ...], n: int, code: int, as_json: bool
) -> None:
    args, _ = command(tmp_path, mode, n=n, k=2, policy=policy, out=True)
    if not as_json:
        args.remove("--json")
    (tmp_path / "out.json").write_bytes(b"old-json")
    (tmp_path / "out.md").write_bytes(b"old-md")
    with subprocess.Popen(
        args, cwd=tmp_path, env=env(), stdout=subprocess.PIPE, stderr=subprocess.PIPE
    ) as p:
        assert p.stdout is not None and p.stderr is not None
        p.stdout.close()
        diagnostic = p.stderr.read()
        assert p.wait(timeout=45) == 2
    assert b"stdout" in diagnostic and b"Traceback" not in diagnostic
    if code != 2:
        assert load_report((tmp_path / "out.json").read_bytes()).exit_code == code
        assert b"JSON was already replaced" in diagnostic
        assert b"Markdown was already replaced" in diagnostic
    else:
        assert (tmp_path / "out.json").read_bytes() == b"old-json"
        assert (tmp_path / "out.md").read_bytes() == b"old-md"
        assert b"already replaced" not in diagnostic


@pytest.mark.skipif(os.name == "nt", reason="POSIX local partial-write fixture")
@pytest.mark.parametrize("mode", ["short-ok", "partial-error", "partial-cancel", "zero"])
def test_partial_stdout_does_not_append_second_json_or_claim_pass(
    tmp_path: Path, mode: str
) -> None:
    args, _ = command(tmp_path, "swap", policy=("order",), out=True)
    code = r"""
import io,os,sys
from mcpbudget.cli import app
mode=sys.argv[1]
class Raw(io.RawIOBase):
    def __init__(self): self.started=False
    def writable(self): return True
    def write(self,data):
        if mode=='zero': return 0
        if self.started and mode=='partial-error': raise OSError('PRIVATE_STREAM_CANARY')
        if self.started and mode=='partial-cancel': raise KeyboardInterrupt
        self.started=True
        return os.write(1,bytes(data[:17]))
sys.stdout=io.TextIOWrapper(io.BufferedWriter(Raw()),encoding='ascii',newline='\r\n')
sys.argv=['mcpbudget',*sys.argv[2:]]
app()
"""
    result = call(tmp_path, [sys.executable, "-c", code, mode, *args[1:]])
    saved = (tmp_path / "out.json").read_bytes()
    assert load_report(saved).exit_code == 1
    if mode == "short-ok":
        assert result.returncode == 1 and not result.stderr and result.stdout == saved
    else:
        assert result.returncode == 2 and result.stdout == (b"" if mode == "zero" else saved[:17])
        assert b"stdout" in result.stderr
        assert b"JSON was already replaced" in result.stderr
        assert b"Markdown was already replaced" in result.stderr
        assert b"PRIVATE_STREAM_CANARY" not in result.stderr and b"Traceback" not in result.stderr


def test_pre_observation_cancellation_is_not_tyler_abort(tmp_path: Path) -> None:
    args, _ = command(tmp_path, "stable", out=True)
    code = (
        "from mcpbudget._stability_model import Settings\n"
        "from mcpbudget.cli import app\n"
        "def cancel(*args,**kwargs): raise KeyboardInterrupt\n"
        "Settings.resolve=cancel\napp()"
    )
    result = call(tmp_path, [sys.executable, "-c", code, *args[1:]])
    assert result.returncode == 2 and not result.stderr and not trace(tmp_path)
    assert json.loads(result.stdout)["error"]["code"] == "cancelled"
    assert not (tmp_path / "out.json").exists()


@pytest.mark.skipif(os.name == "nt", reason="POSIX pipe failure; no native Windows claim")
def test_adapter_stdout_failure_cannot_append_summary(tmp_path: Path) -> None:
    path = config(tmp_path, "stable")
    summary = tmp_path / "summary.md"
    summary.write_bytes(b"prior\n")
    args = [
        sys.executable,
        str(ROOT / "scripts/stability_job_summary.py"),
        str(CLI),
        "stability",
        "-c",
        str(path),
        "--runs",
        "2",
        "--in-process",
        "1",
    ]
    with subprocess.Popen(
        args,
        cwd=tmp_path,
        env={**env(), "GITHUB_STEP_SUMMARY": str(summary)},
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    ) as p:
        assert p.stdout is not None and p.stderr is not None
        p.stdout.close()
        diagnostic = p.stderr.read()
        assert p.wait(timeout=45) == 2
    assert b"stdout" in diagnostic and b"Traceback" not in diagnostic
    assert summary.read_bytes() == b"prior\n"


@pytest.mark.parametrize("encoding", _ENCODINGS)
def test_stability_help_is_readable_without_unicode_terminal(tmp_path: Path, encoding: str) -> None:
    result = call(tmp_path, [str(CLI), "stability", "--help"], {"PYTHONIOENCODING": encoding})
    assert result.returncode == 0 and not result.stderr
    # Rich can use an ASCII layout or a UTF-8 layout according to terminal support;
    # all stability option descriptions themselves are encoding-safe.
    help_text = visible_help(result.stdout.decode(encoding))
    assert "--runs" in help_text and "--in-process" in help_text


@pytest.mark.skipif(sys.platform != "linux", reason="Linux /dev/full sink")
def test_stdout_full_device_does_not_replace_error_exit_at_shutdown(tmp_path: Path) -> None:
    args, _ = command(tmp_path, "swap", policy=("order",), out=True)
    with Path("/dev/full").open("wb") as stream:
        result = subprocess.run(
            args,
            cwd=tmp_path,
            env=env(),
            stdout=stream,
            stderr=subprocess.PIPE,
            timeout=45,
            check=False,
        )
    assert result.returncode == 2 and b"stdout" in result.stderr
    assert b"JSON was already replaced" in result.stderr and b"Traceback" not in result.stderr
    assert load_report((tmp_path / "out.json").read_bytes()).exit_code == 1


def test_cancel_after_files_saved_before_stdout_boundary(tmp_path: Path) -> None:
    args, _ = command(tmp_path, "swap", policy=("order",), out=True)
    source = (
        "from mcpbudget import _stability_output\n"
        "from mcpbudget.cli import app\n"
        "def cancel(*args,**kwargs): raise KeyboardInterrupt\n"
        "_stability_output.emit_stdout=cancel\napp()"
    )
    result = call(tmp_path, [sys.executable, "-c", source, *args[1:]])
    assert result.returncode == 2 and not result.stdout
    assert b"JSON was already replaced" in result.stderr
    assert b"Markdown was already replaced" in result.stderr
    assert load_report((tmp_path / "out.json").read_bytes()).exit_code == 1


@pytest.mark.skipif(os.name == "nt", reason="POSIX pipe failure; no native Windows claim")
def test_help_delivery_failure_is_not_exit_one(tmp_path: Path) -> None:
    with subprocess.Popen(
        [str(CLI), "stability", "--help"],
        cwd=tmp_path,
        env=env(),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    ) as p:
        assert p.stdout is not None and p.stderr is not None
        p.stdout.close()
        diagnostic = p.stderr.read()
        assert p.wait(timeout=45) == 2
    assert b"could not complete its output" in diagnostic and b"Traceback" not in diagnostic
