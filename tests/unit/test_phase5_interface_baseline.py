"""Phase 5.0 interface baseline: pin v0.2.0 CLI surface, JSON/CSV contracts, and fingerprints."""

from __future__ import annotations

import csv
import io
import json
from pathlib import Path

from typer.testing import CliRunner

from mcpbudget import _plan_report, assertions, package_version, suite
from mcpbudget.cli import app

ROOT = Path(__file__).resolve().parents[2]
GATE_CONFIG = ROOT / "examples" / "workload-gate.toml"
GATE_BASELINE = ROOT / "examples" / "workload-gate-baseline.json"

EXPECTED_CSV_COLUMNS = (
    "synthetic",
    "server_id",
    "server_version",
    "revision",
    "fixture_id",
    "fixture_fingerprint",
    "encoding",
    "catalog_tokens",
    "scenario",
    "tool",
    "size",
    "call_count",
    "argument_tokens",
    "response_bytes",
    "response_tokens",
    "structured_bytes",
    "structured_tokens",
    "text_tokens",
    "returned_record_count",
    "valid_record_count",
    "tokens_per_useful_result",
    "step_tokens",
    "sample_count",
    "deterministic_across_trials",
    "round_trip_p50_ms",
    "round_trip_p95_ms",
    "tokenization_p50_ms",
    "correct",
    "budget_passed",
    "passed",
    "failure_reasons",
    "errors",
    "budget_violations",
)

EXPECTED_WORKLOAD_PLAN_KEYS = {
    "active_assertions",
    "arguments_included",
    "call_kind",
    "estimated_calls",
    "fixture_fingerprint",
    "fixture_id",
    "issues",
    "kind",
    "limits",
    "pages",
    "plan_version",
    "repetitions",
    "scenario_count",
    "scenarios",
    "server_verified",
    "strict",
    "tokenizer_encoding",
    "transport",
    "valid",
    "warmup_runs",
    "workload_sizes",
}

EXPECTED_WORKLOAD_RUN_TOP_KEYS = {
    "allowed_tools",
    "benchmark_version",
    "catalog",
    "encoding",
    "fixture_fingerprint",
    "fixture_id",
    "max_response_bytes",
    "mcpbudget_version",
    "measurement",
    "passed",
    "protocol_version",
    "request_timeout_seconds",
    "revision",
    "scenarios",
    "sdk_version",
    "serialization",
    "server_id",
    "server_name",
    "server_version",
    "synthetic",
    "tokenizer",
    "transport",
}

EXPECTED_COMPARISON_TOP_KEYS = {
    "baseline_method",
    "baseline_revision",
    "baseline_server_version",
    "baseline_synthetic",
    "benchmark_version",
    "catalog",
    "current_method",
    "current_revision",
    "current_server_version",
    "current_synthetic",
    "encoding",
    "fixture_fingerprint",
    "fixture_id",
    "passed",
    "scenarios",
    "server_id",
}

EXPECTED_COMPARISON_ROW_KEYS = {
    "baseline_bytes",
    "baseline_correct",
    "baseline_errors",
    "baseline_tokens",
    "baseline_tokens_per_useful_result",
    "budget_passed",
    "budget_violations",
    "current_bytes",
    "current_correct",
    "current_tokens",
    "current_tokens_per_useful_result",
    "delta_bytes",
    "delta_percent",
    "delta_tokens",
    "delta_tokens_per_useful_result",
    "errors",
    "failure_reasons",
    "passed",
    "returned_record_count",
    "size",
    "valid_record_count",
}


