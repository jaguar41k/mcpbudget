"""Black-box CLI contract tests for parse-time and runtime JSON diagnostics."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
CLI = Path(sys.executable).with_name("mcpbudget.exe" if os.name == "nt" else "mcpbudget")


def run(*args: str) -> subprocess.CompletedProcess[str]:
    path = os.pathsep.join((str(CLI.parent), os.environ.get("PATH", "")))
    return subprocess.run(
        [CLI, *args],
        cwd=ROOT,
        capture_output=True,
        encoding="utf-8",
        timeout=30,
        env={**os.environ, "PATH": path},
    )


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (("inspect", "--json"), "Missing required argument or option."),
        (("check", "-c", "examples/demo.toml", "--json"), "Missing required argument or option."),
        (("workload", "check", "--json"), "Missing required argument or option."),
        (("--json", "unknown-private-command"), "Unknown command or invalid arguments."),
        (("unknown-private-command", "--json"), "Unknown command or invalid arguments."),
        (
            ("workload", "unknown-private-command", "--json"),
            "Unknown command or invalid arguments.",
        ),
        (("inspect", "--config", "my-private-path", "--private-flag", "--json"), "Unknown option."),
        (("workload", "run", "--private-flag", "--json"), "Unknown option."),
        (("inspect", "--json", "--config"), "An option is missing a value or does not take one."),
        (
            ("inspect", "--json", "--json=secret"),
            "An option is missing a value or does not take one.",
        ),
        (
            ("inspect", "--json", "-c", "examples/demo.toml", "private-extra"),
            "Unknown command or invalid arguments.",
        ),
        (("workload", "--json", "check"), "Missing required argument or option."),
        (("--json", "workload", "check"), "Missing required argument or option."),
        (("inspect", "--json", "--json"), "Missing required argument or option."),
    ],
)
def test_usage_error_is_a_single_safe_document(args: tuple[str, ...], message: str) -> None:
    result = run(*args)
    assert result.returncode == 2, result
    assert result.stderr == ""
    assert len(result.stdout.splitlines()) == 1
    assert json.loads(result.stdout) == {"error": {"code": "usage", "message": message}}
    assert "private" not in result.stdout.lower()
    assert "secret" not in result.stdout.lower()


@pytest.mark.parametrize(
    "args",
    [
        ("inspect",),
        ("inspect", "--config", "--json"),
        ("inspect", "--config=--json"),
        ("inspect", "-c--json"),
        ("inspect", "--config", "filename-contains--json"),
        ("inspect", "--config", "name", "--", "--json"),
        ("diff", "--", "--json", "missing"),
    ],
)
def test_literal_or_value_is_not_a_json_request(args: tuple[str, ...]) -> None:
    result = run(*args)
    assert result.returncode == 2, result
    assert not result.stdout
    assert result.stderr
    assert "Traceback" not in result.stderr


@pytest.mark.parametrize(
    "args",
    [
        ("--help",),
        ("--version",),
        ("inspect", "--help"),
        ("workload", "check", "--help"),
        ("--json", "--version"),
        ("--json", "workload", "check", "--help"),
        ("inspect", "--json", "--help"),
    ],
)
def test_help_and_version_remain_human_readable(args: tuple[str, ...]) -> None:
    result = run(*args)
    assert result.returncode == 0, result
    assert result.stdout.strip()
    assert not result.stdout.lstrip().startswith("{")
    assert result.stderr == ""


@pytest.mark.parametrize(
    "args",
    [
        ("inspect", "-c", "examples/no-such-config.toml", "--json"),
        ("--json", "inspect", "-c", "examples/no-such-config.toml"),
        ("workload", "--json", "run", "-c", "examples/workload-gate.toml"),
    ],
)
def test_domain_errors_keep_the_existing_envelope(args: tuple[str, ...]) -> None:
    result = run(*args)
    assert result.returncode == 2, result
    assert result.stderr == ""
    assert set(json.loads(result.stdout)["error"]) == {"code", "message"}
    assert json.loads(result.stdout)["error"]["code"] != "usage"


@pytest.mark.parametrize(
    "args",
    [
        ("inspect", "--json", "--config", "examples/demo.toml"),
        ("--json", "inspect", "-c", "examples/demo.toml"),
        ("inspect", "-c", "examples/demo.toml", "--json", "--json"),
        ("--json", "inspect", "-cexamples/demo.toml"),
    ],
)
def test_success_json_and_repeat_flags(args: tuple[str, ...]) -> None:
    result = run(*args)
    assert result.returncode == 0, result
    assert result.stderr == ""
    assert json.loads(result.stdout)["tool_count"] > 0


@pytest.mark.parametrize(
    "args",
    [
        ("--json",),
        ("--json", "workload"),
        ("workload", "--json"),
        ("--json", "--json", "workload"),
        ("workload", "--json", "--json"),
        ("--json", "--", "workload"),
        ("--", "workload", "--json"),
    ],
)
def test_missing_subcommand_is_json_only(args: tuple[str, ...]) -> None:
    result = run(*args)
    assert result.returncode == 2, result
    assert result.stderr == ""
    assert len(result.stdout.splitlines()) == 1
    error = json.loads(result.stdout)["error"]
    assert error["code"] == "usage"
    assert error["message"]


@pytest.mark.parametrize(
    ("args", "code"),
    [
        ((), 2),
        (("workload",), 2),
        (("--json", "workload", "--help"), 0),
        (("workload", "--json", "--help"), 0),
    ],
)
def test_group_help_remains_visible(args: tuple[str, ...], code: int) -> None:
    result = run(*args)
    assert result.returncode == code
    assert "Usage:" in result.stdout + result.stderr
