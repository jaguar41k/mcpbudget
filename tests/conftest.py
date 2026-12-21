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
