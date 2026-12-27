"""Run one workload check, preserving JSON stdout and its verified exit status."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path


def _unique(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError
    return result


def _reject_constant(_: str) -> None:
    raise ValueError


def _complete(raw: bytes, markdown: bytes, status: int) -> bool:
    data = json.loads(
        raw.decode("utf-8"), object_pairs_hook=_unique, parse_constant=_reject_constant
    )
    if not isinstance(data, dict) or data.get("passed") is not (status == 0):
        return False
    scenarios = data.get("scenarios")
    if not isinstance(scenarios, list) or not scenarios:
        return False
    all_passed = True
    for scenario in scenarios:
        rows = scenario.get("results") if isinstance(scenario, dict) else None
        if (
            not isinstance(rows, list)
            or not rows
            or any(
                not isinstance(row, dict) or not isinstance(row.get("passed"), bool) for row in rows
            )
        ):
            return False
        all_passed = all_passed and all(row["passed"] for row in rows)
    if data["passed"] is not all_passed:
        return False
    verdict = "PASS (exit 0)" if status == 0 else "FAIL (exit 1)"
    report = markdown.decode("utf-8")
    return (
        report.startswith(f"## MCPBudget · {verdict}\n")
        and report.endswith("\n<!-- mcpbudget:complete -->\n")
        and "\n### Measurement\n" in report
    )


def main(command: list[str]) -> int:
    try:
        summary = Path(os.environ["GITHUB_STEP_SUMMARY"])
        with tempfile.TemporaryDirectory() as tmp:
            report = Path(tmp) / "summary.md"
            result = subprocess.run(
                [*command, "--json", "--markdown", str(report)], stdout=subprocess.PIPE, check=False
            )
            sys.stdout.buffer.write(result.stdout)
            sys.stdout.buffer.flush()
            if result.returncode not in (0, 1):
                return result.returncode if result.returncode > 0 else 2
            markdown = report.read_bytes()
            if not _complete(result.stdout, markdown, result.returncode):
                raise ValueError
            # GitHub limits a step summary to 1 MiB. Never upload a truncated check.
            if len(markdown) > 1024 * 1024:
                raise ValueError
            with summary.open("ab") as stream:
                stream.write(markdown)
            return result.returncode
    except (OSError, KeyError, ValueError, RecursionError):
        print("Incomplete workload check or Job Summary write failure.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
