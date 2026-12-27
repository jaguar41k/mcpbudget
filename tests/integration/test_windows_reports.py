"""Cross-platform regression for Windows redirected output and the venv launcher."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from mcpbudget import _demo_lifetime

ROOT = Path(__file__).resolve().parents[2]
CLI = Path(sys.executable).with_name("mcpbudget.exe" if os.name == "nt" else "mcpbudget")


@pytest.mark.parametrize("command", ["plan", "check"])
def test_utf8_explanation_on_legacy_pipes(command: str) -> None:
    args = [str(CLI), "workload", command, "-c", "examples/workload-gate.toml", "--explain"]
    if command == "check":
        pair = "examples/workload-gate-baseline.json"
        args += ["--baseline", pair, "--current", pair]
    outputs = []
    for encoding in ("utf-8", "cp1252", "ascii"):
        p = subprocess.run(
            args,
            cwd=ROOT,
            capture_output=True,
            timeout=60,
            env=dict(os.environ, PYTHONIOENCODING=encoding),
        )
        assert p.returncode == 0 and not p.stderr
        assert p.stdout.decode("utf-8").strip()
        outputs.append(p.stdout)
    assert outputs[0] == outputs[1] == outputs[2]


@pytest.mark.skipif(os.name != "nt", reason="Windows process snapshot")
def test_windows_snapshot_identifies_direct_parent() -> None:
    info = _demo_lifetime._windows_launcher(os.getpid())
    assert info is not None and info[0] == os.getppid()
