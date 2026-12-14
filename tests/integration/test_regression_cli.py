"""Installed CLI against real stdio discovery and offline snapshot files."""

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

CLI = Path(sys.executable).with_name("mcpbudget.exe" if os.name == "nt" else "mcpbudget")
SERVER = Path(__file__).resolve().parents[1] / "fixtures" / "catalog_server.py"
DISCOVERY = ["server/discover", "initialize", "notifications/initialized", "tools/list"]


def configure(directory: Path, version: str, policy: str = "") -> Path:
    config = directory / "catalog.toml"
    args = [str(SERVER), version, str(directory / "methods.log"), "PRIVATE argument"]
    config.write_text(
        'version = 1\nserver_id = "fixture"\n[server]\ntransport = "stdio"\n'
        f"command = {json.dumps(sys.executable, ensure_ascii=False)}\n"
        f"args = {json.dumps(args, ensure_ascii=False)}\n{policy}\n",
        encoding="utf-8",
    )
    return config


def cli(*args: str | Path, exit_code: int = 0) -> dict[str, Any]:
    run = subprocess.run([CLI, *args, "--json"], capture_output=True, encoding="utf-8", timeout=30)
    assert "PRIVATE" not in run.stdout + run.stderr
    assert "Traceback" not in run.stderr
    assert run.returncode == exit_code, (run.stdout, run.stderr)
    report: dict[str, Any] = json.loads(run.stdout)
    if exit_code == 2:
        assert report["error"]["code"] and report["error"]["message"]
        assert "violations" not in report
    return report


@pytest.fixture(scope="module")
def revisions(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, Path]:
    folder = tmp_path_factory.mktemp("catalogs")
    baseline, current = folder / "base.json", folder / "current.json"
    for version, path in [("1.0", baseline), ("2.0", current)]:
        config = configure(folder, version)
        snapshot = cli("snapshot", "-c", config, "-o", path)
        assert snapshot == json.loads(path.read_bytes())
        assert snapshot["snapshot_version"] == 1
        assert snapshot["server_name"] == "catalog-test"
        assert snapshot["server_version"] == version
        assert "PRIVATE" not in path.read_text(encoding="utf-8")
    assert (folder / "methods.log").read_text().splitlines() == DISCOVERY * 2
    return baseline, current


def test_repeated_discovery_is_byte_stable(tmp_path: Path, revisions: tuple[Path, Path]) -> None:
    baseline, _ = revisions
    copy = tmp_path / "copy.json"
    cli("snapshot", "-c", configure(tmp_path, "1.0"), "-o", copy)
    assert copy.read_bytes() == baseline.read_bytes()
    diff = cli("diff", baseline, copy)
    assert diff["catalog"]["delta"] == 0
    assert len(diff["tools"]) == 2
    assert all(tool["status"] == "unchanged" for tool in diff["tools"])


def test_diff_identifies_schema_growth_and_rename(revisions: tuple[Path, Path]) -> None:
    baseline, current = revisions
    diff = cli("diff", baseline, current)
    assert diff["passed"] and not diff["violations"]
    assert (diff["baseline_revision"], diff["current_revision"]) == ("1.0", "2.0")
    before = json.loads(baseline.read_bytes())["total_schema_tokens"]
    after = json.loads(current.read_bytes())["total_schema_tokens"]
    assert diff["catalog"]["delta"] == after - before > 0
    assert diff["catalog"]["percent"] == pytest.approx((after - before) * 100 / before)
    tools = {item["name"]: item for item in diff["tools"]}
    assert tools["ping"]["status"] == "removed"
    assert tools["status"]["status"] == "added"
    assert tools["status"]["definition"]["baseline"] is None
    search = tools["search"]
    assert search["status"] == "changed"
    for metric in ("definition", "input_schema", "output_schema"):
        assert search[metric]["delta"] > 0
    assert search["output_schema"]["baseline"] == 0
    assert search["output_schema"]["percent"] is None


