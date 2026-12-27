"""Installed entry-point A/B checks: real SDK, adversarial peers, effects and replay."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from examples.verified_ab import prepare, write_config
from mcpbudget import _ab_cli, suite
from mcpbudget.cli import app


def command(
    root: Path, *args: str, expect: int = 0, as_json: bool = True, env: dict[str, str] | None = None
) -> tuple[dict[str, Any], subprocess.CompletedProcess[bytes]]:
    exe = Path(sys.executable).with_name("mcpbudget.exe" if os.name == "nt" else "mcpbudget")
    p = subprocess.run([str(exe), *args], cwd=root, capture_output=True, timeout=100, env=env)
    assert p.returncode == expect, (args, expect, p.returncode, p.stdout, p.stderr)
    assert b"Traceback" not in p.stderr
    result: dict[str, Any] = json.loads(p.stdout) if as_json else {}
    if as_json:
        assert p.stdout.endswith(b"\n") and not p.stdout.startswith(b"\x1b")
        if expect == 2:
            assert "error" in result and "decision" not in result
    return result, p


def call(
    root: Path, verb: str, *extra: str, expect: int = 0, env: dict[str, str] | None = None
) -> dict[str, Any]:
    return command(
        root,
        "workload",
        "ab",
        verb,
        "--reference-config",
        "A.toml",
        "--candidate-config",
        "B.toml",
        "--json",
        *extra,
        expect=expect,
        env=env,
    )[0]


def trace(root: Path, role: str) -> list[dict[str, Any]]:
    path = root / (role + ".trace")
    return [json.loads(s) for s in path.read_text().splitlines()] if path.exists() else []


def modify(root: Path, role: str, callback: Any) -> None:
    path = root / (role + ".toml")
    cfg = tomllib.loads(path.read_text())
    callback(cfg)
    write_config(path, cfg)


@pytest.mark.parametrize(
    "a,b,opts,rc,outcome,err",
    [
        ("default", "compact", {}, 0, "reduced", None),
        ("default", "swap-typed", {}, 1, "invalid", "exact_records"),
        ("swap", "compact", {}, 1, "invalid", "exact_records"),
        ("swap", "swap", {}, 1, "invalid", "exact_records"),
        ("default", "once", {}, 1, "invalid", "exact_records"),
        ("default", "aux", {}, 1, "invalid", "check:audit:exact_records"),
        ("default", "parity", {}, 1, "invalid", "channel:text_structured_divergence"),
        ("default", "loss", {}, 1, "invalid", "count"),
        ("default", "duplicate", {}, 1, "invalid", "duplicates"),
        ("default", "split", {}, 1, "invalid", "page_counts"),
        ("default", "shift-pages", {"ordered": False}, 0, "reduced", None),
        ("default", "reverse-order", {"ordered": False}, 0, "reduced", None),
        ("default", "reverse-order", {}, 1, "invalid", "exact_records"),
        ("default", "warmup-bad", {"warmups": 1, "repetitions": 2}, 0, "reduced", None),
        ("default", "noisy", {}, 0, "inconclusive", None),
        ("default", "same-size-content", {}, 0, "inconclusive", None),
        ("compact", "compact", {}, 0, "unchanged", None),
        ("compact", "default", {}, 1, "increased", None),
        ("default", "compact", {"repetitions": 1, "empty_secondary": True}, 0, "reduced", None),
        ("default", "extra-catalog", {}, 0, "reduced", None),
    ],
    ids=[
        "C11-reduced",
        "C03-type",
        "C04-A-invalid",
        "C14-both-invalid",
        "C06-one-trial",
        "C07-secondary",
        "C07-parity",
        "C08-loss",
        "C08-duplicate",
        "C08-page-vector",
        "C09-page-membership",
        "C10-unordered",
        "C10-ordered",
        "C12-warmup-value",
        "B09-noisy",
        "B10-content",
        "B06-unchanged",
        "B06-increased",
        "B11-single-empty-secondary",
        "M07-catalog",
    ],
)
def test_real_pair(
    tmp_path: Path, a: str, b: str, opts: dict[str, Any], rc: int, outcome: str, err: str | None
) -> None:
    root = tmp_path / "inputs"
    prepare(root, a, b, **opts)
    live = call(
        root,
        "run",
        "--allow-calls",
        "--save-evidence",
        "pair.json",
        "--markdown",
        "live.md",
        expect=rc,
    )
    counts = (trace(root, "A"), trace(root, "B"))
    want = (opts.get("repetitions", 3) + opts.get("warmups", 0)) * 2
    assert len(counts[0]) == len(counts[1]) == want
    assert [t["page"] for t in counts[0]] == [0, 1] * (want // 2)
    offline = call(root, "check", "--evidence", "pair.json", "--markdown", "offline.md", expect=rc)
    assert live == offline and (root / "live.md").read_bytes() == (root / "offline.md").read_bytes()
    assert (trace(root, "A"), trace(root, "B")) == counts
    assert live["outcome"] == outcome and live["decision"] == ("pass" if rc == 0 else "fail")
    raw = json.loads((root / "pair.json").read_bytes())
    ra = raw["reference"]["scenarios"][0]["results"][0]
    rb = raw["candidate"]["scenarios"][0]["results"][0]
    row = live["rows"][0]
    assert row["reference"]["trials"] == row["candidate"]["trials"] == opts.get("repetitions", 3)
    if err:
        assert err in ra["errors"] + rb["errors"]
    if a == "swap" and b == "compact":
        assert not live["reference_correct"] and live["candidate_correct"]
    if outcome == "invalid":
        assert row["deltas_diagnostic_only"] and b"FAIL" in (root / "live.md").read_bytes()
    if b == "shift-pages":
        assert (
            not row["projections"][0]["page_membership_verified"]
            and row["projections"][0]["concatenated_order"] == "not_configured"
        )
    if b == "parity":
        assert (
            row["projections"][0]["candidate"]["state"] == "passed"
            and row["parity_candidate"]["state"] == "failed"
        )
    if b == "same-size-content":
        assert (
            rb["response_tokens_min"] == rb["response_tokens_max"]
            and not rb["content_stable_across_trials"]
        )
    if opts.get("repetitions") == 1:
        assert row["reference"]["stability"] == "single_observation_only"
        assert row["reference"]["content_stable_in_observed_trials"] is None
        empty = row["projections"][2]
        assert (
            empty["expected_records"] == 0
            and empty["candidate"]["expected_empty_matched"]
            and not empty["candidate"]["matching_nonempty_records"]
        )
    if b == "extra-catalog":
        assert (
            not live["conditions"]["catalog_identical"]
            and not live["conditions"]["server_version_identical"]
            and live["conditions"]["same_server_name"]
        )
    if outcome == "inconclusive":
        assert (
            call(root, "check", "--evidence", "pair.json", "--require-reduction", expect=1)[
                "outcome"
            ]
            == "inconclusive"
        )
    if a == b == "compact":
        assert (
            call(root, "check", "--evidence", "pair.json", "--require-reduction", expect=1)[
                "outcome"
            ]
            == "unchanged"
        )


def test_B01_B02_B03_B04_B05_B06_B07_B08_B13_B14_current_policies(tmp_path: Path) -> None:
    root = tmp_path / "inputs"
    prepare(root, "mixed-a", "mixed-b", sizes=(4, 6), groups=("primary", "other"))
    # Four distinct real rows; reference historical absolute budget deliberately fails.
    modify(root, "A", lambda c: c.update(budgets={"max_response_tokens": 1}))
    modify(root, "B", lambda c: c.update(budgets={}))
    live = call(root, "run", "--allow-calls", "--save-evidence", "pair.json")
    assert live["outcome"] == "mixed" and live["decision"] == "pass"
    rows = live["rows"]
    assert [(r["scenario_index"], r["size"]) for r in rows] == [(1, 4), (1, 6), (2, 4), (2, 6)]
    assert {r["outcome"] for r in rows} == {"reduced", "increased"}
    assert not all(r["reference"]["historical_absolute_budget_passed"] for r in rows)
    before_a = trace(root, "A")
    before_b = trace(root, "B")
    assert len(before_a) == len(before_b) == 24
    assert (
        call(root, "check", "--evidence", "pair.json", "--require-reduction", expect=1)["outcome"]
        == "mixed"
    )
    max_b = max(r["candidate"]["response_tokens"] for r in rows)
    growth = max(r["delta_tokens"] for r in rows)
    ratio = max(
        r["candidate"]["response_tokens"] / r["candidate"]["valid_record_count"] for r in rows
    )
    # Exact absolute, growth-token and useful-record boundaries; no tool calls.
    for key, value in (
        ("max_response_tokens", max_b),
        ("max_growth_tokens", growth),
        ("max_tokens_per_useful_result", ratio),
    ):
        for limit, rc in ((value, 0), (value - 0.01 if key.endswith("result") else value - 1, 1)):
            modify(root, "B", lambda c, k=key, v=limit: c.update(budgets={k: v}))
            assert call(root, "check", "--evidence", "pair.json", expect=rc)["outcome"] == "mixed"

    # Independent current per-field inheritance with only one scenario override.
    def per_scenario(c: dict[str, Any]) -> None:
        c["budgets"] = {"max_response_tokens": max_b, "max_growth_tokens": growth}
        c["scenarios"][1]["budgets"] = {"max_growth_tokens": growth - 1}

    modify(root, "B", per_scenario)
    pol = call(root, "check", "--evidence", "pair.json", expect=1)
    assert pol["rows"][0]["policy"][0]["source"] == "default"
    assert pol["rows"][2]["policy"][1]["source"] == "scenario"
    assert (trace(root, "A"), trace(root, "B")) == (before_a, before_b)


@pytest.mark.parametrize(
    "case",
    [
        "P02-no-allow",
        "P02-no-B",
        "P03-invalid-tail",
        "S05-plan-allow",
        "S05-check-allow",
        "S05-check-save",
        "S05-check-current",
        "S12-duplicate-role",
        "S12-duplicate-path",
        "S12-extra",
        "S07-private-invalid-flag",
    ],
)
def test_no_effect_preflight_usage(tmp_path: Path, case: str) -> None:
    root = tmp_path / "inputs"
    prepare(root)
    prefix = ["workload", "ab"]
    base = ["--reference-config", "A.toml", "--candidate-config", "B.toml"]
    if case == "P02-no-allow":
        args = [*prefix, "run", *base, "--save-evidence", "pair.json", "--json"]
    elif case == "P02-no-B":
        args = [*prefix, "run", "--reference-config", "A.toml", "--allow-calls", "--json"]
    elif case == "P03-invalid-tail":
        with (root / "B.toml").open("a") as f:
            f.write("\nnot valid toml !\n")
        args = [*prefix, "run", *base, "--allow-calls", "--json"]
    elif case == "S05-plan-allow":
        args = ["--json", *prefix, "plan", *base, "--allow-calls"]
    elif case == "S05-check-allow":
        args = [
            "workload",
            "--json",
            "ab",
            "check",
            *base,
            "--evidence",
            "pair.json",
            "--allow-calls",
        ]
    elif case == "S05-check-save":
        args = [
            *prefix,
            "--json",
            "check",
            *base,
            "--evidence",
            "pair.json",
            "--save-evidence",
            "copy.json",
        ]
    elif case == "S05-check-current":
        args = [
            *prefix,
            "check",
            *base,
            "--evidence",
            "pair.json",
            "--current",
            "other.json",
            "--json",
        ]
    elif case == "S12-duplicate-role":
        args = [*prefix, "run", *base, "--reference-config", "A.toml", "--allow-calls", "--json"]
    elif case == "S12-duplicate-path":
        args = [
            *prefix,
            "run",
            *base,
            "--save-evidence",
            "a.json",
            "--save-evidence",
            "b.json",
            "--allow-calls",
            "--json",
        ]
    elif case == "S12-extra":
        args = [*prefix, "plan", *base, "EXTRA_PRIVATE_MARKER", "--json"]
    else:
        args = [*prefix, "plan", *base, "--PRIVATE_BAD_FLAG_MARKER"]
    _, p = command(root, *args, expect=2, as_json=case != "S07-private-invalid-flag")
    assert (
        b"PRIVATE_MARKER" not in p.stdout + p.stderr
        and b"PRIVATE_BAD_FLAG_MARKER" not in p.stdout + p.stderr
    )
    assert not trace(root, "A") and not trace(root, "B") and not (root / "pair.json").exists()


@pytest.mark.parametrize(
    "a,b,timeout",
    [
        ("error", "compact", False),
        ("incomplete", "compact", False),
        ("warmup-error", "compact", False),
        ("missing-tool", "compact", False),
        ("slow", "compact", True),
        ("compact", "missing-tool", False),
        ("compact", "different-name", False),
        ("missing-command", "compact", False),
    ],
)
def test_S03_C12_execution_errors(tmp_path: Path, a: str, b: str, timeout: bool) -> None:
    root = tmp_path / "inputs"
    prepare(root, a, b, warmups=1 if a == "warmup-error" else 0)
    if timeout:
        modify(root, "A", lambda c: c["workload"].update(request_timeout_seconds=0.25))
    if a == "missing-command":
        modify(root, "A", lambda c: c["server"].update(command="not-a-real-executable-ab-12345"))
    call(
        root,
        "run",
        "--allow-calls",
        "--save-evidence",
        "pair.json",
        "--markdown",
        "run.md",
        expect=2,
    )
    assert not (root / "pair.json").exists() and not (root / "run.md").exists()
    if a != "compact":
        assert not trace(root, "B")
    if b == "missing-tool":
        assert len(trace(root, "A")) == 6 and not trace(root, "B")
    if b == "different-name":
        assert len(trace(root, "A")) == len(trace(root, "B")) == 6


def test_S07_S08_privacy_and_unicode(tmp_path: Path) -> None:
    root = tmp_path / "SECRET_PATH_7A"
    prepare(root)
    for role in ("A", "B"):

        def change(c: dict[str, Any]) -> None:
            c["server"]["args"] += [
                "--private-marker",
                "SECRET_DATA_8B",
                "--stderr-marker",
                "SECRET_STDERR_9C",
                "--meta-marker",
                "SECRET_META_0D",
            ]
            c["scenarios"][0]["arguments"]["group"] = "SECRET_ARGUMENT_1E"

        modify(root, role, change)
    live, p = command(
        root,
        "workload",
        "ab",
        "run",
        "--reference-config",
        "A.toml",
        "--candidate-config",
        "B.toml",
        "--allow-calls",
        "--save-evidence",
        "pair.json",
        "--markdown",
        "report.md",
        "--json",
    )
    public = p.stdout + p.stderr + (root / "report.md").read_bytes()
    assert b"SECRET_" not in public and live["outcome"] == "reduced"
    private = (root / "pair.json").read_bytes()
    assert b"SECRET_ARGUMENT_1E" in private
    for marker in (b"SECRET_PATH_7A", b"SECRET_DATA_8B", b"SECRET_STDERR_9C", b"SECRET_META_0D"):
        assert marker not in private
    for bad in ("\x1b[31mBAD", "\u202eBAD", "<script>BAD</script>", "[BAD](x)", "::error::BAD"):
        modify(root, "B", lambda c, bad=bad: c.update(revision=bad))
        _, p = command(
            root,
            "workload",
            "ab",
            "plan",
            "--reference-config",
            "A.toml",
            "--candidate-config",
            "B.toml",
            "--json",
            expect=2,
        )
        assert b"BAD" not in p.stdout + p.stderr


def test_S09_failed_write_never_passes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path / "inputs"
    pa, pb = prepare(root)
    # Missing output parent must be rejected before either side starts.
    call(root, "run", "--allow-calls", "--save-evidence", "missing/pair.json", expect=2)
    assert not trace(root, "A") and not trace(root, "B")

    # Simulate a real delivery failure after the fully computed pair. Do not mask it as a pass.
    def fail_write(*_args: object, **_kwargs: object) -> None:
        raise OSError("private IO marker")

    monkeypatch.setattr(_ab_cli, "atomic_write_bytes", fail_write)
    result = CliRunner().invoke(
        app,
        [
            "workload",
            "ab",
            "run",
            "--reference-config",
            str(pa),
            "--candidate-config",
            str(pb),
            "--allow-calls",
            "--save-evidence",
            str(root / "pair.json"),
            "--json",
        ],
    )
    assert (
        result.exit_code == 2
        and "private IO marker" not in result.output
        and json.loads(result.stdout).get("error")
    )
    assert not (root / "pair.json").exists()


def test_S04_cancel_after_A_no_partial_pair(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "inputs"
    pa, pb = prepare(root)
    original = suite.execute_workload
    calls = 0

    def interrupted(*a: Any, **kw: Any) -> dict[str, Any]:
        nonlocal calls
        calls += 1
        if calls == 2:
            raise KeyboardInterrupt
        return original(*a, **kw)

    monkeypatch.setattr(suite, "execute_workload", interrupted)
    result = CliRunner().invoke(
        app,
        [
            "workload",
            "ab",
            "run",
            "--reference-config",
            str(pa),
            "--candidate-config",
            str(pb),
            "--allow-calls",
            "--save-evidence",
            str(root / "pair.json"),
            "--json",
        ],
    )
    assert result.exit_code == 2 and json.loads(result.stdout)["error"]["code"] == "cancelled"
    assert len(trace(root, "A")) == 6 and not trace(root, "B") and not (root / "pair.json").exists()


def test_S04_cancel_during_atomic_replace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path / "inputs"
    pa, pb = prepare(root)
    old_replace = os.replace

    def interrupted(source: Any, target: Any) -> None:
        if Path(target) == root / "pair.json":
            raise KeyboardInterrupt
        old_replace(source, target)

    monkeypatch.setattr(os, "replace", interrupted)
    result = CliRunner().invoke(
        app,
        [
            "workload",
            "ab",
            "run",
            "--reference-config",
            str(pa),
            "--candidate-config",
            str(pb),
            "--allow-calls",
            "--save-evidence",
            str(root / "pair.json"),
            "--json",
        ],
    )
    assert result.exit_code == 2 and json.loads(result.stdout)["error"]["code"] == "cancelled"
    assert len(trace(root, "A")) == len(trace(root, "B")) == 6
    assert not (root / "pair.json").exists() and not list(root.glob(".mcpbudget-*.tmp"))


def test_C05_both_incorrect_and_budget_preserved(tmp_path: Path) -> None:
    root = tmp_path / "inputs"
    prepare(root, "swap", "aux")
    modify(
        root,
        "B",
        lambda c: c.update(budgets={"max_response_tokens": 1, "max_tokens_per_useful_result": 1.0}),
    )
    report = call(root, "run", "--allow-calls", "--save-evidence", "pair.json", expect=1)
    row = report["rows"][0]
    assert (
        report["outcome"] == "invalid"
        and not report["reference_correct"]
        and not report["candidate_correct"]
        and not report["candidate_policy_passed"]
    )
    assert set(row["failure_reasons"]) == {"baseline_correctness", "correctness", "budget"}
    assert (
        row["candidate"]["tokens_per_useful_result"] is None
        and row["candidate"]["useful_ratio_unavailable_reason"] == "correctness_failed"
    )
    assert {p["name"] for p in row["policy"] if p["state"] == "failed"} == {
        "max_response_tokens",
        "max_tokens_per_useful_result",
    }


def test_C13_content_groups_are_local(tmp_path: Path) -> None:
    root = tmp_path / "inputs"
    prepare(root)
    report = call(root, "run", "--allow-calls", "--save-evidence", "pair.json")
    raw = json.loads((root / "pair.json").read_bytes())
    assert all(
        t["content_group"] == 0
        for side in ("reference", "candidate")
        for t in raw[side]["scenarios"][0]["results"][0]["trials"]
    )
    assert report["outcome"] == "reduced" and report["rows"][0]["delta_tokens"] < 0
    assert any("full equality" in value for value in report["limits"])
    assert "content_group" not in json.dumps(report)


def test_B06_increase_allowed_and_B07_reduced_with_equal_rows(tmp_path: Path) -> None:
    root = tmp_path / "inputs"
    prepare(root, "mixed-a", "compact", sizes=(4, 6))
    result = call(
        root, "run", "--allow-calls", "--save-evidence", "pair.json", "--require-reduction"
    )
    assert result["outcome"] == "reduced" and [r["outcome"] for r in result["rows"]] == [
        "reduced",
        "unchanged",
    ]
    rev = tmp_path / "reverse"
    prepare(rev, "compact", "mixed-a", sizes=(4, 6))
    modify(rev, "B", lambda c: c.update(budgets={}))
    increased = call(rev, "run", "--allow-calls", "--save-evidence", "pair.json")
    assert (
        increased["outcome"] == "increased"
        and increased["candidate_policy_state"] == "not_configured"
    )
    assert (
        call(rev, "check", "--evidence", "pair.json", "--require-reduction", expect=1)["outcome"]
        == "increased"
    )


def test_S06_plan_no_tokenizer_no_server(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import tiktoken

    from mcpbudget.tokenizers import Tiktoken

    root = tmp_path / "inputs"
    pa, pb = prepare(root)

    def prohibited(*_args: object, **_kwargs: object) -> Any:
        pytest.fail("offline accessed a tokenizer or server")

    monkeypatch.setattr(Tiktoken, "__init__", prohibited)
    monkeypatch.setattr(tiktoken, "get_encoding", prohibited)
    monkeypatch.setattr(suite, "execute_workload", prohibited)
    monkeypatch.setattr(subprocess, "Popen", prohibited)
    result = CliRunner().invoke(
        app,
        [
            "workload",
            "ab",
            "plan",
            "--reference-config",
            str(pa),
            "--candidate-config",
            str(pb),
            "--json",
        ],
    )
    assert result.exit_code == 0 and json.loads(result.stdout)["state"] == "eligible_not_measured"
    assert not trace(root, "A") and not trace(root, "B")


def test_run_no_evidence_without_opt_in(tmp_path: Path) -> None:
    root = tmp_path / "inputs"
    prepare(root)
    before = {p.name for p in root.iterdir()}
    result = call(root, "run", "--allow-calls")
    assert result["decision"] == "pass" and {p.name for p in root.iterdir()} - before == {
        "A.trace",
        "B.trace",
    }
