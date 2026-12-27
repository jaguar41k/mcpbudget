"""Phase 5.1 unit tests for the shared verification-transparency model (_transparency.py)."""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pytest

from mcpbudget import _plan_report, _transparency, suite
from mcpbudget.models import InspectionError
from mcpbudget.tokenizers import Tiktoken

ROOT = Path(__file__).resolve().parents[2]
GATE_CONFIG = ROOT / "examples" / "workload-gate.toml"
GATE_BASELINE = ROOT / "examples" / "workload-gate-baseline.json"
PLAN_EXAMPLE = ROOT / "examples" / "workload-plan.toml"

FORBIDDEN_OVERCLAIMS = (
    "100% verified",
    "100% of data",
    "all data verified",
    "money saved",
    "billing saved",
    "model received",
)


def _make_baseline(
    plan: suite.WorkloadExecutionPlan,
    *,
    trials_by_size: dict[int, list[dict[str, Any]]],
    run_budget: dict[str, Any] | None = None,
) -> suite.WorkloadBaseline:
    sc_plan = plan.scenarios[0]
    eff_budget = suite.WorkloadBudget(**(run_budget or {}))
    results: list[dict[str, Any]] = []
    prev_tokens: int | None = None
    all_passed = True
    for sz_plan in sc_plan.size_plans:
        raw_trials = trials_by_size[sz_plan.size]
        groups: dict[str, int] = {}
        assigned: list[dict[str, Any]] = []
        for item in raw_trials:
            key = str(sorted((k, v) for k, v in item.items() if k != "content_group"))
            assigned.append({**item, "content_group": groups.setdefault(key, len(groups))})
        trial_models = [suite._Trial.model_validate(item) for item in assigned]
        summary = suite._summarize_trials(trial_models)
        exact_cost = suite._exact_tokens_per_useful(
            summary["response_tokens"], summary["valid_record_count"], correct=summary["correct"]
        )
        violations = suite._evaluate_absolute_budgets(
            summary["response_tokens"], exact_cost, eff_budget
        )
        budget_passed = not violations
        reasons: list[str] = []
        if not summary["correct"]:
            reasons.append("correctness")
        if not budget_passed:
            reasons.append("budget")
        row_passed = not reasons
        all_passed = all_passed and row_passed
        step = summary["response_tokens"] - prev_tokens if prev_tokens is not None else None
        prev_tokens = summary["response_tokens"]
        results.append(
            {
                "size": sz_plan.size,
                "call_count": sz_plan.call_count,
                "canonical_arguments": sz_plan.canonical_arguments,
                "argument_tokens": 5,
                **summary,
                "trials": [trial.model_dump() for trial in trial_models],
                "step_tokens": step,
                "warmup_runs": plan.warmup_runs,
                "budget_passed": budget_passed,
                "budget_violations": violations,
                "failure_reasons": reasons,
                "passed": row_passed,
            }
        )
    tool_bytes = 40
    payload = {
        "benchmark_version": suite.BENCHMARK_VERSION,
        "synthetic": True,
        "server_id": plan.server_id,
        "server_name": "synthetic-server",
        "server_version": "1.0.0",
        "revision": "rev-1",
        "transport": plan.transport,
        "protocol_version": "2026-07-28",
        "sdk_version": "2.3.0",
        "mcpbudget_version": "0.2.0",
        "tokenizer": Tiktoken.name,
        "encoding": plan.encoding,
        "serialization": suite.SERIALIZATION_ID,
        "measurement": suite.MEASUREMENT_ID,
        "fixture_id": plan.fixture_id,
        "fixture_fingerprint": plan.fixture_fingerprint,
        "allowed_tools": list(plan.allowed_tools),
        "max_response_bytes": plan.max_response_bytes,
        "request_timeout_seconds": plan.request_timeout_seconds,
        "catalog": {
            "tool_count": len(plan.allowed_tools),
            "total_schema_tokens": 20 * len(plan.allowed_tools),
            "total_schema_bytes": tool_bytes * len(plan.allowed_tools)
            + len(plan.allowed_tools)
            + 1,
            "catalog_sha256": "a" * 64,
            "allowed_tool_definitions": {
                name: {"tokens": 20, "bytes": tool_bytes, "sha256": "b" * 64}
                for name in plan.allowed_tools
            },
        },
        "scenarios": [
            {
                "name": sc_plan.name,
                "tool": sc_plan.tool,
                "sizes": list(sc_plan.sizes),
                "extract_fingerprint": sc_plan.extract_fingerprint,
                "assert_fingerprint": sc_plan.assert_fingerprint,
                "run_budget": eff_budget.model_dump(),
                "results": results,
            }
        ],
        "passed": all_passed,
    }
    return suite.WorkloadBaseline.model_validate(payload)


def _trial(
    *,
    tokens: int = 100,
    nbytes: int = 300,
    struct_tokens: int = 40,
    struct_bytes: int = 120,
    text_tokens: int = 40,
    returned: int = 2,
    valid: int | None = None,
    secondary_counts: dict[str, int] | None = None,
    page_counts: list[int] | None = None,
    secondary_page_counts: dict[str, list[int]] | None = None,
    errors: list[str] | None = None,
    content_group: int = 0,
) -> dict[str, Any]:
    out: dict[str, Any] = {
        "response_tokens": tokens,
        "response_bytes": nbytes,
        "structured_tokens": struct_tokens,
        "structured_bytes": struct_bytes,
        "text_tokens": text_tokens,
        "returned_record_count": returned,
        "valid_record_count": returned if valid is None else valid,
        "secondary_counts": {} if secondary_counts is None else secondary_counts,
        "errors": [] if errors is None else errors,
        "content_group": content_group,
    }
    if page_counts is not None:
        out["page_record_counts"] = page_counts
    if secondary_page_counts is not None:
        out["secondary_page_record_counts"] = secondary_page_counts
    return out