def test_live_check_is_discovery_only(tmp_path: Path, revisions: tuple[Path, Path]) -> None:
    baseline, _ = revisions
    policy = "[budgets]\nmax_growth_tokens = 0\nmax_growth_percent = 0"
    for version, exit_code in [("1.0", 0), ("2.0", 1)]:
        config = configure(tmp_path, version, policy)
        report = cli("check", "-c", config, "--baseline", baseline, exit_code=exit_code)
        assert report["passed"] is (exit_code == 0)
        if exit_code:
            assert {v["metric"] for v in report["violations"]} == {
                "definition",
                "input_schema",
                "output_schema",
                "catalog",
            }
        else:
            assert not report["violations"]
    assert (tmp_path / "methods.log").read_text().splitlines() == DISCOVERY * 2


def test_rename_violates_both_change_rules(tmp_path: Path, revisions: tuple[Path, Path]) -> None:
    baseline, current = revisions
    config = configure(
        tmp_path, "2.0", "[budgets]\nallow_additions = false\nallow_removals = false"
    )
    report = cli("check", "-c", config, "--baseline", baseline, "--current", current, exit_code=1)
    assert {(v["tool"], v["policy"]) for v in report["violations"]} == {
        ("ping", "allow_removals"),
        ("status", "allow_additions"),
    }


def test_offline_check_enforces_overrides_without_launching_server(
    tmp_path: Path, revisions: tuple[Path, Path]
) -> None:
    baseline, current = revisions
    measured = json.loads(current.read_bytes())
    costs = {tool["name"]: tool["tokens"] for tool in measured["tools"]}
    for excess in (0, 1):
        config = configure(
            tmp_path,
            "2.0",
            f"""[budgets]
total_schema_tokens = {measured["total_schema_tokens"]}
tool_tokens = {costs["status"]}
allow_additions = ["status"]
allow_removals = ["ping"]
[budgets.tools.search]
tool_tokens = {costs["search"] - excess}""",
        )
        report = cli(
            "check", "-c", config, "--baseline", baseline, "--current", current, exit_code=excess
        )
        assert report["passed"] is (excess == 0)
        if excess:
            (violation,) = report["violations"]
            assert (violation["tool"], violation["policy"]) == ("search", "tool_tokens")
            assert violation["actual"] == violation["limit"] + 1
    assert not (tmp_path / "methods.log").exists()


def test_missing_policy_or_conflicting_paths_stop_before_launch(
    tmp_path: Path, revisions: tuple[Path, Path]
) -> None:
    config = configure(tmp_path, "1.0")
    original = config.read_bytes()
    cli("check", "-c", config, "--baseline", revisions[0], exit_code=2)
    cli("snapshot", "-c", config, "-o", config, exit_code=2)
    assert config.read_bytes() == original
    assert not (tmp_path / "methods.log").exists()


def test_invalid_inputs_are_operational_errors(
    tmp_path: Path, revisions: tuple[Path, Path]
) -> None:
    baseline, _ = revisions
    invalid = tmp_path / "invalid.json"
    invalid.write_text('{"PRIVATE":', encoding="utf-8")
    config = configure(tmp_path, "1.0", "[budgets]\nmax_growth_tokens = 0")
    cli("check", "-c", config, "--baseline", invalid, exit_code=2)
    assert not (tmp_path / "methods.log").exists()

    changed = json.loads(baseline.read_bytes())
    changed["encoding"] = "cl100k_base"
    invalid.write_text(json.dumps(changed), encoding="utf-8")
    mismatch = cli("diff", baseline, invalid, exit_code=2)
    assert mismatch["error"]["code"] == "incompatible"
    assert "encoding" in mismatch["error"]["message"]


def test_subprocess_unavailable_server_and_clean_json_output(
    tmp_path: Path, revisions: tuple[Path, Path]
) -> None:
    baseline, _ = revisions
    config = tmp_path / "missing_cmd.toml"
    config.write_text(
        'version = 1\nserver_id = "fixture"\n[server]\ntransport = "stdio"\n'
        'command = "nonexistent-mcpbudget-server-binary"\n'
        "[budgets]\nmax_growth_tokens = 0\n",
        encoding="utf-8",
    )
    run = subprocess.run(
        [CLI, "check", "-c", config, "--baseline", baseline, "--json"],
        capture_output=True,
        encoding="utf-8",
        timeout=30,
    )
    assert run.returncode == 2
    assert "\x1b[" not in run.stdout
    assert run.stderr == ""
    payload = json.loads(run.stdout)
    assert payload["error"]["code"] == "transport"
