"""Shared, provenance-preserving test projections of the recorded filesystem v2 run."""

import json
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def unaffected_filesystem_v2(tmp_path: Path) -> tuple[Path, Path]:
    """Use unchanged scenarios of the historical run for unrelated offline gate tests."""
    bench = ROOT / "benchmarks" / "filesystem"
    source = (bench / "workload.toml").read_text(encoding="utf-8")
    header, *blocks = source.split("\n[[scenarios]]")
    retained = [
        "\n[[scenarios]]" + block for block in blocks if "\nflatten_children = " not in block
    ]
    text = header + "".join(retained)
    names = {item["name"] for item in tomllib.loads(text)["scenarios"]}
    assert len(names) == 4 and len(blocks) == 6
    cfg = tmp_path / "filesystem-projection.toml"
    cfg.write_text(text, encoding="utf-8")
    (tmp_path / "manifest.json").write_bytes((bench / "manifest.json").read_bytes())

    recorded = json.loads((ROOT / "tests" / "fixtures" / "filesystem-v2.json").read_bytes())
    recorded["scenarios"] = [s for s in recorded["scenarios"] if s["name"] in names]
    recorded["timing"]["scenarios"] = {
        name: timing for name, timing in recorded["timing"]["scenarios"].items() if name in names
    }
    # Keep every selected observation, plan fingerprint, and method unchanged.
    assert {s["name"] for s in recorded["scenarios"]} == names
    assert recorded["passed"] and all(
        result["passed"] for sc in recorded["scenarios"] for result in sc["results"]
    )
    baseline = tmp_path / "filesystem-projection.json"
    baseline.write_text(json.dumps(recorded), encoding="utf-8")
    return cfg, baseline


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--require-semantic",
        action="store_true",
        help="Require executed oracle and generated tests.",
    )


# Check execution, not just collection. A filter, skip, xfail or collect-only
# invocation must never produce a successful mandatory test receipt.
_REQUIRED = {
    "tests/unit/test_semantic_oracle.py::" + name
    for name in (
        "test_original_41472",
        "test_shared_witness[3]",
        "test_shared_witness[4]",
        "test_shared_witness[5]",
        "test_pairwise_does_not_imply_joint",
        "test_full_with_partial_keyed_elsewhere[4]",
        "test_full_with_partial_keyed_elsewhere[6]",
        "test_partial_only_finite_domain",
        "test_boundary_records",
        "test_manifest_and_inline_require_one_witness",
        "test_limited_domain_does_not_prove_conflict",
    )
} | {
    "tests/unit/test_semantic_properties.py::" + name
    for name in (
        "test_witness_invariance",
        "test_associations_and_monotonicity",
        "test_runtime_and_planning",
    )
}
_REQUIRED.add("tests/integration/test_workload_plan_cli.py::test_generated_live_offline_budget")
_REQUIRED.add("tests/unit/test_transparency_coherence.py::test_projection_coherence")
_REQUIRED.add("tests/unit/test_phase521_scope.py::test_count_ranges")
_REQUIRED.add("tests/unit/test_phase522_fields.py::test_field_composition")
_REQUIRED.add("tests/unit/test_phase523_coverage.py::test_generated_composition")
_REQUIRED.add("tests/unit/test_phase523_coverage.py::test_generated_anchored_composition")
_REQUIRED.add("tests/unit/test_phase523_coverage.py::test_generated_invalid_contract")
_REQUIRED.add("tests/unit/test_phase523_coverage.py::test_finite_catalog_matrix")
_REQUIRED.add("tests/unit/test_demo.py::test_selfcheck_requires_all_four_and_exact_facts")
_REQUIRED.add("tests/integration/test_demo_cli.py::test_demo_matches_independent_workload")
_REQUIRED.add("tests/unit/test_catalog_stability.py::test_finite_all_pairs_and_policies")
_REQUIRED.add("tests/unit/test_catalog_stability.py::test_field_presence_and_types_later_names")
_REQUIRED.add(
    "tests/integration/test_catalog_stability_cli.py::test_official_sdk_on_both_sides[swap-True]"
)
_REQUIRED.update(
    {
        "tests/unit/test_catalog_stability_coherence.py::test_generated_valid_lifecycle_and_charge_reports",
        "tests/unit/test_catalog_stability_coherence.py::test_mandatory_sdk_definition_minimum",
        "tests/unit/test_catalog_stability_coherence.py::test_uniform_membership_requires_exact_common_name_pair_capacity",
        "tests/unit/test_catalog_stability_coherence.py::test_examples_cannot_cover_more_pairs_than_changed_pairs",
        "tests/unit/test_catalog_stability_coherence.py::test_incomplete_report_record_capacity_cannot_be_fabricated",
        "tests/unit/test_catalog_stability_coherence.py::test_timing_tolerates_only_small_accumulation_roundoff",
        "tests/integration/test_catalog_stability_corrective.py::test_pre_observation_cancellation_is_not_tyler_abort",
    }
)
_REQUIRED.update(
    {
        "tests/unit/test_verified_ab_plan.py::test_generated_typed_plan_invariants",
        "tests/unit/test_verified_ab_bounds.py::test_generated_lower_bounds_are_conservative",
        "tests/unit/test_verified_ab_corrective.py::test_IA02_constructed_sdk_joint_bounds_never_overcount",
        "tests/unit/test_verified_ab_corrective.py::test_IA01_exact_multiple_and_one_byte_over",
        "tests/unit/test_verified_ab_corrective.py::test_IA02_shared_prefix_empty_and_repeated_checks_live",
        "tests/unit/test_verified_ab_corrective.py::test_IA03_mixed_four_row_markdown_table",
        "tests/unit/test_verified_ab_bounds.py::test_rebound_impossible_observations[structured-records]",
        "tests/unit/test_verified_ab_bounds.py::test_aggregate_can_hide_impossible_historical_per_call_limit[structured_json-structured-only-large]",
        "tests/unit/test_verified_ab_bounds.py::test_disjoint_serialized_fields_cannot_fit_separately_only",
        "tests/unit/test_verified_ab_bounds.py::test_unordered_page_membership_is_not_assumed",
        "tests/unit/test_verified_ab_method.py::test_generated_numeric_oracle",
        "tests/unit/test_verified_ab_evidence.py::test_E10_M10_S06_B13_policy_and_move_no_effect",
        "tests/integration/test_verified_ab_cli.py::test_real_pair[C04-A-invalid]",
        "tests/integration/test_verified_ab_cli.py::test_real_pair[C07-secondary]",
        "tests/integration/test_verified_ab_cli.py::test_C05_both_incorrect_and_budget_preserved",
    }
)
_passed: set[str] = set()


def pytest_sessionstart(session: pytest.Session) -> None:
    _passed.clear()


def pytest_runtest_logreport(report: pytest.TestReport) -> None:
    if report.when == "call" and report.passed and not hasattr(report, "wasxfail"):
        _passed.add(report.nodeid)


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    if session.config.getoption("--require-semantic") and not exitstatus and _REQUIRED - _passed:
        print("Mandatory semantic tests did not pass:", sorted(_REQUIRED - _passed))
        session.exitstatus = pytest.ExitCode.TESTS_FAILED