def _write_plan_toml(
    tmp_path: Path,
    *,
    name: str = "case.toml",
    budgets_block: str = "",
    scenario_budgets_block: str = "",
    extract_block: str = 'adapter = "structured_json"\npath = ["items"]',
    assert_block: str = 'expected_count = 2\nunique_ids = true\nrequired_fields = ["id", "v"]',
    secondary_block: str = "",
    require_channel_eq: bool = True,
    repetitions: int = 2,
) -> Path:
    cfg = tmp_path / name
    cfg.write_text(
        f"""version = 1
server_id = "unit-transparency"
synthetic = true

[server]
transport = "stdio"
command = "python"
args = ["never-started.py"]

[workload]
fixture_id = "unit-v1"
allowed_tools = ["list_items"]
repetitions = {repetitions}
warmup_runs = 0

[budgets]
{budgets_block}

[[scenarios]]
name = "items"
tool = "list_items"
sizes = [2]
size_arg = "limit"
require_text_structured_equivalence = {"true" if require_channel_eq else "false"}
{scenario_budgets_block}

[scenarios.extract]
{extract_block}

[scenarios.assert]
{assert_block}
{secondary_block}
""",
        encoding="utf-8",
    )
    return cfg


def test_plan_explanation_only_emits_configuration_states_and_never_pass(tmp_path: Path) -> None:
    # 1. Accepted strict plan
    rep_ok, plan_ok = _plan_report.compile_report(GATE_CONFIG, strict=True, show_arguments=False)
    exp_ok = _transparency.build_plan_explanation(plan_ok, rep_ok)
    assert exp_ok.mode == "plan" and exp_ok.valid is True and exp_ok.passed is None
    for sc in exp_ok.scenarios:
        for b in sc.configured_budgets:
            assert b.state in ("configured", "not_configured")
        for sz in sc.sizes:
            for proj in sz.projections:
                assert proj.overall_state is None
                for prop in proj.properties:
                    assert prop.state in ("configured", "not_configured")
                    assert prop.baseline_state is None and prop.current_state is None
    rendered_ok = _transparency.render_explanation(exp_ok)
    assert "WORKLOAD PLAN EXPLANATION: ACCEPTED (strict)" in rendered_ok
    assert "MCP server not contacted or verified" in rendered_ok
    assert "Client boundary:" in rendered_ok
    for forbidden in ("[verified]", "[failed]", "[insufficient_evidence]", "VERDICT: PASS"):
        assert forbidden not in rendered_ok
    for claim in FORBIDDEN_OVERCLAIMS:
        assert claim not in rendered_ok.lower()

    # 2. Rejected strict plan (warning blocks --strict)
    rep_rej, plan_rej = _plan_report.compile_report(PLAN_EXAMPLE, strict=True, show_arguments=False)
    exp_rej = _transparency.build_plan_explanation(plan_rej, rep_rej)
    assert exp_rej.valid is False
    rendered_rej = _transparency.render_explanation(exp_rej)
    assert "WORKLOAD PLAN EXPLANATION: REJECTED (strict)" in rendered_rej
    assert "ACCEPTED" not in rendered_rej
    assert "VERDICT: PASS" not in rendered_rej
    assert "assertions.completeness_not_verified" in rendered_rej

    # 3. Compile failure (contradictory assertions -> plan is None)
    bad_cfg = _write_plan_toml(
        tmp_path,
        name="bad.toml",
        assert_block="expected_count = 1\ncount_equals_size = true",
    )
    rep_bad, plan_bad = _plan_report.compile_report(bad_cfg, strict=False, show_arguments=False)
    assert plan_bad is None and rep_bad["valid"] is False
    exp_bad = _transparency.build_plan_explanation(plan_bad, rep_bad)
    rendered_bad = _transparency.render_explanation(exp_bad)
    assert "WORKLOAD PLAN EXPLANATION: REJECTED" in rendered_bad
    assert "ACCEPTED" not in rendered_bad
    assert "Configuration failed validation" in rendered_bad


def test_check_explanation_rejects_unassessed_diff_comparison() -> None:
    plan, _ = suite.prepare_workload(GATE_CONFIG)
    baseline = suite.read_workload_baseline(GATE_BASELINE)
    diff_report = suite.compare_workloads(baseline, baseline, enforce_budgets=False)
    assert diff_report["passed"] is None
    with pytest.raises(InspectionError, match="enforced workload check"):
        _transparency.build_check_explanation(plan, baseline, baseline, diff_report)


