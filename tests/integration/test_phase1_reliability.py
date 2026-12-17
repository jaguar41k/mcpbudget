"""Reliability Phase 1 regressions against the installed CLI and a synthetic stdio peer."""

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from mcp.types import CallToolResult, TextContent

from mcpbudget import assertions

CLI = Path(sys.executable).with_name("mcpbudget.exe" if os.name == "nt" else "mcpbudget")
ROOT = Path(__file__).resolve().parents[2]

PEER = """\
import json
from pathlib import Path
from mcp.server import MCPServer
from mcp.types import CallToolResult, TextContent

Path("peer-started").touch()
server = MCPServer[None]("reliability-peer", version="1")

@server.tool()
def value(left: str = "10", right: str = "10", limit: int = 1,
          page: str = "", nested: dict | None = None) -> CallToolResult:
    content = [] if left == "_missing" else [TextContent(type="text", text=left)]
    if right == "_missing":
        return CallToolResult(content=content)
    return CallToolResult(content=content, structured_content=json.loads(right))

server.run(transport="stdio")
"""


def cli(cwd: Path, *args: str | Path) -> tuple[int, dict[str, Any]]:
    result = subprocess.run(
        [CLI, *args, "--json"],
        env={**os.environ, "PATH": os.pathsep.join((str(CLI.parent), os.environ.get("PATH", "")))},
        capture_output=True,
        encoding="utf-8",
        cwd=cwd,
        timeout=30,
    )
    assert result.stderr == ""
    payload: dict[str, Any] = json.loads(result.stdout)
    return result.returncode, payload


def config(
    directory: Path,
    *,
    scenario: str,
    extraction: str = 'adapter="text_lines"',
    flags: str = "require_text_structured_equivalence=true",
    expected: str = "expected_count=1",
    repetitions: int = 1,
) -> Path:
    (directory / "peer.py").write_text(PEER, encoding="utf-8")
    cfg = directory / "workload.toml"
    cfg.write_text(
        f"""version=1
synthetic=true
[server]
transport="stdio"
command={json.dumps(sys.executable, ensure_ascii=False)}
args=["peer.py"]
[workload]
allowed_tools=["value"]
fixture_id="reliability"
repetitions={repetitions}
warmup_runs=0
[[scenarios]]
name="probe"
tool="value"
{scenario}
{flags}
[scenarios.extract]
{extraction}
[scenarios.assert]
unique_ids=false
{expected}
""",
        encoding="utf-8",
    )
    return cfg


@pytest.mark.parametrize(
    ("left", "right", "code", "error"),
    [
        ("0", "0", 0, None),
        ("1", "1", 0, None),
        ("10", "10", 0, None),
        ("1", "2", 1, "channel:text_structured_divergence"),
        ("10", "_missing", 1, "channel:missing_structured_content"),
        ("_missing", "10", 1, "channel:missing_text_content"),
        ("false", "false", 0, None),
        ("null", "null", 1, "channel:missing_structured_content"),
        ('""', '""', 0, None),
        ("[]", "[]", 0, None),
        ("{}", "{}", 0, None),
        ("", "10", 1, "channel:text_invalid_json"),
    ],
)
def test_channel_contract(
    tmp_path: Path, left: str, right: str, code: int, error: str | None
) -> None:
    baseline = tmp_path / "baseline.json"
    out = tmp_path / "current.json"
    # A two-byte valid scalar was already accepted by the v2 producer.
    positive = config(tmp_path, scenario='sizes=[1]\narguments={left="10",right="10"}')
    assert cli(tmp_path, "workload", "run", "-c", positive, "--allow-calls", "-o", baseline)[0] == 0
    cfg = positive
    # Keep configured call arguments/contract identical in each pair; only peer output varies.
    fixed_peer = PEER.replace("json.loads(right)", f"json.loads({right!r})")
    if right == "_missing":
        fixed_peer = PEER.replace('if right == "_missing":', "if True:")
    if left == "_missing":
        fixed_peer = fixed_peer.replace('[] if left == "_missing"', "[] if True")
    else:
        fixed_peer = fixed_peer.replace("text=left", f"text={left!r}")
    (tmp_path / "peer.py").write_text(fixed_peer, encoding="utf-8")
    run_code, report = cli(tmp_path, "workload", "run", "-c", cfg, "--allow-calls", "-o", out)
    assert run_code == code, report
    row = report["scenarios"][0]["results"][0]
    if error is not None:
        assert error in row["errors"]
    for args in (["--allow-calls"], ["--current", out]):
        status, comparison = cli(
            tmp_path, "workload", "check", "-c", cfg, "--baseline", baseline, *args
        )
        assert status == code, comparison


