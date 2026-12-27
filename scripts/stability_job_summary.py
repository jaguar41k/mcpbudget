"""Run one reviewed catalog-stability command and publish only its verified summary.

Use the same installed Python environment as MCPBudget, not an arbitrary checkout.
No shell, stale-file reuse, or continuation on failure.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

from mcpbudget._stability_output import diagnostic, emit_stdout
from mcpbudget._stability_report import MAX_REPORT_BYTES, json_bytes, load_report, render_markdown


def _read_bounded(path: Path) -> bytes:
    if path.is_symlink() or not path.is_file() or path.stat().st_nlink != 1:
        raise ValueError("missing report")
    with path.open("rb") as stream:
        raw = stream.read(MAX_REPORT_BYTES + 1)
    if not 0 < len(raw) <= MAX_REPORT_BYTES:
        raise ValueError("invalid report size")
    return raw


def main(command: list[str]) -> int:
    try:
        if not command:
            raise ValueError("missing command")
        summary = Path(os.environ["GITHUB_STEP_SUMMARY"])
        with tempfile.TemporaryDirectory(prefix="mcpbudget-stability-") as tmp:
            folder = Path(tmp)
            json_path = folder / "report.json"
            md_path = folder / "report.md"
            result = subprocess.run(
                [*command, "--json", "--output", str(json_path), "--markdown", str(md_path)],
                capture_output=True,
                check=False,
                timeout=3630,
            )
            if result.returncode not in (0, 1):
                # Do not inspect files, append summaries or relay unvalidated
                # subprocess diagnostics on an inconclusive or abnormal run.
                if result.returncode == 2 and not result.stderr:
                    try:
                        report = load_report(result.stdout)
                        if report.exit_code == 2 and result.stdout == json_bytes(report):
                            emit_stdout(result.stdout)
                    except (ValueError, UnicodeError, RecursionError):
                        pass
                diagnostic("Catalog stability did not complete; no summary was published.")
                return 2
            if result.stderr:
                raise ValueError("unexpected stderr")
            report = load_report(result.stdout)
            raw = _read_bounded(json_path)
            saved = load_report(raw)
            markdown = _read_bounded(md_path)
            if (
                report.exit_code != result.returncode
                or saved != report
                or raw != result.stdout
                or raw != json_bytes(report)
                or markdown != render_markdown(report).encode("utf-8")
            ):
                raise ValueError("report does not match the current process or rendering")
            size = summary.stat().st_size if summary.exists() else 0
            if size + len(markdown) > MAX_REPORT_BYTES:
                raise ValueError("summary size limit")
            # Do not publish a positive/negative policy summary if the adapter
            # cannot deliver its verified stdout. A subsequent summary I/O
            # error has exit 2 even though the underlying CLI report is valid.
            if not emit_stdout(result.stdout):
                return 2
            with summary.open("ab") as stream:
                if stream.write(markdown) != len(markdown):
                    raise OSError("short Job Summary write")
            return result.returncode
    except (OSError, KeyError, ValueError, RecursionError, subprocess.TimeoutExpired):
        diagnostic("Incomplete catalog stability check or Job Summary write failure.")
        return 2
    except KeyboardInterrupt:
        diagnostic("Catalog stability Job Summary was interrupted; its append may be incomplete.")
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