def test_v020_cli_command_and_option_surface_baseline() -> None:
    runner = CliRunner(env={"NO_COLOR": "1", "TERM": "dumb", "COLUMNS": "120"})
    version_out = runner.invoke(app, ["--version"])
    assert version_out.exit_code == 0
    assert version_out.stdout.strip() == f"mcpbudget {package_version()}"

    cases: list[tuple[list[str], tuple[str, ...]]] = [
        (["--help"], ("inspect", "snapshot", "diff", "check", "benchmark", "workload", "--json")),
        (["inspect", "--help"], ("--config", "--json")),
        (["snapshot", "--help"], ("--config", "--output", "--include-definitions", "--json")),
        (["diff", "--help"], ("baseline", "current", "--json")),
        (["check", "--help"], ("--config", "--baseline", "--current", "--json")),
        (["benchmark", "--help"], ("--config", "--allow-calls", "--revision", "--csv", "--json")),
        (["workload", "--help"], ("plan", "run", "diff", "check", "--json")),
        (["workload", "plan", "--help"], ("--config", "--strict", "--show-arguments", "--json")),
        (
            ["workload", "run", "--help"],
            ("--config", "--allow-calls", "--output", "--csv", "--omit-timing", "--strict"),
        ),
        (["workload", "diff", "--help"], ("baseline", "current", "--json")),
        (
            ["workload", "check", "--help"],
            (
                "--config",
                "--baseline",
                "--current",
                "--allow-calls",
                "--output",
                "--csv",
                "--omit-timing",
                "--strict",
                "--json",
            ),
        ),
    ]
    for args, tokens in cases:
        result = runner.invoke(app, args)
        assert result.exit_code == 0, (args, result.stdout)
        for token in tokens:
            assert token in result.stdout, (args, token, result.stdout)


def test_v020_gate_fingerprints_and_plan_json_schema_baseline() -> None:
    plan, _ = suite.prepare_workload(GATE_CONFIG)
    recorded = json.loads(GATE_BASELINE.read_text(encoding="utf-8"))
    scenario = plan.scenarios[0]

    # Pin exact v0.2.0 format-2 digests matching the checked-in gate baseline.
    assert (
        plan.fixture_fingerprint
        == recorded["fixture_fingerprint"]
        == "d9f87974bbf7f72949c3ff1d6bd37bea6061dcbd3056c301c3a6286e163ae83b"
    )
    assert (
        scenario.extract_fingerprint
        == recorded["scenarios"][0]["extract_fingerprint"]
        == "9e2caf3cba4ff050415e05581cc8d2ac1404b13d6d8787ef3ffafe7560df8d82"
    )
    assert (
        scenario.assert_fingerprint
        == recorded["scenarios"][0]["assert_fingerprint"]
        == "6a7eeb4e4a082dcd3c5b9c6e90ab9ad43eb8704a822cae29142bc4a87c14c09d"
    )

    report = _plan_report.report(GATE_CONFIG, strict=True, show_arguments=False)
    assert set(report.keys()) == EXPECTED_WORKLOAD_PLAN_KEYS
    assert report["kind"] == "workload_plan"
    assert report["plan_version"] == 1
    assert report["strict"] is True
    assert report["valid"] is True
    assert report["server_verified"] is False
    assert report["arguments_included"] is False
    assert report["estimated_calls"] == {"measured": 4, "warmup": 0, "total": 4}
    check_desc = report["scenarios"][0]["sizes"][1]["checks"][0]
    assert check_desc["role"] == "primary"
    assert check_desc["exact_records_mode"] == "listed_fields"
    assert check_desc["active"] == [
        "count",
        "unique_ids",
        "required_fields",
        "text_structured_equivalence",
    ]
    text = _plan_report.render(report)
    assert text.startswith(
        "Local workload plan accepted (strict). MCP server not contacted or verified."
    )
    assert "Planned tools/call: 4 measured + 0 warmup = 4 total" in text