def test_single_byte_scalars_on_each_page_and_trial(tmp_path: Path) -> None:
    cfg = config(
        tmp_path,
        scenario='sizes=[2]\npages=[{left="0",right="0"},{left="1",right="1"}]',
        expected="expected_count=2",
        repetitions=2,
    )
    artifact = tmp_path / "observed.json"
    rc, report = cli(tmp_path, "workload", "run", "-c", cfg, "--allow-calls", "-o", artifact)
    assert rc == 0, report
    row = report["scenarios"][0]["results"][0]
    assert row["call_count"] == 2 and row["sample_count"] == 2
    assert [trial["structured_bytes"] for trial in row["trials"]] == [2, 2]
    status, offline = cli(
        tmp_path, "workload", "check", "-c", cfg, "--baseline", artifact, "--current", artifact
    )
    assert status == 0, offline


def test_structured_json_keeps_array_requirement(tmp_path: Path) -> None:
    cfg = config(
        tmp_path,
        scenario='sizes=[1]\narguments={left="0",right="0"}',
        extraction='adapter="structured_json"',
        expected="expected_count=0",
    )
    code, report = cli(tmp_path, "workload", "run", "-c", cfg, "--allow-calls")
    assert code == 1, report
    assert "extract:expected_array" in report["scenarios"][0]["results"][0]["errors"]


@pytest.mark.parametrize(
    ("options", "diagnostic"),
    [
        ('size_arg="limit"\npages=[{limit=1}]', "size_arg"),
        ('size_arg="limit"\narguments={limit=1}', "size_arg"),
        ("arguments={limit=1}\npages=[{limit=1}]", "identical"),
        ('arguments={page="p{page}"}\npages=[{limit=1}]', "{page}"),
        ('size_arg="limit"\narguments={nested={field=["{page}"]}}', "{page}"),
    ],
)
def test_invalid_effective_arguments_fail_before_live_start_and_offline_read(
    tmp_path: Path, options: str, diagnostic: str
) -> None:
    cfg = config(tmp_path, scenario=f"sizes=[10,20]\n{options}")
    absent = tmp_path / "absent.json"
    commands: list[list[str | Path]] = [
        ["run", "-c", cfg, "--allow-calls"],
        ["check", "-c", cfg, "--baseline", absent, "--current", absent],
    ]
    for command in commands:
        code, result = cli(tmp_path, "workload", *command)
        assert code == 2 and result["error"]["code"] == "config", result
        assert diagnostic in result["error"]["message"], result
        assert not (tmp_path / "peer-started").exists()


def test_explicit_repeats_and_resolved_page_templates(tmp_path: Path) -> None:
    cfg = config(
        tmp_path,
        scenario="sizes=[10,20]\narguments={limit=1}\nallow_duplicate_calls=true",
    )
    rc, report = cli(tmp_path, "workload", "run", "-c", cfg, "--allow-calls")
    assert rc == 0, report
    assert [row["canonical_arguments"] for row in report["scenarios"][0]["results"]] == [
        '{"limit":1}',
        '{"limit":1}',
    ]
    cfg = config(
        tmp_path,
        scenario=(
            'sizes=[10,20]\nsize_arg="limit"\narguments={left="{size}"}\n'
            'pages=[{page="p{page}",right="10"},{page="p{page}",right="20",left="20"}]'
        ),
        flags="",
        expected="expected_count=2",
    )
    rc, output = cli(tmp_path, "workload", "run", "-c", cfg, "--allow-calls")
    assert rc == 0, output
    for size, row in zip([10, 20], output["scenarios"][0]["results"], strict=True):
        assert json.loads(row["canonical_arguments"]) == [
            {"left": str(size), "limit": size, "page": "p0", "right": "10"},
            {"left": "20", "limit": size, "page": "p1", "right": "20"},
        ]


