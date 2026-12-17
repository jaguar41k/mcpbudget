"""CLI integration regression tests derived from Astra audit evidence (C1, C3, C4, C6, C11, C12).

Covers probes.py, artifacts.py, and trials.py end-to-end without Docker or network access.
"""

from __future__ import annotations

import copy
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

CLI = Path(sys.executable).with_name("mcpbudget.exe" if os.name == "nt" else "mcpbudget")
REPO_ROOT = Path(__file__).resolve().parents[2]
FS_BASELINE = REPO_ROOT / "tests" / "fixtures" / "filesystem-v2.json"
FS_BENCH = REPO_ROOT / "benchmarks" / "filesystem"


def _run_cli(cwd: Path, *args: str | Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(CLI), *args],
        cwd=cwd,
        capture_output=True,
        encoding="utf-8",
        timeout=30,
    )


def _assert_exit2_json_error(proc: subprocess.CompletedProcess[str], expected_code: str) -> None:
    assert proc.returncode == 2, (proc.stdout, proc.stderr)
    assert proc.stderr == "", proc.stderr
    payload: dict[str, Any] = json.loads(proc.stdout)
    assert payload["error"]["code"] == expected_code


# --- C1: Stale offline contract detection ---


def test_c1_offline_check_rejects_changed_expected_count_with_exit_2(tmp_path: Path) -> None:
    (tmp_path / "manifest.json").write_bytes((FS_BENCH / "manifest.json").read_bytes())
    orig_toml = (FS_BENCH / "workload.toml").read_text(encoding="utf-8")
    stale_toml = orig_toml.replace("count_equals_size = true", "expected_count = 9999")
    assert stale_toml != orig_toml
    (tmp_path / "stale.toml").write_text(stale_toml, encoding="utf-8")

    proc = _run_cli(
        tmp_path,
        "workload",
        "check",
        "-c",
        "stale.toml",
        "--baseline",
        FS_BASELINE,
        "--current",
        FS_BASELINE,
        "--json",
    )
    _assert_exit2_json_error(proc, "config")


def test_c1_offline_check_rejects_changed_scenario_name_tool_sizes_args_and_extract(
    tmp_path: Path,
) -> None:
    (tmp_path / "manifest.json").write_bytes((FS_BENCH / "manifest.json").read_bytes())
    orig_toml = (FS_BENCH / "workload.toml").read_text(encoding="utf-8")
    baseline = FS_BASELINE

    mutations = {
        "renamed_scenario": orig_toml.replace(
            'name = "list_directory_flat"', 'name = "list_directory_flat_renamed"'
        ),
        "changed_sizes": orig_toml.replace(
            "sizes = [1, 10, 25, 50, 100, 250, 500]",
            "sizes = [1, 10, 25, 50, 100]",
            1,
        ),
        "changed_args": orig_toml.replace(
            'arguments = { path = "/fixtures/flat-{size}" }',
            'arguments = { path = "/fixtures/other-{size}" }',
            1,
        ),
        "changed_extract": orig_toml.replace(
            'prefix_tags = { "[FILE] " = "file", "[DIR] " = "directory" }',
            'prefix_tags = { "[FILE] " = "file", "[DIR] " = "dir" }',
            1,
        ),
        "changed_tool": orig_toml.replace(
            'tool = "list_directory"',
            'tool = "list_directory_with_sizes"',
            1,
        ),
    }

    for name, content in mutations.items():
        assert content != orig_toml, name
        cfg = tmp_path / f"{name}.toml"
        cfg.write_text(content, encoding="utf-8")
        proc = _run_cli(
            tmp_path,
            "workload",
            "check",
            "-c",
            cfg,
            "--baseline",
            baseline,
            "--current",
            baseline,
            "--json",
        )
        _assert_exit2_json_error(proc, "incompatible")


