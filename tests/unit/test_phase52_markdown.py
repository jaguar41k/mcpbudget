"""PR report boundaries and CI adapter failure modes."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from mcpbudget import _markdown, _transparency, suite
from tests.unit.test_phase5_verification_transparency import (
    _make_baseline,
    _trial,
    _write_plan_toml,
)

WRAPPER = Path(__file__).resolve().parents[2] / "scripts" / "job_summary.py"


@pytest.mark.parametrize(
    "mode,expected", [("full", "not_configured"), ("listed_fields", "insufficient_evidence")]
)
def test_single_empty_template_order(tmp_path: Path, mode: str, expected: str) -> None:
    cfg = _write_plan_toml(
        tmp_path,
        repetitions=1,
        assert_block=(f'unique_ids = false\nexact_records_mode = "{mode}"\nexact_records = [{{}}]'),
    )
    plan, _ = suite.prepare_workload(cfg)
    base = _make_baseline(plan, trials_by_size={2: [_trial(returned=1, valid=1)]})
    cmp = suite.compare_workloads(base, base, enforce_budgets=True, plan=plan)
    view = _transparency.build_check_explanation(plan, base, base, cmp)
    props = view.scenarios[0].sizes[0].projections[0].properties
    assert next(p.state for p in props if p.name == "record_order") == expected


def test_unknown_error_with_page_evidence_and_untrusted_fields(tmp_path: Path) -> None:
    cfg = _write_plan_toml(
        tmp_path, repetitions=1, assert_block="expected_count = 2\nexpected_page_counts = [2]"
    )
    plan, _ = suite.prepare_workload(cfg)
    good = _make_baseline(plan, trials_by_size={2: [_trial(page_counts=[2])]})
    bad = _make_baseline(
        plan, trials_by_size={2: [_trial(page_counts=[2], valid=1, errors=["future_SECRET"])]}
    )
    cmp = suite.compare_workloads(good, bad, enforce_budgets=True, plan=plan)
    view = _transparency.build_check_explanation(plan, good, bad, cmp)
    scenario = view.scenarios[0]
    row = scenario.sizes[0]
    props = row.projections[0].properties
    pages = next(p for p in props if p.name == "page_counts")
    assert pages.state == "insufficient_evidence"
    assert "unrecognized projection error" in pages.detail
    assert "counts unavailable" not in pages.detail
    attack = "SECRET\n| `[x](url)\r<script>\x1b[31m\u202e"
    injected = replace(
        row, baseline_trial_errors=(("extract:" + attack, "check:" + attack + ":count"),)
    )
    unsafe = replace(scenario, name=attack, tool=attack, sizes=(injected,))
    report = _markdown.render(
        replace(view, tokenizer=attack, scenarios=(unsafe,), header_lines=(attack,))
    )
    assert "Current errors · `unknown`" in report and "Baseline errors · `unknown`" in report
    for secret in ("SECRET", "<script>", "[x]", "\x1b", "\u202e", "\r"):
        assert secret not in report


@pytest.mark.parametrize(
    "rc,case,expected",
    [
        (0, "normal", 0),
        (1, "normal", 1),
        (2, "normal", 2),
        (0, "empty", 2),
        (1, "broken", 2),
        (0, "wrong", 2),
        (1, "missing", 2),
        (0, "partial", 2),
        (0, "flipped", 2),
        (0, "number", 2),
        (0, "no_rows", 2),
        (0, "duplicate", 2),
        (0, "nan", 2),
        (1, "contradiction", 2),
    ],
)
def test_job_summary(tmp_path: Path, rc: int, case: str, expected: int) -> None:
    summary = tmp_path / "summary"
    summary.write_bytes(b"earlier step\n")
    passed = rc == 0
    data = json.dumps(
        {
            "passed": (1 if case == "number" else passed != (case == "wrong")),
            "scenarios": []
            if case == "no_rows"
            else [{"results": [{"passed": passed or case == "contradiction"}]}],
        }
    )
    raw = {
        "empty": "",
        "broken": "{",
        "duplicate": '{"passed":false,' + data[1:],
        "nan": '{"count":NaN,' + data[1:],
    }.get(case, data)
    title = "PASS (exit 0)" if passed != (case == "flipped") else "FAIL (exit 1)"
    md = f"## MCPBudget · {title}\n\n### Measurement\n\n<!-- mcpbudget:complete -->\n"
    if case == "partial":
        md = md[:-10]
    fake = tmp_path / "fake.py"
    fake.write_text(
        "import sys, pathlib\n"
        "target = pathlib.Path(sys.argv[sys.argv.index('--markdown')+1])\n"
        "assert not target.exists() and '--json' in sys.argv\n"
        + ("" if case == "missing" else f"target.write_bytes({md.encode()!r})\n")
        + f"sys.stdout.write({raw!r})\nsys.exit({rc})\n",
        encoding="utf-8",
    )
    result = subprocess.run(
        [sys.executable, str(WRAPPER), sys.executable, str(fake)],
        capture_output=True,
        env={**os.environ, "GITHUB_STEP_SUMMARY": str(summary)},
        check=False,
    )
    assert result.returncode == expected
    assert result.stdout == raw.encode()
    assert summary.read_bytes() == b"earlier step\n" + (md.encode() if expected != 2 else b"")