@pytest.mark.parametrize("names", [("path",), ("parent",), ("depth",), ("path", "parent", "depth")])
@pytest.mark.parametrize("nested", [False, True])
def test_tree_metadata_collisions_fail_without_modifying_input(
    names: tuple[str, ...], nested: bool
) -> None:
    original = {"name": "item", **dict.fromkeys(names, "source-value")}
    tree = [{"name": "root", "children": [original]}] if nested else [original]
    payload = {"items": tree}
    result = CallToolResult(content=[], structured_content=payload)
    before = json.dumps(payload)
    projection = assertions.ExtractConfig(
        adapter="structured_json", path=["items"], flatten_children="children"
    )
    for _ in range(2):
        records, errors = assertions.extract_records(result, projection)
        assert records == []
        assert errors == ["extract:tree_metadata_collision"]
        assert json.dumps(result.structured_content) == before


def test_tree_source_and_computed_fields_can_both_be_asserted() -> None:
    original = {
        "name": "root",
        "path": "source/root",
        "parent": "source-parent",
        "depth": 80,
        "children": [{"name": "child", "path": "source/child", "parent": "root-key", "depth": 85}],
    }
    text = json.dumps([original])
    result = CallToolResult(content=[TextContent(type="text", text=text)])
    projection = assertions.ExtractConfig.model_validate(
        {
            "adapter": "text_json",
            "flatten_children": "children",
            "tree_metadata_fields": {
                "path": "tree_path",
                "parent": "tree_parent",
                "depth": "tree_depth",
            },
        }
    )
    for _ in range(2):
        rows, errors = assertions.extract_records(result, projection)
        assert not errors
        spec = assertions.AssertionSpec(
            expected_count=2,
            id_field="tree_path",
            required_fields=["path", "parent", "depth", "tree_path", "tree_parent", "tree_depth"],
            expected_ids=["root", "root/child"],
            exact_records=[
                {
                    "path": "source/root",
                    "parent": "source-parent",
                    "depth": 80,
                    "tree_path": "root",
                    "tree_parent": "",
                    "tree_depth": 0,
                },
                {
                    "path": "source/child",
                    "parent": "root-key",
                    "depth": 85,
                    "tree_path": "root/child",
                    "tree_parent": "root",
                    "tree_depth": 1,
                },
            ],
        )
        assert assertions.evaluate_assertions(rows, spec, size=2).correct
        assert result.content[0].model_dump()["text"] == text


def test_ci_runs_real_independent_workload_gate() -> None:
    workflow = (ROOT / ".github" / "workflows" / "context-budget.yml").read_text(encoding="utf-8")
    assert "mcpbudget workload check" in workflow
    assert "--baseline examples/workload-gate-baseline.json" in workflow
    assert "--output workload-current.json" in workflow
    assert "--revision baseline" in workflow  # retain legacy smoke separately


@pytest.mark.parametrize(
    ("case", "code", "reason"),
    [
        ("normal", 0, None),
        ("inflated", 1, "budget"),
        ("missing", 1, "correctness"),
        ("incompatible", 2, "incompatible"),
    ],
)
def test_independent_gate_negative_controls(
    tmp_path: Path, case: str, code: int, reason: str | None
) -> None:
    baseline = ROOT / "examples" / "workload-gate-baseline.json"
    baseline_before = baseline.read_bytes()
    source = (ROOT / "examples" / "workload-gate.toml").read_text(encoding="utf-8")
    config_path = tmp_path / "gate.toml"
    if case == "incompatible":
        source = source.replace("sizes = [2, 4]", "sizes = [2, 5]")
    elif case != "normal":
        source = source.replace(
            'args = ["examples/workload_gate_server.py"]',
            f'args = ["examples/workload_gate_server.py", "--variant", "{case}"]',
        )
    config_path.write_text(source, encoding="utf-8")
    current = tmp_path / "workload-current.json"
    status, report = cli(
        ROOT,
        "workload",
        "check",
        "-c",
        config_path,
        "--baseline",
        baseline,
        "--allow-calls",
        "--output",
        current,
        "--omit-timing",
    )
    assert baseline.read_bytes() == baseline_before
    assert status == code, report
    if status == 2:
        assert report["error"]["code"] == reason
        assert not current.exists()
        return
    assert current.exists() and current != baseline
    assert report["passed"] == (case == "normal")
    if reason is not None:
        for row in report["scenarios"][0]["results"]:
            assert reason in row["failure_reasons"]
            if reason == "correctness":
                assert row["delta_tokens"] < 0
            else:
                assert row["delta_tokens"] > 0
    offline, offline_report = cli(
        ROOT, "workload", "check", "-c", config_path, "--baseline", baseline, "--current", current
    )
    assert (offline, offline_report) == (status, report)