def test_v020_policy_and_limit_edits_preserve_evidence_fingerprints(tmp_path: Path) -> None:
    source = GATE_CONFIG.read_text(encoding="utf-8")
    base_plan, _ = suite.prepare_workload(GATE_CONFIG)

    modified_text = (
        source.replace('revision = "synthetic-v1"', 'revision = "synthetic-v2"')
        .replace(
            "warmup_runs = 0",
            "warmup_runs = 0\nmax_total_calls = 50\nmax_total_duration_seconds = 120.0",
        )
        .replace(
            "max_growth_tokens = 0",
            "max_growth_tokens = 200\nmax_growth_percent = 15.0\n"
            "max_response_tokens = 999\nmax_tokens_per_useful_result = 99.5",
        )
    )
    modified_cfg = tmp_path / "policy-only.toml"
    modified_cfg.write_text(modified_text, encoding="utf-8")
    new_plan, _ = suite.prepare_workload(modified_cfg)

    assert new_plan.fixture_fingerprint == base_plan.fixture_fingerprint
    assert new_plan.scenarios[0].extract_fingerprint == base_plan.scenarios[0].extract_fingerprint
    assert new_plan.scenarios[0].assert_fingerprint == base_plan.scenarios[0].assert_fingerprint
    assert [s.canonical_arguments for s in new_plan.scenarios[0].size_plans] == [
        s.canonical_arguments for s in base_plan.scenarios[0].size_plans
    ]

    # Checked-in baseline must remain valid under the budget- and limit-edited plan.
    baseline = suite.read_workload_baseline(GATE_BASELINE)
    suite.ensure_artifact_matches_plan(baseline, new_plan, label="baseline")


def test_v020_semantic_opt_in_fingerprint_boundaries(tmp_path: Path) -> None:
    def compile_scenario(extract_block: str, assert_block: str) -> tuple[str, str]:
        cfg = tmp_path / "case.toml"
        cfg.write_text(
            f"""version = 1
server_id = "fp-test"
[server]
transport = "stdio"
command = "python"
args = ["unused.py"]
[workload]
fixture_id = "fp-v1"
allowed_tools = ["t"]
repetitions = 1
warmup_runs = 0
[[scenarios]]
name = "s"
tool = "t"
sizes = [1]
[scenarios.extract]
{extract_block}
[scenarios.assert]
{assert_block}
""",
            encoding="utf-8",
        )
        plan, _ = suite.prepare_workload(cfg)
        sc = plan.scenarios[0]
        return sc.extract_fingerprint, sc.assert_fingerprint

    # Historical defaults keep identical fingerprints whether omitted or stated explicitly.
    ext_implicit, ass_implicit = compile_scenario(
        'adapter = "text_lines"',
        'exact_records = [{id = "a", line = "a"}]',
    )
    ext_explicit, ass_explicit = compile_scenario(
        'adapter = "text_lines"\nline_whitespace = "strip"',
        'exact_records = [{id = "a", line = "a"}]\nexact_records_mode = "listed_fields"',
    )
    assert (ext_implicit, ass_implicit) == (ext_explicit, ass_explicit)

    # Enabling opt-in semantic modes changes the corresponding fingerprint.
    ext_preserve, ass_full = compile_scenario(
        'adapter = "text_lines"\nline_whitespace = "preserve"',
        'exact_records = [{id = "a", line = "a"}]\nexact_records_mode = "full"',
    )
    assert ext_preserve != ext_implicit
    assert ass_full != ass_implicit

    _, ass_pages = compile_scenario(
        'adapter = "text_lines"',
        'exact_records = [{id = "a", line = "a"}]\nexpected_page_counts = [1]',
    )
    assert ass_pages != ass_implicit


def test_v020_csv_columns_and_formula_neutralization_baseline() -> None:
    assert suite.SUITE_CSV_COLUMNS == EXPECTED_CSV_COLUMNS
    baseline = suite.read_workload_baseline(GATE_BASELINE)
    payload = baseline.to_payload(omit_timing=True)
    rendered = suite.render_suite_csv(payload)
    rows = list(csv.reader(io.StringIO(rendered)))
    assert tuple(rows[0]) == EXPECTED_CSV_COLUMNS
    assert len(rows) == 3
    assert rows[1][10] == "2" and rows[2][10] == "4"
    assert rows[2][14] == "118" and rows[2][20] == "29.5"

    # Neutralize formula prefixes including leading whitespace.
    for raw in ("=1+1", "+SUM(A1)", "-2", "@cmd", "  =1+1", "\t=1+1"):
        assert suite._safe_csv_text(raw).startswith("'")