def test_c1_offline_check_allows_intentional_budget_only_policy_changes(
    tmp_path: Path, unaffected_filesystem_v2: tuple[Path, Path]
) -> None:
    cfg, baseline = unaffected_filesystem_v2
    orig_toml = cfg.read_text(encoding="utf-8")
    # Tighten absolute budget so existing compatible artifact fails with exit 1 (budget), not 2.
    tight_toml = orig_toml.replace(
        "max_growth_percent = 5.0",
        "max_growth_percent = 5.0\nmax_response_tokens = 10",
    )
    (tmp_path / "tight.toml").write_text(tight_toml, encoding="utf-8")
    proc_fail = _run_cli(
        tmp_path,
        "workload",
        "check",
        "-c",
        "tight.toml",
        "--baseline",
        baseline,
        "--current",
        baseline,
        "--json",
    )
    assert proc_fail.returncode == 1, (proc_fail.stdout, proc_fail.stderr)
    data = json.loads(proc_fail.stdout)
    assert data["passed"] is False

    # Relax budget policy -> compatible contract passes with exit 0.
    loose_toml = orig_toml.replace("max_growth_percent = 5.0", "max_growth_percent = 50.0")
    (tmp_path / "loose.toml").write_text(loose_toml, encoding="utf-8")
    proc_pass = _run_cli(
        tmp_path,
        "workload",
        "check",
        "-c",
        "loose.toml",
        "--baseline",
        baseline,
        "--current",
        baseline,
        "--json",
    )
    assert proc_pass.returncode == 0, (proc_pass.stdout, proc_pass.stderr)
    assert json.loads(proc_pass.stdout)["passed"] is True


# --- C4 & C11: Malformed artifacts return exit 2 with structured JSON error ---


def test_c4_empty_results_and_missing_row_return_exit_2_json(
    tmp_path: Path, unaffected_filesystem_v2: tuple[Path, Path]
) -> None:
    cfg, baseline = unaffected_filesystem_v2
    orig_data = json.loads((baseline).read_text(encoding="utf-8"))

    empty_data = copy.deepcopy(orig_data)
    for sc in empty_data["scenarios"]:
        sc["results"] = []
    empty_file = tmp_path / "empty.json"
    empty_file.write_text(json.dumps(empty_data), encoding="utf-8")

    proc_empty = _run_cli(
        tmp_path,
        "workload",
        "check",
        "-c",
        cfg,
        "--baseline",
        empty_file,
        "--current",
        empty_file,
        "--json",
    )
    _assert_exit2_json_error(proc_empty, "baseline")

    missing_row = copy.deepcopy(orig_data)
    missing_row["scenarios"][0]["results"].pop()
    missing_file = tmp_path / "missing_row.json"
    missing_file.write_text(json.dumps(missing_row), encoding="utf-8")

    proc_missing = _run_cli(
        tmp_path,
        "workload",
        "check",
        "-c",
        cfg,
        "--baseline",
        baseline,
        "--current",
        missing_file,
        "--json",
    )
    _assert_exit2_json_error(proc_missing, "baseline")


def test_c11_malformed_timing_string_rejected_before_csv_write(
    tmp_path: Path, unaffected_filesystem_v2: tuple[Path, Path]
) -> None:
    cfg, baseline = unaffected_filesystem_v2
    bad_data = json.loads((baseline).read_text(encoding="utf-8"))
    sc_name = bad_data["scenarios"][0]["name"]
    bad_data["timing"]["scenarios"][sc_name]["1"]["round_trip_ms"]["p50"] = "=1+1"
    bad_file = tmp_path / "timing_formula.json"
    bad_file.write_text(json.dumps(bad_data), encoding="utf-8")
    csv_out = tmp_path / "out.csv"

    proc = _run_cli(
        tmp_path,
        "workload",
        "check",
        "-c",
        cfg,
        "--baseline",
        baseline,
        "--current",
        bad_file,
        "--csv",
        csv_out,
        "--json",
    )
    _assert_exit2_json_error(proc, "baseline")
    assert not csv_out.exists()


# --- C6: Output path guards protect resolved fixture_manifest (relative, abs, symlink) ---


