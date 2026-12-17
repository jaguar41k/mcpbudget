"""Verify the exact wheel and sdist in separate clean virtual environments."""

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from scripts.release_gate import GateError, package_paths

ROOT = Path(__file__).resolve().parents[1]
GATE_CONFIG = ROOT / "examples/workload-gate.toml"
GATE_BASELINE = ROOT / "examples/workload-gate-baseline.json"


def _checks(cli: Path, version: str, scratch: Path, env: dict[str, str]) -> None:
    def call(*args: str | Path, code: int = 0) -> str:
        result = subprocess.run(
            [cli, *args],
            cwd=ROOT,
            env=env,
            encoding="utf-8",
            capture_output=True,
            check=False,
            timeout=120,
        )
        if result.returncode != code or result.stderr:
            raise GateError(f"Installed CLI returned {result.returncode}; expected {code}.")
        return result.stdout

    def payload(*args: str | Path, code: int = 0) -> dict[str, Any]:
        value = json.loads(call(*args, "--json", code=code))
        if not isinstance(value, dict):
            raise GateError("Installed CLI did not emit a JSON object.")
        return value

    if call("--version").strip() != f"mcpbudget {version}" or not call("--help").strip():
        raise GateError("Installed version or help did not match the candidate.")
    if payload("inspect", "-c", "examples/demo.toml").get("total_schema_tokens") != 171:
        raise GateError("Installed inspect did not measure the expected synthetic catalog.")
    if (
        payload("check", "-c", "examples/demo.toml", "--baseline", "examples/baseline.json").get(
            "passed"
        )
        is not True
    ):
        raise GateError("Installed catalog check did not pass.")
    if payload("workload", "check", code=2).get("error", {}).get("code") != "usage":
        raise GateError("Installed CLI did not use JSON for argument errors.")

    current = scratch / "current.json"
    baseline_bytes = GATE_BASELINE.read_bytes()
    compare = ("workload", "check", "--baseline", GATE_BASELINE)
    live = payload(
        *compare, "-c", GATE_CONFIG, "--allow-calls", "--output", current, "--omit-timing"
    )
    offline = payload(*compare, "-c", GATE_CONFIG, "--current", current)
    if live.get("passed") is not True or live != offline:
        raise GateError("Installed CLI live and offline checks did not agree.")
    print("  gate normal: exit 0, live equals offline", flush=True)

    source = GATE_CONFIG.read_text(encoding="utf-8")
    marker = 'args = ["examples/workload_gate_server.py"]'
    if source.count(marker) != 1:
        raise GateError("Cannot locate the expected synthetic peer command.")
    for mode, reason in (("inflated", "budget"), ("missing", "correctness")):
        path = scratch / f"{mode}.toml"
        path.write_text(
            source.replace(
                marker, f'args = ["examples/workload_gate_server.py", "--variant", "{mode}"]'
            ),
            encoding="utf-8",
        )
        failed = payload(*compare, "-c", path, "--allow-calls", code=1)
        rows = [row for scenario in failed["scenarios"] for row in scenario["results"]]
        if failed.get("passed") is not False or [row["size"] for row in rows] != [2, 4]:
            raise GateError("Negative control did not cover both expected workload sizes.")
        for row in rows:
            if row["failure_reasons"] != [reason]:
                raise GateError("Negative control returned the wrong failure reason.")
            if reason == "budget" and (
                row["delta_tokens"] <= 0
                or row["budget_violations"] != ["max_growth_tokens"]
                or row["current_correct"] is not True
            ):
                raise GateError("Inflation control did not isolate token-budget growth.")
            if reason == "correctness" and (
                row["delta_tokens"] >= 0
                or "count" not in row["errors"]
                or row["current_correct"] is not False
            ):
                raise GateError("Missing-record control did not isolate loss of required data.")
        print(f"  gate {mode}: exit 1, {reason}", flush=True)

    incompatible = scratch / "incompatible.toml"
    incompatible.write_text(source.replace("sizes = [2, 4]", "sizes = [2, 5]"), encoding="utf-8")
    report = payload(*compare, "-c", incompatible, "--allow-calls", code=2)
    if report.get("error", {}).get("code") != "incompatible":
        raise GateError("Changed workload plan was not recognized as incompatible.")
    if GATE_BASELINE.read_bytes() != baseline_bytes:
        raise GateError("Installed workload check changed the checked-in reference.")
    print("  gate incompatible: exit 2, baseline unchanged", flush=True)


def check(dist: Path, version: str, *, offline: bool) -> None:
    artifacts = package_paths(dist.resolve(), version)
    uv = ["uv", "--offline"] if offline else ["uv"]
    with tempfile.TemporaryDirectory(prefix="mcpbudget-install-") as directory:
        parent = Path(directory)
        dependencies = parent / "locked-requirements.txt"
        subprocess.run(
            [*uv, "export", "--locked", "--no-dev", "--no-emit-project", "-o", str(dependencies)],
            cwd=ROOT,
            check=True,
            stdout=subprocess.DEVNULL,
        )
        for kind, artifact in zip(("wheel", "sdist"), artifacts, strict=True):
            scratch = parent / kind
            scratch.mkdir()
            venv = scratch / "venv"
            subprocess.run([*uv, "venv", "--python", sys.executable, str(venv)], check=True)
            bin_dir = venv / ("Scripts" if os.name == "nt" else "bin")
            python = bin_dir / ("python.exe" if os.name == "nt" else "python")
            cli = bin_dir / ("mcpbudget.exe" if os.name == "nt" else "mcpbudget")
            subprocess.run(
                [*uv, "pip", "install", "--python", str(python), "-r", str(dependencies)],
                check=True,
            )
            subprocess.run(
                [*uv, "pip", "install", "--python", str(python), "--no-deps", str(artifact)],
                check=True,
            )
            env = {
                key: value
                for key, value in os.environ.items()
                if key not in ("PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV")
            }
            env["PATH"] = os.pathsep.join((str(bin_dir), env.get("PATH", "")))
            subprocess.run(
                [
                    python,
                    "-I",
                    "-c",
                    "import mcpbudget,sys; from pathlib import Path; "
                    "path=Path(mcpbudget.__file__).resolve(); "
                    "sys.exit(not path.is_relative_to(Path(sys.prefix).resolve()))",
                ],
                cwd=scratch,
                check=True,
                env=env,
            )
            print(f"Installed {kind}: {artifact.name}", flush=True)
            _checks(cli, version, scratch, env)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dist", type=Path)
    parser.add_argument("--version", required=True)
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args()
    try:
        check(args.dist, args.version, offline=args.offline)
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        parser.exit(1, f"Installed release verification failed: {exc}\n")


if __name__ == "__main__":
    main()