def test_v020_comparison_json_schema_and_diff_vs_check_semantics() -> None:
    plan, _ = suite.prepare_workload(GATE_CONFIG)
    baseline = suite.read_workload_baseline(GATE_BASELINE)
    assert set(baseline.to_payload(omit_timing=True).keys()) == EXPECTED_WORKLOAD_RUN_TOP_KEYS

    # Check mode grants a boolean verdict.
    checked = suite.compare_workloads(baseline, baseline, enforce_budgets=True, plan=plan)
    assert set(checked.keys()) == EXPECTED_COMPARISON_TOP_KEYS
    assert checked["passed"] is True
    for row in checked["scenarios"][0]["results"]:
        assert set(row.keys()) == EXPECTED_COMPARISON_ROW_KEYS
        assert row["passed"] is True
        assert row["budget_passed"] is True
        assert row["failure_reasons"] == []
    check_text = suite.render_suite_comparison(checked, checking=True)
    assert "PASS  All workload correctness and budget policies satisfied." in check_text

    # Diff mode is informational only (passed is None, never PASS).
    diffed = suite.compare_workloads(baseline, baseline, enforce_budgets=False)
    assert set(diffed.keys()) == EXPECTED_COMPARISON_TOP_KEYS
    assert diffed["passed"] is None
    for row in diffed["scenarios"][0]["results"]:
        assert set(row.keys()) == EXPECTED_COMPARISON_ROW_KEYS
        assert row["passed"] is None
        assert row["budget_passed"] is None
    diff_text = suite.render_suite_comparison(diffed, checking=False)
    assert "unassessed" in diff_text
    assert "PASS  All workload correctness" not in diff_text


def test_documented_planner_known_limitations_still_fail_at_runtime() -> None:
    # Documented limitation 1 (docs/semantic-validation.md):
    # unordered full set + ordered partial check without fixed positions passes planning,
    # while runtime rejects every permutation.
    complete = assertions.compose_assertions(
        assertions.AssertionSpec(
            ordered=False,
            exact_records_mode="full",
            exact_records=[{"id": "a", "v": 1}, {"id": "b", "v": 2}],
        ),
        None,
        2,
    )
    partial = assertions.compose_assertions(
        assertions.AssertionSpec(
            ordered=True,
            unique_ids=False,
            exact_records=[{"v": 1}, {"v": 1}],
        ),
        None,
        2,
    )
    assertions.validate_shared_projection([complete, partial])
    for candidate in (
        [{"id": "a", "v": 1}, {"id": "b", "v": 2}],
        [{"id": "b", "v": 2}, {"id": "a", "v": 1}],
    ):
        assert assertions.evaluate_assertions(candidate, complete).correct is True
        assert assertions.evaluate_assertions(candidate, partial).correct is False

    # Documented limitation 2 (cyclic 3-way partial join without a full set):
    # each pair has a witness, planner allows it, runtime catches any concrete 2-row output.
    c1 = assertions.compose_assertions(
        assertions.AssertionSpec(
            id_field="a",
            ordered=False,
            exact_records=[{"a": 0, "b": 0}, {"a": 1, "b": 1}],
        ),
        None,
        2,
    )
    c2 = assertions.compose_assertions(
        assertions.AssertionSpec(
            id_field="b",
            ordered=False,
            exact_records=[{"b": 0, "c": 0}, {"b": 1, "c": 1}],
        ),
        None,
        2,
    )
    c3 = assertions.compose_assertions(
        assertions.AssertionSpec(
            id_field="c",
            ordered=False,
            exact_records=[{"c": 0, "a": 1}, {"c": 1, "a": 0}],
        ),
        None,
        2,
    )
    assertions.validate_shared_projection([c1, c2, c3])
    concrete_row_sets = [
        [{"a": 0, "b": 0, "c": 0}, {"a": 1, "b": 1, "c": 1}],
        [{"a": 0, "b": 0, "c": 1}, {"a": 1, "b": 1, "c": 0}],
    ]
    for rows in concrete_row_sets:
        assert not all(assertions.evaluate_assertions(rows, spec).correct for spec in (c1, c2, c3))