def test_extraction_failure_marks_record_predicates_insufficient_evidence_and_preserves_channel(
    tmp_path: Path,
) -> None:
    cfg = _write_plan_toml(
        tmp_path,
        assert_block=(
            'expected_count = 2\nunique_ids = true\nrequired_fields = ["id", "v"]\n'
            'exact_records = [{ id = "a", v = 1 }, { id = "b", v = 2 }]'
        ),
        require_channel_eq=True,
    )
    plan, _ = suite.prepare_workload(cfg)
    good = _make_baseline(plan, trials_by_size={2: [_trial(), _trial()]})
    bad_extract = _make_baseline(
        plan,
        trials_by_size={
            2: [
                _trial(
                    returned=0,
                    valid=0,
                    errors=["extract:missing_path", "count", "exact_records"],
                ),
                _trial(
                    returned=0,
                    valid=0,
                    errors=["extract:missing_path", "count", "exact_records"],
                ),
            ]
        },
    )
    comp = suite.compare_workloads(good, bad_extract, enforce_budgets=True, plan=plan)
    exp = _transparency.build_check_explanation(plan, good, bad_extract, comp)
    assert exp.passed is False
    proj = exp.scenarios[0].sizes[0].projections[0]
    props = {p.name: p for p in proj.properties}
    assert proj.overall_state == "failed"
    assert props["extraction"].state == "failed"
    assert props["extraction"].error_codes == ("extract:missing_path",)
    # All record-level predicates must stay insufficient_evidence, never verified!
    for name in ("record_count", "unique_ids", "required_fields", "exact_records", "record_order"):
        assert props[name].state == "insufficient_evidence", (name, props[name])
    # Channel equivalence runs independently on CallToolResult.
    assert props["text_structured_equivalence"].state == "verified"

    # If channel divergence ALSO occurred alongside extraction failure, channel reports failed.
    bad_both = _make_baseline(
        plan,
        trials_by_size={
            2: [
                _trial(
                    returned=0,
                    valid=0,
                    errors=[
                        "extract:missing_path",
                        "count",
                        "exact_records",
                        "channel:text_structured_divergence",
                    ],
                ),
                _trial(
                    returned=0,
                    valid=0,
                    errors=["extract:missing_path", "count", "exact_records"],
                ),
            ]
        },
    )
    comp2 = suite.compare_workloads(good, bad_both, enforce_budgets=True, plan=plan)
    exp2 = _transparency.build_check_explanation(plan, good, bad_both, comp2)
    props2 = {p.name: p for p in exp2.scenarios[0].sizes[0].projections[0].properties}
    assert props2["text_structured_equivalence"].state == "failed"
    assert "trial 1" in props2["text_structured_equivalence"].detail


def test_empty_allowed_set_and_non_strict_empty_result_never_claim_values_verified(
    tmp_path: Path,
) -> None:
    # 1. Explicitly allowed empty set: expected_count=0 with exact_records=[], unique_ids=true
    cfg = _write_plan_toml(
        tmp_path,
        name="empty-allowed.toml",
        assert_block=(
            'expected_count = 0\nunique_ids = true\nrequired_fields = ["id", "v"]\n'
            "exact_records = []"
        ),
    )
    plan, _ = suite.prepare_workload(cfg)
    empty = _make_baseline(plan, trials_by_size={2: [_trial(returned=0), _trial(returned=0)]})
    comp = suite.compare_workloads(empty, empty, enforce_budgets=True, plan=plan)
    assert comp["passed"] is True
    exp = _transparency.build_check_explanation(plan, empty, empty, comp)
    sz = exp.scenarios[0].sizes[0]
    proj = sz.projections[0]
    props = {p.name: p for p in proj.properties}
    assert proj.empty_result is True
    assert props["record_count"].state == "verified"
    assert props["text_structured_equivalence"].state == "verified"
    for name in ("unique_ids", "required_fields", "exact_records", "record_order"):
        assert props[name].state == "insufficient_evidence", (name, props[name])
    rendered = _transparency.render_explanation(exp)
    assert "Per useful result: n/a -> n/a" in rendered
    assert "Zero records observed" in rendered

    # 2. Non-strict plan without expected_count receiving 0 records
    weak_cfg = _write_plan_toml(
        tmp_path,
        name="empty-weak.toml",
        assert_block='unique_ids = true\nrequired_fields = ["id", "v"]',
    )
    weak_plan, _ = suite.prepare_workload(weak_cfg)
    weak_empty = _make_baseline(
        weak_plan, trials_by_size={2: [_trial(returned=0), _trial(returned=0)]}
    )
    weak_comp = suite.compare_workloads(
        weak_empty, weak_empty, enforce_budgets=True, plan=weak_plan
    )
    weak_exp = _transparency.build_check_explanation(weak_plan, weak_empty, weak_empty, weak_comp)
    weak_proj = weak_exp.scenarios[0].sizes[0].projections[0]
    weak_props = {p.name: p for p in weak_proj.properties}
    assert weak_proj.overall_state == "insufficient_evidence"
    assert weak_props["record_count"].state == "not_configured"
    assert weak_props["unique_ids"].state == "insufficient_evidence"
    assert weak_props["required_fields"].state == "insufficient_evidence"


