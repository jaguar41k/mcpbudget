"""Independent decision-table tests for the demo's own self-check, not a second engine."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from mcpbudget import _demo, suite
from mcpbudget.cli import app
from mcpbudget.config import StdioServer
from mcpbudget.models import InspectionError

# Deliberately invented *unit-test* measurements, not real demo token counts.
_PROPERTIES = frozenset(
    {
        "extraction",
        "record_count",
        "unique_ids",
        "expected_ids",
        "required_fields",
        "exact_records",
        "record_order",
        "text_structured_equivalence",
    }
)


def observations() -> list[_demo._Observed]:
    variants = [
        ("normal", 20, 20, 4, True, True, (), ()),
        ("inflated", 20, 35, 4, True, False, ("budget",), ("max_growth_tokens",)),
        ("missing", 20, 12, 3, False, True, ("correctness",), ()),
        ("reduced", 35, 20, 4, True, True, (), ()),
    ]
    out = []
    for name, b, c, n, correct, budget, reasons, violations in variants:
        out.append(
            _demo._Observed(
                name=name,
                size=4,
                call_count=1,
                baseline_tokens=b,
                current_tokens=c,
                baseline_bytes=b * 4,
                current_bytes=c * 4,
                delta_tokens=c - b,
                delta_bytes=(c - b) * 4,
                delta_percent=round((c - b) * 100 / b, 2),
                baseline_records=4,
                current_records=n,
                baseline_valid=4,
                current_valid=n,
                baseline_correct=True,
                current_correct=correct,
                budget_passed=budget,
                passed=not reasons,
                failure_reasons=reasons,
                baseline_errors=(),
                current_errors=() if correct else ("count", "ids_or_order", "exact_records"),
                budget_violations=violations,
                listed_fields=True,
                verified_properties=_PROPERTIES
                if correct
                else frozenset({"extraction", "required_fields"}),
                note="Synthetic unit-test note, not measured evidence.",
            )
        )
    return out


def test_selfcheck_requires_all_four_and_exact_facts() -> None:
    report = _demo._assess(observations(), 4, comparison_passed=False)
    assert report["passed"] is True and not report["mismatches"]
    assert [row["case"] for row in report["experiments"]] == [
        "normal",
        "inflated",
        "missing",
        "reduced",
    ]
    assert [row["expected"]["exit_code"] for row in report["experiments"]] == [0, 1, 1, 0]
    assert [row["observed"]["exit_code"] for row in report["experiments"]] == [0, 1, 1, 0]
    assert [row["observed"]["failure_reasons"] for row in report["experiments"]] == [
        [],
        ["budget"],
        ["correctness"],
        [],
    ]
    assert all(row["matched"] for row in report["experiments"])
    # The same failing row code with a wrong cause is not success.
    bad = observations()
    bad[1] = bad[1].model_copy(update={"failure_reasons": ("correctness",)})
    report = _demo._assess(bad, 4, comparison_passed=False)
    assert report["passed"] is False and "inflated:failure_reasons" in report["mismatches"]
    assert not report["experiments"][1]["matched"]


@pytest.mark.parametrize(
    ("index", "changes", "error"),
    [
        (1, {"failure_reasons": ("budget", "correctness")}, "inflated:failure_reasons"),
        (
            1,
            {"budget_violations": ("max_growth_tokens", "max_response_tokens")},
            "inflated:budget_violations",
        ),
        (2, {"current_errors": ("count", "exact_records")}, "missing:current_errors"),
        (2, {"current_correct": True}, "missing:current_correct"),
        (2, {"current_records": 4}, "missing:current_records"),
        (2, {"current_valid": 0}, "missing:current_valid"),
        (3, {"baseline_correct": False, "baseline_errors": ("count",)}, "reduced:baseline_correct"),
        (
            3,
            {"current_tokens": 35, "delta_tokens": 0, "delta_percent": 0.0},
            "reduced:tokens_direction",
        ),
        (
            0,
            {"verified_properties": frozenset({"extraction", "record_count"})},
            "normal:verified_properties",
        ),
        (0, {"listed_fields": False}, "normal:listed_fields"),
        (0, {"delta_percent": 1.0}, "normal:token_delta_percent"),
        (0, {"call_count": 2}, "normal:call_count"),
        (
            1,
            {"current_tokens": 36, "delta_tokens": 16, "delta_percent": 80.0},
            "cross_experiment_measurements",
        ),
        (1, {"passed": True}, "inflated:exit_code"),
        (
            2,
            {"budget_passed": False, "failure_reasons": ("correctness", "budget")},
            "missing:budget_passed",
        ),
    ],
)
def test_demo_does_not_hide_unexpected_facts(
    index: int, changes: dict[str, Any], error: str
) -> None:
    rows = observations()
    rows[index] = rows[index].model_copy(update=changes)
    report = _demo._assess(rows, 4, comparison_passed=False)
    assert report["passed"] is False and error in report["mismatches"]


@pytest.mark.parametrize("variant", ["empty", "missing", "duplicate", "unknown", "reordered"])
def test_demo_rejects_missing_duplicate_or_reordered_results(variant: str) -> None:
    rows = observations()
    if variant == "empty":
        rows = []
    elif variant == "missing":
        rows.pop(3)
    elif variant == "duplicate":
        rows[3] = rows[0]
    elif variant == "unknown":
        rows[3] = rows[3].model_copy(update={"name": "UNTRUSTED_TEST_CASE"})
    else:
        rows[1], rows[2] = rows[2], rows[1]
    result = _demo._assess(rows, 4, comparison_passed=False)
    assert result["passed"] is False and "experiment_inventory_or_order" in result["mismatches"]
    assert "UNTRUSTED_TEST_CASE" not in json.dumps(result)


def test_demo_rejects_incorrect_overall_comparison_and_baseline_identity() -> None:
    assert not _demo._assess(observations(), 4, comparison_passed=True)["passed"]
    assert not _demo._assess(
        observations(), 4, comparison_passed=False, mismatches=("reference_or_method_identity",)
    )["passed"]


def test_demo_plan_is_fixed_and_strict() -> None:
    a, b = _demo._plan("baseline", 4), _demo._plan("current", 4)
    for p in (a, b):
        suite.require_valid_plan(p, strict=True)
        assert p.synthetic and p.repetitions == 1 and p.warmup_runs == 0 and p.total_calls == 4
        assert p.allowed_tools == ("list_items",) and p.max_total_calls == 4
        assert p.default_budget.max_growth_tokens == 0
        conn = p.connection.thaw()
        assert isinstance(conn, StdioServer)
        assert conn.args[:6] == ["-P", "-B", "-X", "utf8", "-m", "mcpbudget._demo_server"]
        assert [x.name for x in p.scenarios] == ["normal", "inflated", "missing", "reduced"]
        for sc in p.scenarios:
            assert sc.tool == "list_items" and len(sc.size_plans) == 1
            size = sc.size_plans[0]
            spec = size.assertions
            assert size.size == 4 and spec.expected_count == 4 and spec.unique_ids and spec.ordered
            assert spec.expected_ids == ["item-1", "item-2", "item-3", "item-4"]
            assert spec.exact_records == [{"id": f"item-{i}", "value": i} for i in range(1, 5)]
            assert (
                spec.exact_records_mode == "listed_fields"
                and sc.require_text_structured_equivalence
            )
    assert a.fixture_fingerprint == b.fixture_fingerprint and a.revision != b.revision
    assert [p.assert_fingerprint for p in a.scenarios] == [
        p.assert_fingerprint for p in b.scenarios
    ]


class _FakeWorker:
    def __init__(self, rc: int) -> None:
        self.rc = rc

    def wait(self, timeout: float) -> int:
        return self.rc

    def poll(self) -> int:
        return self.rc


@pytest.mark.parametrize(
    ("data", "rc", "code"),
    [
        (b"", 0, "demo_evidence"),
        (b"not json", 0, "demo_evidence"),
        (
            b'{"kind":"demo_measurements","kind":"duplicate","baseline":{},"current":{}}',
            0,
            "demo_evidence",
        ),
        (b'{"kind":"demo_measurements","baseline":{}}', 0, "demo_evidence"),
        (
            b'{"kind":"demo_measurements","baseline":{},"current":{},"unknown":1}',
            0,
            "demo_evidence",
        ),
        (b'{"error":"tokenizer"}', 2, "tokenizer"),
        (b'{"error":"timeout"}', 2, "timeout"),
        (b'{"error":"PRIVATE_TEST_ERROR"}', 2, "demo_execution"),
        (b"", 1, "demo_execution"),
        (b" " * (_demo.MAX_WORKER_BYTES + 1), 0, "demo_evidence"),
    ],
)
def test_worker_protocol_cannot_make_fake_success(
    monkeypatch: pytest.MonkeyPatch, data: bytes, rc: int, code: str
) -> None:
    def fake(*args: Any, **kwargs: Any) -> _FakeWorker:
        kwargs["stdout"].write(data)
        kwargs["stdout"].flush()
        return _FakeWorker(rc)

    monkeypatch.setattr("mcpbudget._demo.subprocess.Popen", fake)
    with pytest.raises(InspectionError) as error:
        _demo._worker_payload(4)
    assert error.value.code == code and "PRIVATE_TEST_ERROR" not in error.value.message


def test_spawn_failure_is_safe_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*args: Any, **kwargs: Any) -> Any:
        raise OSError("private test path")

    monkeypatch.setattr("mcpbudget._demo.subprocess.Popen", fail)
    with pytest.raises(InspectionError, match="Could not complete"):
        _demo._worker_payload(4)


def test_worker_env_drops_import_and_credential_settings(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PYTHONPATH", "PRIVATE_TEST_IMPORT")
    monkeypatch.setenv("OPENAI_API_KEY", "PRIVATE_TEST_KEY")
    monkeypatch.setenv("TIKTOKEN_CACHE_DIR", "local-cache")
    monkeypatch.setenv("NETRC", "PRIVATE_TEST_NETRC")
    monkeypatch.setenv("HTTPS_PROXY", "http://localhost:9000")
    monkeypatch.setenv("REQUESTS_CA_BUNDLE", "local-public-ca.pem")
    env = _demo._worker_env()
    assert "PYTHONPATH" not in env and "OPENAI_API_KEY" not in env
    assert Path(env["TIKTOKEN_CACHE_DIR"]) == tmp_path / "local-cache"
    assert env["NETRC"] == os.devnull
    assert env["HTTPS_PROXY"] == "http://localhost:9000"
    assert Path(env["REQUESTS_CA_BUNDLE"]) == tmp_path / "local-public-ca.pem"


def test_cli_mismatch_is_exit_1_and_help_does_not_measure(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake(*args: Any, **kwargs: Any) -> dict[str, Any]:
        rows = observations()
        rows.pop()
        return _demo._assess(rows, 4, comparison_passed=False)

    monkeypatch.setattr(_demo, "run", fake)
    runner = CliRunner()
    result = runner.invoke(app, ["demo", "--json"])
    assert result.exit_code == 1 and json.loads(result.stdout)["passed"] is False

    def must_not_measure(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("help must not invoke worker")

    monkeypatch.setattr(_demo, "run", must_not_measure)
    assert runner.invoke(app, ["demo", "--help"]).exit_code == 0
