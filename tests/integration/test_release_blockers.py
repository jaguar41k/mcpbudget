"""Release preflight must precede both filesystem mutations and server startup."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

CLI = Path(sys.executable).with_name("mcpbudget.exe" if os.name == "nt" else "mcpbudget")
ROOT = Path(__file__).resolve().parents[2]


def invoke(cwd: Path, *args: str | Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [CLI, "workload", *args, "--json"], cwd=cwd, capture_output=True, text=True, timeout=30
    )


def rejected(proc: subprocess.CompletedProcess[str]) -> None:
    assert proc.returncode == 2
    assert not proc.stderr
    assert json.loads(proc.stdout)["error"]["code"] == "config"


@pytest.mark.parametrize("kind", ["unicode", "link", "directory"])
def test_destinations(tmp_path: Path, kind: str) -> None:
    real = tmp_path / "real"
    real.mkdir()
    folder = real
    if kind == "link":
        folder = tmp_path / "via"
        try:
            folder.symlink_to(real, target_is_directory=True)
        except OSError:
            pytest.skip("Directory symlinks unavailable")
    source = (ROOT / "tests/fixtures/filesystem-v2.json").read_bytes()
    baseline = folder / "base.json"
    baseline.write_bytes(source)
    if kind == "unicode":
        a = tmp_path / "review-\u03b1\u0345\u0301"
        b = tmp_path / "review-\u03b1\u0301\u0345"
    else:
        a = tmp_path / "existing.json"
        a.write_bytes(b"keep")
        b = folder
    proc = invoke(
        tmp_path,
        "check",
        "-c",
        ROOT / "benchmarks/filesystem/workload.toml",
        "--baseline",
        baseline,
        "--current",
        baseline,
        "-o",
        a,
        "--csv",
        b,
    )
    print(kind, proc.returncode, a.exists(), b.is_symlink())
    rejected(proc)
    assert baseline.read_bytes() == source
    if kind == "unicode":
        assert not a.exists() and not b.exists()
    else:
        assert a.read_bytes() == b"keep" and b.is_dir()
        assert b.is_symlink() == (kind == "link")


@pytest.mark.parametrize(
    "primary,child,extra",
    [
        ("expected_count=1", "expected_count=0", ""),
        ("unique_ids=true", "manifest_key='list'", "expected_total_ids=['x','y']"),
        ("expected_ids=['x']", "expected_total_ids=['y']", ""),
        ("expected_count=1\nexpected_values={v=true}", "expected_values={v=1}", ""),
    ],
)
def test_preflight(tmp_path: Path, primary: str, child: str, extra: str) -> None:
    def check(name: str, rules: str) -> str:
        return f"""
[[scenarios.checks]]
name="{name}"
extract={{adapter="text_json",path=[]}}
assert={{{rules}}}
"""

    cfg = (
        f"""
version=1
[server]
transport="stdio"
command={json.dumps(sys.executable)}
args=["peer.py"]
[workload]
allowed_tools=["foo"]
fixture_id="case"
fixture_manifest="manifest.json"
repetitions=1
warmup_runs=0
[[scenarios]]
name="items"
tool="foo"
sizes=[1]
extract={{adapter="text_json"}}
[scenarios.assert]
{primary}
"""
        + check("first", child)
        + (check("second", extra) if extra else "")
    )
    (tmp_path / "c.toml").write_text(cfg)
    (tmp_path / "manifest.json").write_text('{"scenarios":{"list":{"1":{"expected_count":1}}}}')
    (tmp_path / "peer.py").write_text("""from pathlib import Path
Path('started').touch()
from mcp.server import MCPServer
s=MCPServer[None]('peer',version='1')
@s.tool()
def foo()->str:
    Path('called').touch()
    return '[{"id":"x","v":true}]'
s.run(transport='stdio')
""")
    (tmp_path / "report").write_bytes(b"keep")

    def files() -> dict[str, bytes]:
        return {p.name: p.read_bytes() for p in tmp_path.iterdir() if p.is_file()}

    before = files()
    proc = invoke(
        tmp_path, "run", "-c", "c.toml", "--allow-calls", "-o", "report", "--csv", "new.csv"
    )
    print(proc.returncode, sorted(files().keys() - before.keys()))
    rejected(proc)
    assert files() == before