def test_combined_error_codes_do_not_overclaim_order_or_implicit_unique_ids(
    tmp_path: Path,
) -> None:
    # 1. Ordered expected_ids fails with ids_or_order -> record_order is insufficient_evidence
    cfg_ids = _write_plan_toml(
        tmp_path,
        name="ord-ids.toml",
        assert_block='expected_ids = ["a", "b"]\nordered = true\nunique_ids = true',
    )
    plan_ids, _ = suite.prepare_workload(cfg_ids)
    good = _make_baseline(plan_ids, trials_by_size={2: [_trial(), _trial()]})
    bad_ids = _make_baseline(
        plan_ids,
        trials_by_size={2: [_trial(valid=0, errors=["ids_or_order"]), _trial()]},
    )
    comp_ids = suite.compare_workloads(good, bad_ids, enforce_budgets=True, plan=plan_ids)
    exp_ids = _transparency.build_check_explanation(plan_ids, good, bad_ids, comp_ids)
    p_ids = {p.name: p for p in exp_ids.scenarios[0].sizes[0].projections[0].properties}
    assert p_ids["expected_ids"].state == "failed"
    assert p_ids["record_order"].state == "insufficient_evidence"

    # 2. Unordered exact_records with unique_ids=false: passing verifies implicit unique_ids,
    #    failing exact_records marks implicit unique_ids insufficient_evidence.
    cfg_unord = _write_plan_toml(
        tmp_path,
        name="unord-exact.toml",
        assert_block=(
            "unique_ids = false\nordered = false\n"
            'exact_records = [{ id = "a", v = 1 }, { id = "b", v = 2 }]'
        ),
    )
    plan_u, _ = suite.prepare_workload(cfg_unord)
    good_u = _make_baseline(plan_u, trials_by_size={2: [_trial(), _trial()]})
    comp_u_ok = suite.compare_workloads(good_u, good_u, enforce_budgets=True, plan=plan_u)
    exp_u_ok = _transparency.build_check_explanation(plan_u, good_u, good_u, comp_u_ok)
    pu_ok = {p.name: p for p in exp_u_ok.scenarios[0].sizes[0].projections[0].properties}
    assert pu_ok["unique_ids"].state == "verified"
    assert pu_ok["record_order"].state == "not_configured"

    bad_u = _make_baseline(
        plan_u,
        trials_by_size={2: [_trial(valid=1, errors=["exact_records"]), _trial()]},
    )
    comp_u_bad = suite.compare_workloads(good_u, bad_u, enforce_budgets=True, plan=plan_u)
    exp_u_bad = _transparency.build_check_explanation(plan_u, good_u, bad_u, comp_u_bad)
    pu_bad = {p.name: p for p in exp_u_bad.scenarios[0].sizes[0].projections[0].properties}
    assert pu_bad["exact_records"].state == "failed"
    assert pu_bad["unique_ids"].state == "insufficient_evidence"


def test_unknown_error_code_fails_closed_to_insufficient_evidence(tmp_path: Path) -> None:
    cfg = _write_plan_toml(tmp_path)
    plan, _ = suite.prepare_workload(cfg)
    good = _make_baseline(plan, trials_by_size={2: [_trial(), _trial()]})
    weird = _make_baseline(
        plan,
        trials_by_size={2: [_trial(valid=1, errors=["future_unmapped_error"]), _trial()]},
    )
    comp = suite.compare_workloads(good, weird, enforce_budgets=True, plan=plan)
    exp = _transparency.build_check_explanation(plan, good, weird, comp)
    proj = exp.scenarios[0].sizes[0].projections[0]
    props = {p.name: p for p in proj.properties}
    assert proj.overall_state == "failed"
    for name in ("extraction", "record_count", "unique_ids", "required_fields"):
        assert props[name].state == "insufficient_evidence", (name, props[name])


def test_secondary_named_primary_no_budgets_and_exact_fraction_budget_detail(
    tmp_path: Path,
) -> None:
    # Secondary check named "primary", no budgets configured at all
    cfg = _write_plan_toml(
        tmp_path,
        name="sec-primary.toml",
        budgets_block="",
        secondary_block="""
[[scenarios.checks]]
name = "primary"
extract = { adapter = "structured_json", path = ["meta"] }
[scenarios.checks.assert]
expected_count = 1
exact_records = [{ id = "m1", ok = true }]
""",
    )
    plan, _ = suite.prepare_workload(cfg)
    good = _make_baseline(
        plan,
        trials_by_size={
            2: [
                _trial(secondary_counts={"primary": 1}),
                _trial(secondary_counts={"primary": 1}),
            ]
        },
    )
    sec_bad = _make_baseline(
        plan,
        trials_by_size={
            2: [
                _trial(
                    secondary_counts={"primary": 1},
                    errors=["check:primary:exact_records"],
                ),
                _trial(secondary_counts={"primary": 1}),
            ]
        },
    )
    comp = suite.compare_workloads(good, sec_bad, enforce_budgets=True, plan=plan)
    exp = _transparency.build_check_explanation(plan, good, sec_bad, comp)
    sc = exp.scenarios[0]
    assert sc.budget_source == "none configured"
    sz = sc.sizes[0]
    assert all(b.state == "not_configured" for b in sz.budgets)
    assert len(sz.projections) == 2
    prim, sec = sz.projections
    assert prim.role == "primary" and prim.overall_state == "verified"
    assert sec.role == "secondary" and sec.name == "primary" and sec.overall_state == "failed"
    sec_props = {p.name: p for p in sec.properties}
    assert sec_props["exact_records"].state == "failed"
    rendered = _transparency.render_explanation(exp)
    assert "Projection: primary check [verified]" in rendered
    assert "Projection: secondary check 'primary' [failed]" in rendered
    assert "none configured" in rendered

    # Scenario budget override + exact Fraction growth percent boundary (100000 -> 110001 at 10%)
    cfg_frac = _write_plan_toml(
        tmp_path,
        name="frac.toml",
        budgets_block="max_growth_percent = 50.0",
        scenario_budgets_block="[scenarios.budgets]\nmax_growth_percent = 10.0",
        repetitions=1,
    )
    plan_f, _ = suite.prepare_workload(cfg_frac)
    base_f = _make_baseline(
        plan_f,
        trials_by_size={2: [_trial(tokens=100_000, nbytes=300_000)]},
    )
    cur_f = _make_baseline(
        plan_f,
        trials_by_size={2: [_trial(tokens=110_001, nbytes=330_000)]},
    )
    comp_f = suite.compare_workloads(base_f, cur_f, enforce_budgets=True, plan=plan_f)
    assert comp_f["passed"] is False
    exp_f = _transparency.build_check_explanation(plan_f, base_f, cur_f, comp_f)
    assert exp_f.scenarios[0].budget_source == "scenario override merged with [budgets]"
    b_map = {b.name: b for b in exp_f.scenarios[0].sizes[0].budgets}
    assert b_map["max_growth_percent"].state == "failed"
    assert "+10001/100000 exact" in b_map["max_growth_percent"].detail