def test_c6_outputs_cannot_overwrite_resolved_fixture_manifest(tmp_path: Path) -> None:
    manifest_bytes = (FS_BENCH / "manifest.json").read_bytes()
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_bytes(manifest_bytes)
    cfg_path = tmp_path / "workload.toml"
    cfg_path.write_text((FS_BENCH / "workload.toml").read_text(encoding="utf-8"), encoding="utf-8")
    symlink_to_manifest = tmp_path / "manifest-link.json"
    symlink_to_manifest.symlink_to(manifest_path)

    for flag in ("-o", "--csv"):
        for target in ("manifest.json", str(manifest_path.resolve()), str(symlink_to_manifest)):
            proc = _run_cli(
                tmp_path,
                "workload",
                "check",
                "-c",
                "workload.toml",
                "--baseline",
                FS_BASELINE,
                "--current",
                FS_BASELINE,
                flag,
                target,
                "--json",
            )
            _assert_exit2_json_error(proc, "config")
            assert manifest_path.read_bytes() == manifest_bytes

    # Also protect manifest on workload run before any server launch.
    proc_run = _run_cli(
        tmp_path,
        "workload",
        "run",
        "-c",
        "workload.toml",
        "--allow-calls",
        "-o",
        "manifest.json",
        "--json",
    )
    _assert_exit2_json_error(proc_run, "config")
    assert manifest_path.read_bytes() == manifest_bytes


# --- C3 & C12: trials.py — single-call expected_total_ids & alternating response content ---


def test_c3_and_c12_single_call_expected_total_ids_and_alternating_content_stability(
    tmp_path: Path,
) -> None:
    server_script = tmp_path / "alternating_server.py"
    server_script.write_text(
        """from mcp.server import MCPServer

server = MCPServer[None]("alternating-demo", version="1.0.0")
counter = 0

@server.tool()
def foo(query: str) -> str:
    global counter
    counter += 1
    return "a" if counter % 2 else "b"

server.run(transport="stdio")
""",
        encoding="utf-8",
    )
    cfg_path = tmp_path / "trials.toml"
    cfg_path.write_text(
        f"""version = 1
server_id = "alternating"
[server]
transport = "stdio"
command = {json.dumps(sys.executable)}
args = ["alternating_server.py"]
[workload]
allowed_tools = ["foo"]
fixture_id = "alt-v1"
warmup_runs = 0
repetitions = 4
[[scenarios]]
name = "items"
tool = "foo"
sizes = [1]
arguments = {{ query = "DEMO_ONLY" }}
[scenarios.extract]
adapter = "text_lines"
[scenarios.assert]
expected_total_ids = ["never"]
""",
        encoding="utf-8",
    )
    proc = _run_cli(
        tmp_path,
        "workload",
        "run",
        "-c",
        cfg_path,
        "--allow-calls",
        "--json",
    )
    assert proc.returncode == 1, (proc.stdout, proc.stderr)
    report = json.loads(proc.stdout)
    row = report["scenarios"][0]["results"][0]
    # C3: expected_total_ids must be enforced even on single-call workloads without
    # cross_page_unique.
    assert row["correct"] is False
    assert "cross_page_completeness" in row["errors"]
    # C12: alternating "a"/"b" has stable byte/token size, NOT deterministic response content!
    assert row["deterministic_across_trials"] is False
    assert row["size_stable_across_trials"] is True
    assert row["content_stable_across_trials"] is False


