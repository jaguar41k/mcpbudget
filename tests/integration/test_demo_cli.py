"""Exercise the installed entry point and an independently defined real SDK peer."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

import pytest

from mcpbudget import _demo
from tests.cli_help import visible_help

ROOT = Path(__file__).resolve().parents[2]
SERVER = ROOT / "tests/fixtures/demo_reference_server.py"
CLI = Path(sys.executable).with_name("mcpbudget.exe" if os.name == "nt" else "mcpbudget")


def environment(extra: dict[str, str] | None = None) -> dict[str, str]:
    env = {
        **os.environ,
        "PATH": os.pathsep.join((str(CLI.parent), os.environ.get("PATH", ""))),
        "NO_COLOR": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    for key in ("PYTHONPATH", "PYTHONHOME", "PYTEST_ADDOPTS"):
        env.pop(key, None)
    if extra:
        env.update(extra)
    return env


def call(
    cwd: Path, *args: str | Path, code: int = 0, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        [CLI, *map(str, args)],
        cwd=cwd,
        env=environment(env),
        capture_output=True,
        encoding="utf-8",
        timeout=95,
        check=False,
    )
    assert result.returncode == code, (
        args,
        result.returncode,
        result.stdout[:1500],
        result.stderr[:500],
    )
    assert result.stderr == "", (args, result.stderr[:500])
    return result


def demo_payload(cwd: Path, *args: str) -> dict[str, Any]:
    result = call(cwd, *(args or ("demo", "--json")))
    assert len(result.stdout.splitlines()) == 1
    payload = json.loads(result.stdout)
    assert isinstance(payload, dict)
    assert_demo(payload, 4)
    return payload


def assert_demo(payload: dict[str, Any], size: int) -> None:
    assert payload["kind"] == "demo" and payload["demo_version"] == 1
    assert (
        payload["passed"] is True and payload["synthetic"] is True and payload["mismatches"] == []
    )
    assert payload["contract"] == {
        "expected_records": size,
        "listed_fields": ["id", "value"],
        "extra_fields_allowed": True,
        "max_growth_tokens": 0,
    }
    rows = payload["experiments"]
    assert [r["case"] for r in rows] == ["normal", "inflated", "missing", "reduced"]
    assert all(r["matched"] and not r["mismatches"] for r in rows)
    expected_codes = [0, 1, 1, 0]
    actual = [r["observed"] for r in rows]
    assert [r["expected"]["exit_code"] for r in rows] == expected_codes
    assert [r["exit_code"] for r in actual] == expected_codes
    assert [r["failure_reasons"] for r in actual] == [[], ["budget"], ["correctness"], []]
    assert [r["budget_violations"] for r in actual] == [[], ["max_growth_tokens"], [], []]
    assert [r["baseline_records"] for r in actual] == [size] * 4
    assert [r["current_records"] for r in actual] == [size, size, size - 1, size]
    assert [r["current_valid"] for r in actual] == [size, size, size - 1, size]
    assert actual[2]["current_errors"] == ["count", "ids_or_order", "exact_records"]
    assert all(r["baseline_correct"] for r in actual)
    assert [r["current_correct"] for r in actual] == [True, True, False, True]
    assert [r["budget_passed"] for r in actual] == [True, False, True, True]
    assert actual[0]["baseline_tokens"] == actual[0]["current_tokens"]
    assert actual[1]["current_tokens"] > actual[1]["baseline_tokens"]
    assert actual[2]["current_tokens"] < actual[2]["baseline_tokens"]
    assert actual[3]["current_tokens"] < actual[3]["baseline_tokens"]
    assert "NOT a valid optimization" in actual[2]["explanation"]
    assert "not verified savings" in actual[2]["explanation"]
    assert "extra fields allowed" in actual[3]["explanation"]
    assert "additional fields are allowed and unchecked" in " ".join(payload["boundaries"]).lower()
    assert "provider billing" in " ".join(payload["boundaries"])
    assert "workload plan" in payload["next_step"]


def test_demo_json_text_and_expected_failures(tmp_path: Path) -> None:
    empty = tmp_path / "demo with spaces и лёд"
    empty.mkdir()
    a = call(empty, "demo", "--json")
    b = call(empty, "--json", "demo")
    c = call(empty, "demo", "--json", "--json")
    assert a.stdout == b.stdout == c.stdout
    assert len(a.stdout.splitlines()) == 1
    assert_demo(json.loads(a.stdout), 4)
    text = call(empty, "demo", env={"COLUMNS": "40", "TERM": "dumb"}).stdout
    norm = " ".join(text.split())
    assert "Demo self-check: PASS" in norm and "Check code 1 is intentional" in norm
    assert "Check code: expected 1; observed 1." in norm
    assert "NOT a valid optimization" in norm and "extra fields allowed" in norm
    assert "\x1b" not in text and all(len(line) <= 40 for line in text.splitlines())
    assert not list(empty.iterdir())


def test_demo_does_not_import_working_directory_or_require_write(tmp_path: Path) -> None:
    empty = tmp_path / "readonly unicode Ю"
    empty.mkdir()
    marker = empty / "SHADOW_WAS_IMPORTED"
    trap = (
        "from pathlib import Path\nPath("
        + repr(str(marker))
        + ").write_text('unexpected')\nraise RuntimeError('shadow')\n"
    )
    for name in ("mcpbudget.py", "mcp.py", "tiktoken.py", "sitecustomize.py", "json.py"):
        (empty / name).write_text(trap, encoding="utf-8")
    pkg = empty / "mcpbudget"
    pkg.mkdir()
    (pkg / "__init__.py").write_text(trap, encoding="utf-8")
    original = {
        p.relative_to(empty).as_posix(): p.read_bytes() for p in empty.rglob("*") if p.is_file()
    }
    if os.name != "nt":
        empty.chmod(0o555)
    try:
        demo_payload(empty)
    finally:
        if os.name != "nt":
            empty.chmod(0o755)
    assert not marker.exists()
    assert original == {
        p.relative_to(empty).as_posix(): p.read_bytes() for p in empty.rglob("*") if p.is_file()
    }


def test_parallel_demo_leaves_no_temporary_names(tmp_path: Path) -> None:
    scratch = tmp_path / "shared temp"
    scratch.mkdir()
    sentinel = scratch / "mcpbudget-demo-occupied"
    sentinel.write_text("keep")
    # Changing TMPDIR must not change the default tokenizer cache location.
    cache = os.environ.get("TIKTOKEN_CACHE_DIR")
    if cache is None:
        cache = os.environ.get(
            "DATA_GYM_CACHE_DIR", str(Path(tempfile.gettempdir()) / "data-gym-cache")
        )
    extra = {
        "TMPDIR": str(scratch),
        "TEMP": str(scratch),
        "TMP": str(scratch),
        "TIKTOKEN_CACHE_DIR": str(Path(cache).absolute()) if cache else cache,
    }
    procs = []
    try:
        for i in range(2):
            cwd = tmp_path / f"empty {i}"
            cwd.mkdir()
            procs.append(
                subprocess.Popen(
                    [CLI, "demo", "--json"],
                    cwd=cwd,
                    env=environment(extra),
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    encoding="utf-8",
                )
            )
        results = []
        for process in procs:
            out, err = process.communicate(timeout=95)
            assert process.returncode == 0 and not err, (out, err)
            results.append(out)
        assert results[0] == results[1]
        assert_demo(json.loads(results[0]), 4)
    finally:
        for process in procs:
            if process.poll() is None:
                process.kill()
                process.communicate(timeout=10)
    assert (
        sorted(p.name for p in scratch.iterdir()) == [sentinel.name]
        and sentinel.read_text() == "keep"
    )


@pytest.mark.parametrize(
    "args",
    [
        ("demo", "--config", "PRIVATE_TEST_PATH", "--json"),
        ("--json", "demo", "--allow-calls"),
        ("demo", "--json", "PRIVATE_TEST_ARG"),
        ("demo", "--revision", "baseline", "--json"),
        ("demo", "--json", "--size", "5"),
        ("--json", "demo", "--json=PRIVATE_TEST_SECRET"),
    ],
)
def test_demo_bad_arguments_use_standard_json_before_starting(
    tmp_path: Path, args: tuple[str, ...]
) -> None:
    unavailable = tmp_path / "not a cache directory"
    unavailable.write_text("not a directory")
    result = call(tmp_path, *args, code=2, env={"TIKTOKEN_CACHE_DIR": str(unavailable)})
    assert (
        len(result.stdout.splitlines()) == 1
        and json.loads(result.stdout)["error"]["code"] == "usage"
    )
    assert "PRIVATE_TEST" not in result.stdout


def test_demo_help_does_not_require_tokenizer(tmp_path: Path) -> None:
    invalid = tmp_path / "not a directory"
    invalid.write_text("blocked cache")
    result = call(tmp_path, "demo", "--help", env={"TIKTOKEN_CACHE_DIR": str(invalid)})
    help_text = visible_help(result.stdout)
    assert "demo" in help_text and "--json" in help_text
    assert "--config" not in help_text and "--allow-calls" not in help_text


class Reference:
    """Ordinary single-case workload CLI, not a call to demo internals."""

    def __init__(self, path: Path, size: int) -> None:
        self.path = path
        path.mkdir()
        self.size = size

    def config(self, variant: str, *, growth: int = 0) -> Path:
        path = self.path / f"{variant}-{growth}.toml"
        records = ", ".join(f'{{id = "item-{i}", value = {i}}}' for i in range(1, self.size + 1))
        ids = json.dumps([f"item-{i}" for i in range(1, self.size + 1)])
        path.write_text(
            f'''version = 1
server_id = "demo-independent-peer"
revision = "{variant}"
synthetic = true
[server]
transport = "stdio"
command = {json.dumps(sys.executable)}
args = {json.dumps([str(SERVER), variant])}
timeout_seconds = 10.0
[tokenizer]
encoding = "o200k_base"
[workload]
fixture_id = "demo-independent-fixture"
allowed_tools = ["list_items"]
repetitions = 1
warmup_runs = 0
request_timeout_seconds = 5.0
max_response_bytes = 65536
max_total_calls = 1
max_total_duration_seconds = 15.0
[budgets]
max_growth_tokens = {growth}
[[scenarios]]
name = "case"
tool = "list_items"
sizes = [{self.size}]
size_arg = "limit"
require_text_structured_equivalence = true
[scenarios.extract]
adapter = "structured_json"
path = ["items"]
[scenarios.assert]
count_equals_size = true
id_field = "id"
unique_ids = true
ordered = true
expected_ids = {ids}
required_fields = ["id", "value"]
exact_records_mode = "listed_fields"
exact_records = [{records}]
''',
            encoding="utf-8",
        )
        return path

    def baseline(self, variant: str, code: int = 0) -> Path:
        target = self.path / f"baseline-{variant}.json"
        cfg = self.config(variant)
        call(
            self.path,
            "workload",
            "run",
            "-c",
            cfg,
            "--strict",
            "--allow-calls",
            "--omit-timing",
            "--output",
            target,
            "--json",
            code=code,
        )
        return target

    def check(self, baseline: Path, variant: str, code: int, *, growth: int = 0) -> dict[str, Any]:
        cfg = self.config(variant, growth=growth)
        current = self.path / f"current-{variant}-{growth}.json"
        base: list[str | Path] = [
            "workload",
            "check",
            "-c",
            cfg,
            "--strict",
            "--baseline",
            baseline,
            "--json",
        ]
        live = call(
            self.path, *base, "--allow-calls", "--omit-timing", "--output", current, code=code
        )
        off = call(self.path, *base, "--current", current, code=code)
        assert live.stdout == off.stdout
        value = json.loads(live.stdout)
        assert len(value["scenarios"]) == 1 and len(value["scenarios"][0]["results"]) == 1
        row = value["scenarios"][0]["results"][0]
        assert isinstance(row, dict)
        b = json.loads(baseline.read_text())["scenarios"][0]["results"][0]
        row["baseline_records"] = b["returned_record_count"]
        row["baseline_valid"] = b["valid_record_count"]
        assert value["passed"] is (code == 0)
        return row


def test_demo_matches_independent_workload(tmp_path: Path) -> None:
    empty = tmp_path / "empty"
    empty.mkdir()
    actual = demo_payload(empty)
    ref = Reference(tmp_path / "oracle", 4)
    compact = ref.baseline("compact")
    expanded = ref.baseline("expanded")
    for experiment, (before, variant, rc) in zip(
        actual["experiments"],
        [
            (compact, "compact", 0),
            (compact, "expanded", 1),
            (compact, "missing", 1),
            (expanded, "compact", 0),
        ],
        strict=True,
    ):
        expected = ref.check(before, variant, rc)
        observed = experiment["observed"]
        for field in (
            "baseline_tokens",
            "current_tokens",
            "delta_tokens",
            "baseline_bytes",
            "current_bytes",
            "delta_bytes",
            "delta_percent",
            "baseline_correct",
            "current_correct",
            "budget_passed",
            "baseline_errors",
            "budget_violations",
            "failure_reasons",
            "baseline_records",
            "baseline_valid",
        ):
            assert observed[field] == expected[field], (
                experiment["case"],
                field,
                observed[field],
                expected[field],
            )
        assert observed["current_records"] == expected["returned_record_count"]
        assert observed["current_valid"] == expected["valid_record_count"]
        assert observed["current_errors"] == expected["errors"]
        assert observed["exit_code"] == rc


def test_demo_size_changes_actual_measured_tokens(tmp_path: Path) -> None:
    small = _demo.run(size=4)
    large = _demo.run(size=5)
    assert_demo(small, 4)
    assert_demo(large, 5)
    for a, b in zip(small["experiments"], large["experiments"], strict=True):
        assert b["observed"]["baseline_tokens"] > a["observed"]["baseline_tokens"]
        assert b["observed"]["current_tokens"] > a["observed"]["current_tokens"]
        assert b["observed"]["baseline_bytes"] > a["observed"]["baseline_bytes"]
    reference = Reference(tmp_path / "size5 oracle", 5)
    base = reference.baseline("compact")
    expected = reference.check(base, "compact", 0)
    assert large["experiments"][0]["observed"]["current_tokens"] == expected["current_tokens"]
    assert large["experiments"][0]["observed"]["current_bytes"] == expected["current_bytes"]


def test_independent_workload_mutated_values_wrong_reference_and_combined_failure(
    tmp_path: Path,
) -> None:
    ref = Reference(tmp_path / "controls", 4)
    compact = ref.baseline("compact")
    replaced = ref.check(compact, "replaced", 1, growth=10000)
    assert replaced["failure_reasons"] == ["correctness"] and "exact_records" in replaced["errors"]
    combined = ref.check(compact, "combined", 1)
    assert combined["failure_reasons"] == ["correctness", "budget"] and combined[
        "budget_violations"
    ] == ["max_growth_tokens"]
    bad = ref.baseline("missing", code=1)
    wrong = ref.check(bad, "compact", 1, growth=10000)
    assert wrong["failure_reasons"] == ["baseline_correctness"] and wrong["current_correct"] is True