def test_cost_interpretation_qualifies_reduction_and_refuses_invalid_savings(
    tmp_path: Path,
) -> None:
    for mode, assert_block, expected_phrase in (
        (
            "structural",
            'expected_count = 2\nunique_ids = true\nrequired_fields = ["id", "v"]',
            "primary record values were NOT verified",
        ),
        (
            "listed_fields",
            'expected_count = 2\nexact_records = [{ id = "a", v = 1 }, { id = "b", v = 2 }]\n'
            'exact_records_mode = "listed_fields"',
            "listed fields/values verified",
        ),
        (
            "full",
            'expected_count = 2\nexact_records = [{ id = "a", v = 1 }, { id = "b", v = 2 }]\n'
            'exact_records_mode = "full"',
            "full extracted record key sets and values verified",
        ),
    ):
        cfg = _write_plan_toml(
            tmp_path,
            name=f"opt-{mode}.toml",
            budgets_block="max_growth_tokens = 0",
            assert_block=assert_block,
            repetitions=1,
        )
        plan, _ = suite.prepare_workload(cfg)
        big = _make_baseline(plan, trials_by_size={2: [_trial(tokens=300, nbytes=900)]})
        small = _make_baseline(plan, trials_by_size={2: [_trial(tokens=100, nbytes=300)]})
        comp = suite.compare_workloads(big, small, enforce_budgets=True, plan=plan)
        exp = _transparency.build_check_explanation(plan, big, small, comp)
        rendered = _transparency.render_explanation(exp)
        assert expected_phrase in (exp.scenarios[0].sizes[0].cost_note or "")
        for claim in FORBIDDEN_OVERCLAIMS:
            assert claim not in rendered.lower()

        # Invalid baseline (big has error) -> smaller current MUST NOT be called verified savings!
        bad_big = _make_baseline(
            plan,
            trials_by_size={2: [_trial(tokens=300, nbytes=900, valid=1, errors=["duplicates"])]},
        )
        comp_bad = suite.compare_workloads(bad_big, small, enforce_budgets=True, plan=plan)
        exp_bad = _transparency.build_check_explanation(plan, bad_big, small, comp_bad)
        note_bad = exp_bad.scenarios[0].sizes[0].cost_note or ""
        assert "NOT a valid optimization" in note_bad
        assert "baseline_correctness" in note_bad


def test_text_lines_flatten_children_and_sdk_diff_notes(tmp_path: Path) -> None:
    cfg_lines = _write_plan_toml(
        tmp_path,
        name="lines.toml",
        extract_block=(
            'adapter = "text_lines"\nline_whitespace = "preserve"\n'
            'prefix_tags = { "[F] " = "file", "[D] " = "directory" }\ntrailing_size = true'
        ),
        assert_block='expected_count = 2\nexpected_values = { type = "file" }',
        require_channel_eq=False,
    )
    rep_l, plan_l = _plan_report.compile_report(cfg_lines, strict=True, show_arguments=False)
    rendered_l = _transparency.render_explanation(
        _transparency.build_plan_explanation(plan_l, rep_l)
    )
    assert "line_whitespace=preserve" in rendered_l
    assert "prefix_tags=2" in rendered_l
    assert "trailing_size=active" in rendered_l
    assert "1 constant field rule(s)" in rendered_l
    assert '"file"' not in rendered_l  # expected_values value omitted

    cfg_tree = _write_plan_toml(
        tmp_path,
        name="tree.toml",
        extract_block='adapter = "text_json"\npath = ["nodes"]\nflatten_children = "children"',
        assert_block="expected_count = 2\nunique_ids = true",
        require_channel_eq=False,
        repetitions=1,
    )
    plan_t, _ = suite.prepare_workload(cfg_tree)
    base_t = _make_baseline(plan_t, trials_by_size={2: [_trial(struct_tokens=0, struct_bytes=0)]})
    raw_cur = copy.deepcopy(base_t.to_payload(omit_timing=True))
    raw_cur["sdk_version"] = "2.4.0"
    cur_t = suite.WorkloadBaseline.model_validate(raw_cur)
    comp_t = suite.compare_workloads(base_t, cur_t, enforce_budgets=True, plan=plan_t)
    rendered_t = _transparency.render_explanation(
        _transparency.build_check_explanation(plan_t, base_t, cur_t, comp_t)
    )
    assert "flatten_children=configured (no-overwrite; name omitted)" in rendered_t
    assert "path=1 segment(s) (names omitted)" in rendered_t
    assert "SDK or protocol version differs" in rendered_t
    assert "never-started.py" not in rendered_t