def test_c6_hardlink_and_relative_symlink_collision_blocked(tmp_path: Path) -> None:
    manifest_bytes = (FS_BENCH / "manifest.json").read_bytes()
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_bytes(manifest_bytes)
    cfg_path = tmp_path / "workload.toml"
    cfg_path.write_text((FS_BENCH / "workload.toml").read_text(encoding="utf-8"), encoding="utf-8")

    hardlink = tmp_path / "manifest-hardlink.json"
    os.link(manifest_path, hardlink)
    rel_symlink = tmp_path / "rel-link.json"
    rel_symlink.symlink_to("manifest.json")

    for target in (hardlink, rel_symlink):
        proc = _run_cli(
            tmp_path,
            "workload",
            "check",
            "-c",
            "workload.toml",
            "--baseline",
            FS_BASELINE,
            "--current",
            FS_BASELINE,
            "-o",
            target,
            "--json",
        )
        _assert_exit2_json_error(proc, "config")
        assert manifest_path.read_bytes() == manifest_bytes


def test_c1_pagination_change_and_incompatible_check_never_writes_outputs(tmp_path: Path) -> None:
    (tmp_path / "manifest.json").write_bytes((FS_BENCH / "manifest.json").read_bytes())
    orig_toml = (FS_BENCH / "workload.toml").read_text(encoding="utf-8")
    # Adding a pages overlay changes effective pagination arguments.
    paged_toml = orig_toml.replace(
        'arguments = { path = "/fixtures/flat-{size}" }',
        'arguments = { path = "/fixtures/flat-{size}" }\npages = [{}, {}]',
        1,
    )
    (tmp_path / "paged.toml").write_text(paged_toml, encoding="utf-8")
    out_json = tmp_path / "should-not-exist.json"
    out_csv = tmp_path / "should-not-exist.csv"
    proc = _run_cli(
        tmp_path,
        "workload",
        "check",
        "-c",
        "paged.toml",
        "--baseline",
        FS_BASELINE,
        "--current",
        FS_BASELINE,
        "-o",
        out_json,
        "--csv",
        out_csv,
        "--json",
    )
    _assert_exit2_json_error(proc, "incompatible")
    assert not out_json.exists()
    assert not out_csv.exists()


def test_c1_live_check_rejects_stale_baseline_before_spawning_server(tmp_path: Path) -> None:
    marker = tmp_path / "server-was-spawned"
    server_script = tmp_path / "marker_server.py"
    server_script.write_text(
        f"""from pathlib import Path
Path({json.dumps(str(marker))}).write_text("spawned", encoding="utf-8")
raise SystemExit(1)
""",
        encoding="utf-8",
    )
    (tmp_path / "manifest.json").write_bytes((FS_BENCH / "manifest.json").read_bytes())
    stale_toml = (
        (FS_BENCH / "workload.toml")
        .read_text(encoding="utf-8")
        .replace('command = "docker"', f"command = {json.dumps(sys.executable)}")
        .replace("count_equals_size = true", "expected_count = 9999")
    )
    # Replace args list cleanly.
    start = stale_toml.index("args = [")
    end = stale_toml.index("]", start) + 1
    stale_toml = stale_toml[:start] + 'args = ["marker_server.py"]' + stale_toml[end:]
    for config, reason in [
        (stale_toml, "config"),
        (stale_toml.replace("expected_count = 9999", "count_equals_size = false"), "incompatible"),
    ]:
        (tmp_path / "stale_live.toml").write_text(config, encoding="utf-8")
        proc = _run_cli(
            tmp_path,
            "workload",
            "check",
            "-c",
            "stale_live.toml",
            "--baseline",
            FS_BASELINE,
            "--allow-calls",
            "--json",
        )
        _assert_exit2_json_error(proc, reason)
        assert not marker.exists()


