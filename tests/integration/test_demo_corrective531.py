"""Actual SDK evidence and the raw-comparison boundary corrected in Phase 5.3.1."""

from copy import deepcopy
from typing import Any

import pytest
from typer.testing import CliRunner

from mcpbudget import _demo, suite
from mcpbudget.cli import app
from mcpbudget.models import InspectionError


@pytest.fixture(scope="module")
def measured() -> dict[str, Any]:
    return _demo._worker_payload(4)


def _patch_result(
    monkeypatch: pytest.MonkeyPatch, measured: dict[str, Any], index: int, fault: str, size: Any = 8
) -> None:
    actual = suite.compare_workloads

    def compare(*args: Any, **kwargs: Any) -> dict[str, Any]:
        ret = actual(*args, **kwargs)
        rows = ret["scenarios"][index]["results"]
        if fault == "size":
            rows[0]["size"] = size
        elif fault == "missing-size":
            rows[0].pop("size")
        elif fault == "non-row":
            rows[0] = "PRIVATE_SYNTHETIC_MARKER"
        elif fault == "extra-row":
            rows.append(deepcopy(rows[0]))
        elif fault == "missing-row":
            rows.clear()
        elif fault == "reverse":
            ret["scenarios"].reverse()
        elif fault == "duplicate":
            ret["scenarios"][1] = deepcopy(ret["scenarios"][0])
        elif fault == "tool":
            ret["scenarios"][index]["tool"] = "PRIVATE_SYNTHETIC_MARKER"
        elif fault == "reason":
            rows[0]["failure_reasons"] = ["correctness"]
        elif fault != "clean":
            raise AssertionError(fault)
        return ret

    monkeypatch.setattr(_demo, "_worker_payload", lambda size: deepcopy(measured))
    monkeypatch.setattr(suite, "compare_workloads", compare)


@pytest.mark.parametrize("index", range(4))
def test_raw_comparison_size_cannot_be_replaced_by_plan(
    monkeypatch: pytest.MonkeyPatch, measured: dict[str, Any], index: int
) -> None:
    _patch_result(monkeypatch, measured, index, "size")
    report = _demo.run()
    assert report["passed"] is False
    assert "comparison_size_association" in report["mismatches"]
    # Do not publish a plan-derived observation replacing the invalid raw row.
    assert all(r["observed"] is None for r in report["experiments"])
    result = CliRunner().invoke(app, ["demo", "--json"])
    assert result.exit_code == 1


@pytest.mark.parametrize("index", range(4))
@pytest.mark.parametrize("value", [None, "4", 4.0, True])
def test_raw_comparison_size_requires_exact_integer(
    monkeypatch: pytest.MonkeyPatch, measured: dict[str, Any], index: int, value: Any
) -> None:
    _patch_result(monkeypatch, measured, index, "size", value)
    with pytest.raises(InspectionError) as err:
        _demo.run()
    assert err.value.code == "demo_evidence"


@pytest.mark.parametrize("fault", ["missing-size", "non-row"])
def test_unusable_raw_comparison_has_standard_error(
    monkeypatch: pytest.MonkeyPatch, measured: dict[str, Any], fault: str
) -> None:
    _patch_result(monkeypatch, measured, 0, fault)
    result = CliRunner().invoke(app, ["demo", "--json"])
    assert result.exit_code == 2
    assert '"code":"demo_evidence"' in result.stdout
    assert "PRIVATE_SYNTHETIC_MARKER" not in result.stdout
    assert not result.stderr


@pytest.mark.parametrize(
    "fault", ["extra-row", "missing-row", "reverse", "duplicate", "tool", "reason"]
)
def test_raw_comparison_incompatible_inventory_and_reason_fail_closed(
    monkeypatch: pytest.MonkeyPatch, measured: dict[str, Any], fault: str
) -> None:
    _patch_result(monkeypatch, measured, 1, fault)
    result = CliRunner().invoke(app, ["demo", "--json"])
    assert result.exit_code == 1
    assert '"passed":false' in result.stdout
    assert "PRIVATE_SYNTHETIC_MARKER" not in result.stdout
    assert not result.stderr


def test_clean_raw_comparison_remains_successful(
    monkeypatch: pytest.MonkeyPatch, measured: dict[str, Any]
) -> None:
    _patch_result(monkeypatch, measured, 0, "clean")
    report = _demo.run()
    assert report["passed"] is True and not report["mismatches"]
    assert [row["observed"]["exit_code"] for row in report["experiments"]] == [0, 1, 1, 0]


@pytest.mark.parametrize("size", [2, 4, 7, 16])
def test_real_internal_demo_sizes(size: int) -> None:
    report = _demo.run(size=size)
    assert report["passed"] is True and report["contract"]["expected_records"] == size
    actual = [row["observed"] for row in report["experiments"]]
    assert [r["size"] for r in actual] == [size] * 4
    assert [r["baseline_records"] for r in actual] == [size] * 4
    assert [r["current_records"] for r in actual] == [size, size, size - 1, size]
    assert [r["exit_code"] for r in actual] == [0, 1, 1, 0]