def test_check_explanation_consumes_comparison_verdict_without_recomputing(tmp_path: Path) -> None:
    cfg = _write_plan_toml(
        tmp_path,
        name="mirror.toml",
        budgets_block="max_growth_tokens = 100",
        repetitions=1,
    )
    plan, _ = suite.prepare_workload(cfg)
    base = _make_baseline(plan, trials_by_size={2: [_trial(tokens=100)]})
    cur = _make_baseline(plan, trials_by_size={2: [_trial(tokens=110)]})
    comp = suite.compare_workloads(base, cur, enforce_budgets=True, plan=plan)
    assert comp["passed"] is True

    # Mutate only the comparison output passed in: explanation must mirror it verbatim,
    # proving it does not run an independent budget or verdict calculator.
    synthetic_comp = copy.deepcopy(comp)
    synthetic_comp["passed"] = False
    synthetic_row = synthetic_comp["scenarios"][0]["results"][0]
    synthetic_row["passed"] = False
    synthetic_row["budget_passed"] = False
    synthetic_row["budget_violations"] = ["max_growth_tokens"]
    synthetic_row["failure_reasons"] = ["budget"]

    exp = _transparency.build_check_explanation(plan, base, cur, synthetic_comp)
    assert exp.passed is False
    sz = exp.scenarios[0].sizes[0]
    assert sz.passed is False
    assert sz.budget_passed is False
    assert sz.failure_reasons == ("budget",)
    b_map = {b.name: b for b in sz.budgets}
    assert b_map["max_growth_tokens"].state == "failed"


def test_f1_empty_and_partial_value_rules_distinguish_coverage_and_full_key_sets(
    tmp_path: Path,
) -> None:
    # 1. Empty expected_values = {} must NEVER be marked verified or claim values verified.
    cfg_ev = _write_plan_toml(
        tmp_path,
        name="f1-empty-ev.toml",
        budgets_block="max_growth_tokens = 0",
        assert_block=(
            'expected_count = 2\nunique_ids = true\nrequired_fields = ["id", "v"]\n'
            "expected_values = {}"
        ),
        repetitions=1,
    )
    plan_ev, _ = suite.prepare_workload(cfg_ev)
    big_ev = _make_baseline(plan_ev, trials_by_size={2: [_trial(tokens=300, nbytes=900)]})
    small_ev = _make_baseline(plan_ev, trials_by_size={2: [_trial(tokens=100, nbytes=300)]})
    comp_ev = suite.compare_workloads(big_ev, small_ev, enforce_budgets=True, plan=plan_ev)
    exp_ev = _transparency.build_check_explanation(plan_ev, big_ev, small_ev, comp_ev)
    proj_ev = exp_ev.scenarios[0].sizes[0].projections[0]
    props_ev = {p.name: p for p in proj_ev.properties}
    assert props_ev["expected_values"].state == "insufficient_evidence"
    assert "primary record values were NOT verified" in (
        exp_ev.scenarios[0].sizes[0].cost_note or ""
    )
    assert "listed fields/values verified" not in (exp_ev.scenarios[0].sizes[0].cost_note or "")

    # 2. All-empty exact_records = [{}, {}] in listed_fields: checks length only, NO values.
    cfg_er = _write_plan_toml(
        tmp_path,
        name="f1-empty-er.toml",
        budgets_block="max_growth_tokens = 0",
        assert_block=(
            'expected_count = 2\nunique_ids = true\nrequired_fields = ["id", "v"]\n'
            'exact_records = [{}, {}]\nexact_records_mode = "listed_fields"'
        ),
        repetitions=1,
    )
    plan_er, _ = suite.prepare_workload(cfg_er)
    big_er = _make_baseline(plan_er, trials_by_size={2: [_trial(tokens=300, nbytes=900)]})
    small_er = _make_baseline(plan_er, trials_by_size={2: [_trial(tokens=100, nbytes=300)]})
    comp_er = suite.compare_workloads(big_er, small_er, enforce_budgets=True, plan=plan_er)
    exp_er = _transparency.build_check_explanation(plan_er, big_er, small_er, comp_er)
    props_er = {p.name: p for p in exp_er.scenarios[0].sizes[0].projections[0].properties}
    assert props_er["exact_records"].state == "insufficient_evidence"
    assert props_er["record_order"].state == "insufficient_evidence"
    assert "primary record values were NOT verified" in (
        exp_er.scenarios[0].sizes[0].cost_note or ""
    )

    # 3. Partially empty exact_records = [{id="a", v=1}, {}] in listed_fields reports partial scope.
    cfg_part = _write_plan_toml(
        tmp_path,
        name="f1-partial-er.toml",
        budgets_block="max_growth_tokens = 0",
        assert_block=(
            'expected_count = 2\nunique_ids = true\nrequired_fields = ["id", "v"]\n'
            'exact_records = [{ id = "a", v = 1 }, {}]\nexact_records_mode = "listed_fields"'
        ),
        repetitions=1,
    )
    plan_p, _ = suite.prepare_workload(cfg_part)
    big_p = _make_baseline(plan_p, trials_by_size={2: [_trial(tokens=300, nbytes=900)]})
    small_p = _make_baseline(plan_p, trials_by_size={2: [_trial(tokens=100, nbytes=300)]})
    comp_p = suite.compare_workloads(big_p, small_p, enforce_budgets=True, plan=plan_p)
    exp_p = _transparency.build_check_explanation(plan_p, big_p, small_p, comp_p)
    props_p = {p.name: p for p in exp_p.scenarios[0].sizes[0].projections[0].properties}
    assert props_p["exact_records"].state == "verified"
    assert "1/2 templates constrain fields" in props_p["exact_records"].detail
    assert "constrained positions" in props_p["record_order"].detail
    assert "order matched across all trials" not in props_p["record_order"].detail
    assert "partial listed-field verification only" in (exp_p.scenarios[0].sizes[0].cost_note or "")

    # 4. Empty templates in mode=full verify empty key sets ({}), distinct from field value checks.
    cfg_full_empty = _write_plan_toml(
        tmp_path,
        name="f1-full-empty.toml",
        budgets_block="max_growth_tokens = 0",
        assert_block=(
            "expected_count = 2\nunique_ids = false\nexact_records = [{}, {}]\n"
            'exact_records_mode = "full"'
        ),
        repetitions=1,
    )
    plan_fe, _ = suite.prepare_workload(cfg_full_empty)
    big_fe = _make_baseline(plan_fe, trials_by_size={2: [_trial(tokens=300, nbytes=900)]})
    small_fe = _make_baseline(plan_fe, trials_by_size={2: [_trial(tokens=100, nbytes=300)]})
    comp_fe = suite.compare_workloads(big_fe, small_fe, enforce_budgets=True, plan=plan_fe)
    exp_fe = _transparency.build_check_explanation(plan_fe, big_fe, small_fe, comp_fe)
    props_fe = {p.name: p for p in exp_fe.scenarios[0].sizes[0].projections[0].properties}
    assert props_fe["exact_records"].state == "verified"
    assert "0 field values compared" in props_fe["exact_records"].detail
    assert "full empty-object key-set matching verified" in (
        exp_fe.scenarios[0].sizes[0].cost_note or ""
    )