def test_secondary_checks_and_opt_in_channel_parity_end_to_end(tmp_path: Path) -> None:
    server_script = tmp_path / "graph_server.py"
    server_script.write_text(
        """import json
import sys
from mcp.server import MCPServer
from mcp.types import CallToolResult, TextContent

mode = sys.argv[1]
server = MCPServer[None]("graph-fixture", version="1.0.0")

@server.tool()
def query_graph(limit: int) -> CallToolResult:
    entities = [
        {"name": "service-001", "entityType": "service", "observations": ["obs-a", "owner-1"]},
        {"name": "service-002", "entityType": "component", "observations": ["obs-b", "owner-2"]},
    ][:limit]
    relations = [{"from": "service-001", "to": "service-002", "relationType": "depends_on"}]
    if mode == "no_relations":
        relations = []
    elif mode == "bad_endpoint":
        relations[0]["to"] = "service-999"
    elif mode == "bad_rel_type":
        relations[0]["relationType"] = "calls"
    elif mode == "bad_obs":
        entities[0]["observations"][1] = "corrupted"
    elif mode == "missing_entity":
        entities.pop()
    obj = {"entities": entities, "relations": relations}
    text = "{" if mode == "truncated_text" else json.dumps(obj, indent=2)
    return CallToolResult(
        content=[TextContent(type="text", text=text)],
        structured_content=obj,
    )

server.run(transport="stdio")
""",
        encoding="utf-8",
    )
    manifest = {
        "scenarios": {
            "entities": {
                "2": {
                    "expected_count": 2,
                    "expected_ids": ["service-001", "service-002"],
                    "exact_records": [
                        {
                            "name": "service-001",
                            "entityType": "service",
                            "observations": ["obs-a", "owner-1"],
                        },
                        {
                            "name": "service-002",
                            "entityType": "component",
                            "observations": ["obs-b", "owner-2"],
                        },
                    ],
                }
            },
            "relations": {
                "2": {
                    "expected_count": 1,
                    "exact_records": [
                        {"from": "service-001", "to": "service-002", "relationType": "depends_on"}
                    ],
                }
            },
        }
    }
    (tmp_path / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

    def _run_mode(mode: str, *, require_parity: bool = True) -> tuple[int, dict[str, Any]]:
        cfg = tmp_path / f"graph-{mode}-{require_parity}.toml"
        cfg.write_text(
            f"""version = 1
server_id = "graph-test"
[server]
transport = "stdio"
command = {json.dumps(sys.executable)}
args = ["graph_server.py", {json.dumps(mode)}]
[workload]
fixture_id = "graph-v1"
fixture_manifest = "manifest.json"
allowed_tools = ["query_graph"]
repetitions = 1
warmup_runs = 0
[[scenarios]]
name = "graph_full"
tool = "query_graph"
sizes = [2]
size_arg = "limit"
require_text_structured_equivalence = {"true" if require_parity else "false"}
[scenarios.extract]
adapter = "structured_json"
path = ["entities"]
[scenarios.assert]
count_equals_size = true
id_field = "name"
unique_ids = true
ordered = true
required_fields = ["name", "entityType", "observations"]
manifest_key = "entities"
[[scenarios.checks]]
name = "relations"
[scenarios.checks.extract]
adapter = "structured_json"
path = ["relations"]
[scenarios.checks.assert]
unique_ids = false
ordered = true
required_fields = ["from", "to", "relationType"]
manifest_key = "relations"
""",
            encoding="utf-8",
        )
        proc = _run_cli(tmp_path, "workload", "run", "-c", cfg, "--allow-calls", "--json")
        return proc.returncode, json.loads(proc.stdout)

    rc_ok, rep_ok = _run_mode("ok")
    assert rc_ok == 0 and rep_ok["passed"] is True

    for bad_mode, expected_err in (
        ("no_relations", "check:relations:count"),
        ("bad_endpoint", "check:relations:exact_records"),
        ("bad_rel_type", "check:relations:exact_records"),
        ("bad_obs", "exact_records"),
        ("missing_entity", "count"),
        ("truncated_text", "channel:text_invalid_json"),
    ):
        rc, rep = _run_mode(bad_mode, require_parity=True)
        assert rc == 1, (bad_mode, rep)
        row = rep["scenarios"][0]["results"][0]
        assert row["correct"] is False
        assert expected_err in row["errors"], (bad_mode, row["errors"])

    # Without opt-in channel parity, truncated_text does NOT fail a structured-only contract.
    rc_optout, rep_optout = _run_mode("truncated_text", require_parity=False)
    assert rc_optout == 0 and rep_optout["passed"] is True