def test_f2_lossless_limits_and_rounded_observed_ratios(tmp_path: Path) -> None:
    # 1. Close float boundaries: 37.999999 vs 38.0, 29.499999 vs 29.5, and 100/3 (~33.33 rounded).
    for cap, expected_state, expected_op in (
        ("33.333333", "failed", ">"),
        ("33.333334", "verified", "<="),
    ):
        cfg = _write_plan_toml(
            tmp_path,
            name=f"f2-cap-{cap}.toml",
            budgets_block=(
                f"max_tokens_per_useful_result = {cap}\n"
                "max_response_tokens = 1234567\n"
                "max_growth_tokens = 9876543\n"
                "max_growth_percent = 33.333333"
            ),
            assert_block="expected_count = 3\nunique_ids = true",
            repetitions=1,
        )
        rep, plan = _plan_report.compile_report(cfg, strict=True, show_arguments=False)
        assert plan is not None
        plan_text = _transparency.render_explanation(
            _transparency.build_plan_explanation(plan, rep)
        )
        assert f"limit={cap}" in plan_text
        assert "limit=1234567" in plan_text
        assert "limit=9876543" in plan_text
        assert "limit=33.333333%" in plan_text

        base = _make_baseline(plan, trials_by_size={2: [_trial(tokens=75, nbytes=300, returned=3)]})
        cur = _make_baseline(plan, trials_by_size={2: [_trial(tokens=100, nbytes=300, returned=3)]})
        comp = suite.compare_workloads(base, cur, enforce_budgets=True, plan=plan)
        exp = _transparency.build_check_explanation(plan, base, cur, comp)
        b_map = {b.name: b for b in exp.scenarios[0].sizes[0].budgets}
        assert b_map["max_tokens_per_useful_result"].state == expected_state
        assert f"~33.33 rounded (100/3 exact) {expected_op} limit {cap}" in (
            b_map["max_tokens_per_useful_result"].detail
        )
        # 75 -> 100 is +25/75 = +33.3333...% > 33.333333%
        assert b_map["max_growth_percent"].state == "failed"
        assert "~+33.33% rounded (+25/75 exact) > limit 33.333333%" in (
            b_map["max_growth_percent"].detail
        )
        assert "limit 1234567" in b_map["max_response_tokens"].detail
        assert "limit +9876543" in b_map["max_growth_tokens"].detail


def test_f3_scoped_not_configured_descriptions_never_contradict_adjacent_rules(
    tmp_path: Path,
) -> None:
    cfg_ev = _write_plan_toml(
        tmp_path,
        name="f3-ev.toml",
        assert_block="expected_count = 2\nunique_ids = false\nexpected_values = { v = 1 }",
    )
    rep_ev, plan_ev = _plan_report.compile_report(cfg_ev, strict=True, show_arguments=False)
    text_ev = _transparency.render_explanation(
        _transparency.build_plan_explanation(plan_ev, rep_ev)
    )
    assert "expected_values: [configured] 1 constant field rule(s)" in text_ev
    assert "exact_records: [not_configured] no standalone exact_records rule configured" in text_ev
    assert "per-record values and JSON types not checked" not in text_ev
    assert "Field values and JSON types are NOT checked" not in text_ev

    cfg_ids = _write_plan_toml(
        tmp_path,
        name="f3-ids.toml",
        assert_block='expected_count = 2\nunique_ids = false\nexpected_ids = ["a", "b"]',
    )
    rep_ids, plan_ids = _plan_report.compile_report(cfg_ids, strict=True, show_arguments=False)
    text_ids = _transparency.render_explanation(
        _transparency.build_plan_explanation(plan_ids, rep_ids)
    )
    assert "unique_ids: [not_configured] no standalone unique_ids rule configured" in text_ids
    assert "duplicate or missing IDs not checked" not in text_ids


def test_f4_per_trial_error_attribution_preserves_clean_failure_and_isolates_extract_side_effects(
    tmp_path: Path,
) -> None:
    cfg = _write_plan_toml(
        tmp_path,
        name="f4-trials.toml",
        assert_block='expected_count = 2\nunique_ids = true\nrequired_fields = ["id", "v"]',
        repetitions=2,
    )
    plan, _ = suite.prepare_workload(cfg)
    good = _make_baseline(plan, trials_by_size={2: [_trial(), _trial()]})

    # Trial 1: clean extraction, missing_fields failed.
    # Trial 2: extraction failed (extract:missing_path + side-effect count).
    mixed_trials = _make_baseline(
        plan,
        trials_by_size={
            2: [
                _trial(returned=2, valid=1, errors=["missing_fields"]),
                _trial(returned=0, valid=0, errors=["extract:missing_path", "count"]),
            ]
        },
    )
    comp = suite.compare_workloads(good, mixed_trials, enforce_budgets=True, plan=plan)
    exp = _transparency.build_check_explanation(plan, good, mixed_trials, comp)
    props = {p.name: p for p in exp.scenarios[0].sizes[0].projections[0].properties}
    assert props["extraction"].state == "failed"
    assert "trial 2" in props["extraction"].detail
    # Proven trial-1 failure preserved, with trial-2 uncertainty reported!
    assert props["required_fields"].state == "failed"
    assert "trial 1" in props["required_fields"].detail
    assert "trial(s) 2 indeterminate due to extraction failure" in props["required_fields"].detail
    # Side-effect count from extract-failed trial 2 is NOT misclassified as a standalone count fail!
    assert props["record_count"].state == "insufficient_evidence"
    assert "trial(s) 1 matched expected 2" in props["record_count"].detail
    assert props["unique_ids"].state == "insufficient_evidence"
    assert props["text_structured_equivalence"].state == "verified"

    # Reverse order (trial 1 extract failure, trial 2 clean missing_fields + clean count failure)
    rev_trials = _make_baseline(
        plan,
        trials_by_size={
            2: [
                _trial(returned=0, valid=0, errors=["extract:missing_path", "count"]),
                _trial(returned=1, valid=0, errors=["count", "missing_fields"]),
            ]
        },
    )
    comp_r = suite.compare_workloads(good, rev_trials, enforce_budgets=True, plan=plan)
    exp_r = _transparency.build_check_explanation(plan, good, rev_trials, comp_r)
    props_r = {p.name: p for p in exp_r.scenarios[0].sizes[0].projections[0].properties}
    assert props_r["record_count"].state == "failed"
    assert "trial 2" in props_r["record_count"].detail
    assert "trial(s) 1 indeterminate due to extraction failure" in props_r["record_count"].detail
    assert props_r["required_fields"].state == "failed"
    assert "trial 2" in props_r["required_fields"].detail


@pytest.mark.parametrize("before,after", [(0, 0), (0, 1), (1, 0), (1, 1)])
def test_f5_secondary_summary_uses_both_sides(tmp_path: Path, before: int, after: int) -> None:
    secondary = "".join(
        f"""
[[scenarios.checks]]
name = "{name}"
extract = {{ adapter = "structured_json", path = ["{name}"] }}
[scenarios.checks.assert]
expected_values = {{v = 1}}
"""
        for name in ("stable", "optional")
    )
    plan, _ = suite.prepare_workload(
        _write_plan_toml(tmp_path, repetitions=1, secondary_block=secondary)
    )

    def sample(tokens: int, count: int) -> suite.WorkloadBaseline:
        trial = _trial(tokens=tokens, secondary_counts={"stable": 1, "optional": count})
        return _make_baseline(plan, trials_by_size={2: [trial]})

    base, cur = sample(120, before), sample(100, after)
    comparison = suite.compare_workloads(base, cur, enforce_budgets=True, plan=plan)
    row = _transparency.build_check_explanation(plan, base, cur, comparison).scenarios[0].sizes[0]
    assert row.passed and row.cost_note
    if before and after:
        assert "2/2 secondary projections verified" in row.cost_note
        assert "insufficient evidence" not in row.cost_note
    else:
        assert row.projections[2].overall_state == "insufficient_evidence"
        assert "1/2 secondary projections verified" in row.cost_note
        assert "insufficient evidence" in row.cost_note


@pytest.mark.parametrize("tokens", [90, 100, 120])
@pytest.mark.parametrize("bounded", [False, True])
def test_f6_cost_note_uses_effective_limits(tmp_path: Path, tokens: int, bounded: bool) -> None:
    cfg = _write_plan_toml(
        tmp_path,
        repetitions=1,
        scenario_budgets_block="[scenarios.budgets]\nmax_growth_tokens = 20" if bounded else "",
    )
    plan, _ = suite.prepare_workload(cfg)
    base = _make_baseline(plan, trials_by_size={2: [_trial()]})
    cur = _make_baseline(plan, trials_by_size={2: [_trial(tokens=tokens)]})
    comparison = suite.compare_workloads(base, cur, enforce_budgets=True, plan=plan)
    row = _transparency.build_check_explanation(plan, base, cur, comparison).scenarios[0].sizes[0]
    assert row.passed and row.budget_passed and row.cost_note
    assert ("No token limits configured" in row.cost_note) is not bounded
    if bounded and tokens >= 100:
        assert "within configured budget" in row.cost_note
    if not bounded:
        assert "within configured budget" not in row.cost_note


@pytest.mark.parametrize("before,after", [(0, 2), (2, 0)])
def test_one_sided_empty_trial_does_not_imply_all_trials_empty(
    tmp_path: Path, before: int, after: int
) -> None:
    plan, _ = suite.prepare_workload(
        _write_plan_toml(tmp_path, assert_block="unique_ids = true", repetitions=1)
    )
    base = _make_baseline(plan, trials_by_size={2: [_trial(tokens=120, returned=before)]})
    cur = _make_baseline(plan, trials_by_size={2: [_trial(returned=after)]})
    comparison = suite.compare_workloads(base, cur, enforce_budgets=True, plan=plan)
    row = _transparency.build_check_explanation(plan, base, cur, comparison).scenarios[0].sizes[0]
    assert row.passed and row.cost_note
    assert "at least one primary trial returned 0 records" in row.cost_note
