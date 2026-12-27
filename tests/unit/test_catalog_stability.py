"""Finite independent reference and systematic boundary tests for catalog stability."""

from __future__ import annotations

import asyncio
import json
from decimal import Decimal, localcontext
from itertools import combinations, permutations, product
from pathlib import Path
from typing import Any, cast

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from mcpbudget import _stability
from mcpbudget._stability_analysis import Analyzer, analyze
from mcpbudget._stability_collect import ProcessState, Series, classify_exception
from mcpbudget._stability_model import (
    Budget,
    Deadline,
    IdentityTable,
    Observation,
    Point,
    Protocol,
    Settings,
    Stop,
    detection_probability,
)
from mcpbudget._stability_report import (
    DimensionReport,
    build,
    decide,
    json_bytes,
    load_report,
    render_markdown,
)
from mcpbudget.config import StdioServer
from mcpbudget.models import InspectionError


def _deadline() -> Deadline:
    return Deadline(10**20, lambda: 0.0)


def obs(
    names: tuple[int, ...],
    process: int,
    traversal: int = 1,
    *,
    defs: dict[int, tuple[bytes, bytes, bytes, bytes]] | None = None,
    protocol: Protocol = "2026-07-28",
    pages: tuple[int, ...] | None = None,
    cache: tuple[bytes, ...] | None = None,
    meta: tuple[bytes, ...] | None = None,
    server: bytes = b"server",
) -> Observation:
    sizes = pages if pages is not None else (len(names),)
    return Observation(
        Point(process, traversal),
        protocol,
        names,
        defs if defs is not None else {name: (b"d", b"i", b"o", b"m") for name in names},
        sizes,
        server,
        (cache if cache is not None else (b"cache",) * len(sizes))
        if protocol == "2026-07-28"
        else None,
        meta if meta is not None else (b"meta",) * len(sizes),
    )


def reference(
    rows: tuple[tuple[int, ...], ...], key: str
) -> tuple[int, int, set[int], set[tuple[int, int]]]:
    """Independent test-only brute force over unordered pairs of *names*, not ranks."""
    eligible = changed = 0
    affected: set[int] = set()
    witnesses: set[tuple[int, int]] = set()
    for (i, a), (j, b) in combinations(enumerate(rows, 1), 2):
        if key == "membership":
            eligible += 1
            found = set(a) ^ set(b)
        else:
            shared = set(a) & set(b)
            if len(shared) < 2:
                continue
            eligible += 1
            found = set()
            for x, y in combinations(sorted(shared), 2):
                if (a.index(x) < a.index(y)) != (b.index(x) < b.index(y)):
                    found.update((x, y))
        if found:
            changed += 1
            affected.update(found)
            witnesses.add((i, j))
    return eligible, changed, affected, witnesses


def test_finite_all_pairs_and_policies() -> None:
    rows = tuple(row for size in range(4) for row in permutations((1, 2, 3), size))
    assert len(rows) == 16
    for triple in product(rows, repeat=3):
        observations = [obs(row, i) for i, row in enumerate(triple, 1)]
        result = analyze(observations, _deadline())
        reports = {k: DimensionReport.from_state(v) for k, v in result.items()}
        want = {k: reference(triple, k) for k in ("order", "membership")}
        for key in ("order", "membership"):
            value = result[key].fresh_process
            expected = want[key]
            assert (value.comparable_pairs, value.changed_pairs, value.affected) == expected[:3]
            assert value.considered_pairs == value.evaluated_pairs == 3
            assert result[key].in_process.status == "not_assessed"
            assert {(e.left.process, e.right.process) for e in value.examples} <= expected[3]
            if key == "order":
                for e in value.examples:
                    a, b = triple[e.left.process - 1], triple[e.right.process - 1]
                    x, y = e.tool_ids
                    assert (a.index(x) < a.index(y)) != (b.index(x) < b.index(y))
            else:
                for e in value.examples:
                    a, b = triple[e.left.process - 1], triple[e.right.process - 1]
                    assert e.tool_ids[0] in set(a) ^ set(b)
        for policy in ([], ["order"], ["membership"], ["membership", "order"]):
            p, _, _, code = decide(True, reports, cast(list[Any], policy))
            expected_missing = [key for key in policy if want[key][0] == 0]
            expected_violations = [key for key in policy if want[key][1] > 0]
            assert p.unassessed == expected_missing and p.violations == expected_violations
            assert code == (2 if expected_missing else int(bool(expected_violations)))


@given(
    st.lists(
        st.lists(st.integers(1, 8), unique=True, max_size=8).map(tuple), min_size=2, max_size=6
    )
)
@settings(max_examples=300, deadline=None, derandomize=True)
def test_relative_order_symmetry(rows: list[tuple[int, ...]]) -> None:
    for ordered in (rows, rows[::-1]):
        result = analyze([obs(item, i) for i, item in enumerate(ordered, 1)], _deadline())
        for key in ("order", "membership"):
            counter = result[key].fresh_process
            expected = reference(tuple(ordered), key)
            assert (counter.comparable_pairs, counter.changed_pairs, counter.affected) == expected[
                :3
            ]


_JSON = st.recursive(
    st.none() | st.booleans() | st.integers(-2, 3) | st.text(max_size=4),
    lambda value: (
        st.lists(value, max_size=3) | st.dictionaries(st.text(max_size=3), value, max_size=3)
    ),
    max_leaves=8,
)


@given(st.lists(st.tuples(st.booleans(), _JSON), min_size=2, max_size=5))
@settings(max_examples=350, deadline=None, derandomize=True)
def test_field_presence_and_types_later_names(values: list[tuple[bool, Any]]) -> None:
    table = IdentityTable(key=b"\x11" * 32)
    observations = [obs((1,), 1)]
    independent = []
    for index, (present, value) in enumerate(values, 2):
        payload = {"name": "x", "inputSchema": {"type": "object"}}
        if present:
            payload["outputSchema"] = value
        definitions = {1: (b"d", b"i", b"o", b"m"), 2: table.tool(payload)}
        observations.append(obs((1, 2), index, defs=definitions))
        independent.append(
            json.dumps(
                [present, value] if present else [False],
                sort_keys=True,
                ensure_ascii=False,
                allow_nan=False,
            )
        )
    expected = sum(a != b for a, b in combinations(independent, 2))
    for group in (observations, list(reversed(observations))):
        # Renumber the reversal to independently verify chronology invariance.
        rebuilt = [obs(o.names, i, defs=o.definitions) for i, o in enumerate(group, 1)]
        state = analyze(rebuilt, _deadline())["output_schema"].fresh_process
        assert state.changed_pairs == expected
        assert state.affected == ({2} if expected else set())
        assert state.comparable_pairs == len(rebuilt) * (len(rebuilt) - 1) // 2


def test_typed_field_keys_and_order() -> None:
    table = IdentityTable(key=b"fixed" * 6)
    a = {"name": "a", "inputSchema": {"properties": {"a": {"enum": [True, 1]}, "b": {}}}}
    b = {"name": "a", "inputSchema": {"properties": {"b": {}, "a": {"enum": [True, 1]}}}}
    c = {"name": "a", "inputSchema": {"properties": {"a": {"enum": [1, 1]}, "b": {}}}}
    assert table.tool(a) == table.tool(b)
    assert table.tool(a)[1] != table.tool(c)[1]
    for absent, present in (
        ({}, {"description": None}),
        ({}, {"description": ""}),
        ({}, {"outputSchema": {}}),
        ({}, {"outputSchema": None}),
    ):
        assert table.tool(absent) != table.tool(present)
    assert table.tool({"_meta": {"v": False}}) != table.tool({"_meta": {"v": 0}})


@pytest.mark.parametrize("mode,expected", [("inner", (0, 2)), ("fresh", (1, 0)), ("both", (1, 2))])
def test_scope_separation(mode: str, expected: tuple[int, int]) -> None:
    a, b = (1, 2, 3), (2, 1, 3)
    rows = {"inner": (a, b, a, b), "fresh": (a, a, b, b), "both": (a, b, b, a)}[mode]
    state = analyze([obs(row, i // 2 + 1, i % 2 + 1) for i, row in enumerate(rows)], _deadline())[
        "order"
    ]
    assert (state.fresh_process.changed_pairs, state.in_process.changed_pairs) == expected
    assert state.fresh_process.considered_pairs == 1 and state.in_process.considered_pairs == 2


def test_pagination_not_metadata_drift() -> None:
    a = obs((1, 2, 3, 4), 1, pages=(2, 0, 2))
    b = obs((1, 2, 3, 4), 2, pages=(4,))
    states = analyze([a, b], _deadline())
    assert {key for key, group in states.items() if group.status == "changed"} == {"pagination"}
    assert states["cache_metadata"].fresh_process.fully_comparable_pairs == 1
    changed = obs(b.names, 2, pages=(4,), cache=(b"new",))
    assert analyze([a, changed], _deadline())["cache_metadata"].status == "changed"
    # Nonuniform metadata with only an identical interval can be assessed partially.
    a = obs((1, 2, 3, 4), 1, pages=(1, 1, 2), meta=(b"a", b"b", b"c"))
    b = obs((1, 2, 3, 4), 2, pages=(1, 3), meta=(b"a", b"z"))
    c = analyze([a, b], _deadline())["result_metadata"].fresh_process
    assert c.comparable_pairs == 1 and c.fully_comparable_pairs == 0 and c.changed_pairs == 0
    assert c.status == "not_assessed"
    legacy = analyze(
        [obs((1,), 1, protocol="2025-11-25"), obs((1,), 2, protocol="2025-11-25")], _deadline()
    )
    assert legacy["cache_metadata"].status == "not_assessed"


def test_protocol_incompatibility_keeps_late_pair() -> None:
    result = analyze(
        [obs((1, 2), 1), obs((1, 2), 2, protocol="2025-11-25"), obs((2, 1), 3)], _deadline()
    )
    state = result["order"].fresh_process
    assert state.considered_pairs == 3 and state.unavailable_pairs == 2
    assert state.comparable_pairs == state.changed_pairs == 1


def test_witness_truncation_and_exact_counts() -> None:
    names = tuple(range(1, 201))
    state = analyze(
        [obs(names, 1, 1), obs(names[::-1], 1, 2), obs(names[::-1], 2, 1), obs(names, 2, 2)],
        _deadline(),
    )["order"]
    report = DimensionReport.from_state(state)
    assert report.affected_count == 200 and report.witness_count == 600
    assert len(report.examples) == 20 and report.examples_truncated
    assert {e.scope for e in report.examples} == {"fresh_process", "in_process"}
    assert report == DimensionReport.from_state(state)


def test_incomplete_analysis_preserves_positive_fact() -> None:
    calls = 0

    def clock() -> float:
        nonlocal calls
        calls += 1
        return float(calls)

    analyzer = Analyzer(Deadline(20.0, clock))
    analyzer.add_process([obs((1, 2, 3), 1)])
    analyzer.add_process([obs((2, 1, 3), 2)])
    analyzer.add_process([obs((1, 2, 3), 3)])
    result = analyzer.finalize()
    assert analyzer.interrupted
    assert result["order"].status == "changed"
    assert result["order"].fresh_process.considered_pairs == 3
    assert not all(v.fresh_process.count_complete for v in result.values())
    assert result["order"].fresh_process.affected == {1, 2}


def test_catalog_and_series_limits_charge_failures() -> None:
    limit = Budget(catalog_limit=10, byte_limit=25, record_limit=10)
    limit.begin()
    limit.record()
    limit.definition(8)
    assert limit.walk_bytes == 10 and limit.consumed_bytes == 10
    limit.before_request()  # a following empty page can legally end the traversal
    limit.record()
    with pytest.raises(Stop, match="catalog_limit"):
        limit.definition(1)
    assert limit.consumed_bytes == 12 and limit.consumed_records == 2
    limit.begin()
    limit.record()
    limit.definition(8)
    assert limit.consumed_bytes == 22
    limit.begin()
    limit.record()
    with pytest.raises(Stop, match="series_bytes_limit"):
        limit.definition(2)
    assert limit.consumed_bytes == 25
    with pytest.raises(Stop, match="series_bytes_limit"):
        limit.before_request()
    small = Budget(catalog_limit=10, byte_limit=100, record_limit=2)
    small.begin()
    small.record()
    small.definition(1)
    small.record()
    small.definition(1)
    with pytest.raises(Stop, match="series_records_limit"):
        small.before_request()


@pytest.mark.parametrize("p", [5e-324, 1e-300, 1e-15, 0.001, 0.1, 0.5, 0.9, 1 - 1e-15, 1 - 2**-53])
@pytest.mark.parametrize("n", [2, 3, 5, 10, 29, 30, 100])
def test_probability_high_precision(p: float, n: int) -> None:
    with localcontext() as ctx:
        ctx.prec = 500
        x = Decimal.from_float(p)
        expected = float(1 - x**n - (1 - x) ** n)
    computed = detection_probability(p, n)
    assert computed == pytest.approx(expected, rel=1e-12, abs=5e-324)
    if n == 29 and p == 0.1:
        assert computed > 0.95 and detection_probability(p, n - 1) < 0.95


def sample_series(
    *, changed: bool = True, partial: bool = False, policy: list[str] | None = None
) -> Series:
    settings_ = Settings.resolve("quick", 2, 1, 300, policy or [], None)
    server = StdioServer(transport="stdio", command="python")
    series = Series(settings_, server, clock=lambda: 0.0)
    for index, state in enumerate(series.processes, 1):
        state.attempted = state.started = True
        state.protocol = "2026-07-28"
        state.traversals_started = state.pages_requested = state.pages_received = 1
        # The sample includes two charged SDK Tool definitions per traversal
        # (in the partial control, the second is a duplicate).
        series.budget.begin()
        for _ in range(2):
            series.budget.record()
            series.budget.definition(len(b'{"inputSchema":{},"name":"x"}'))
        if partial and index == 2:
            state.current = 1
            state.fail("duplicate_tool")
            series.mark_series_reason("duplicate_tool")
        else:
            state.observations = [obs((2, 1) if index == 2 and changed else (1, 2), index)]
            state.completed = True
        series.analyzer.add_process(state.observations)
    series.finish()
    return series


def test_report_schema_and_mixed_policy() -> None:
    good = build(sample_series(policy=["order"]))
    assert good.exit_code == 1 and good.policy.violations == ["order"]
    raw = json_bytes(good)
    assert load_report(raw) == good
    model = json.loads(raw)
    for field in (
        "kind",
        "report_version",
        "method",
        "completeness",
        "dimensions",
        "observation",
        "policy",
        "decision",
        "exit_code",
    ):
        altered = dict(model)
        altered.pop(field)
        with pytest.raises(ValueError):
            load_report(json.dumps(altered).encode())
    for field, value in (
        ("exit_code", True),
        ("exit_code", 0),
        ("decision", "pass"),
        ("observation", "no_change_observed"),
        ("report_version", True),
    ):
        altered = {**model, field: value}
        with pytest.raises(ValueError):
            load_report(json.dumps(altered).encode())
    for raw_bad in (
        b'{"kind":"catalog_stability","kind":"catalog_stability"}',
        b'{"x":NaN}',
        b'{"x":Infinity}',
        raw + raw,
    ):
        with pytest.raises(ValueError):
            load_report(raw_bad)
    for changed, field, location in (
        (0, "affected_count", ("dimensions", "order")),
        (False, "count_complete", ("dimensions", "order", "fresh_process")),
        (True, "changed_pairs", ("dimensions", "order", "fresh_process")),
        ("false", "complete", ("completeness",)),
    ):
        altered = json.loads(raw)
        target = altered
        for key in location:
            target = target[key]
        target[field] = changed
        with pytest.raises(ValidationError):
            load_report(json.dumps(altered).encode())
    assert "FAIL (exit 1)" in render_markdown(good)


def test_nested_cancellation_priority() -> None:
    wrapped = BaseExceptionGroup(
        "outer",
        [RuntimeError("synthetic"), BaseExceptionGroup("inner", [asyncio.CancelledError()])],
    )
    assert classify_exception(wrapped, _deadline(), _deadline()) == "cancelled"
    state = ProcessState(1)
    state.fail("duplicate_tool")
    state.fail("transport")
    assert state.failure == "duplicate_tool"


def test_preflight_hardlink_and_shared_output(tmp_path: Path) -> None:
    config = tmp_path / "config.toml"
    config.write_text("reviewed input")
    peer = tmp_path / "peer.py"
    peer.write_text("synthetic fixture")
    hard = tmp_path / "hard"
    hard.hardlink_to(peer)
    server = StdioServer(transport="stdio", command="python", args=[str(peer)])
    for target in (config, peer, hard, tmp_path):
        with pytest.raises(InspectionError):
            _stability.preflight(config, server, target, None)
    same = tmp_path / "same"
    with pytest.raises(InspectionError):
        _stability.preflight(config, server, same, same)
    assert peer.read_text() == "synthetic fixture"


@pytest.mark.parametrize(
    "case",
    [
        "complete0",
        "complete1",
        "incomplete2",
        "missing",
        "empty",
        "old",
        "truncated",
        "bad-json",
        "duplicate-json",
        "over-deadline",
        "unequal-bytes",
        "same-crlf",
        "same-whitespace",
        "same-second-json",
        "wrong-code",
        "oversize-json",
        "oversize-md",
        "summary-limit",
        "write-failure",
        "stderr",
        "symlink",
        "hardlink",
    ],
)
def test_job_summary_binds_current_run_and_exit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    import subprocess

    from mcpbudget._stability_report import MAX_REPORT_BYTES
    from scripts import stability_job_summary as adapter

    summary = tmp_path / "summary.md"
    prior = b"old summary\n"
    if case == "summary-limit":
        prior = b"x" * MAX_REPORT_BYTES
    if case == "write-failure":
        summary.mkdir()
    else:
        summary.write_bytes(prior)
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    report = build(
        sample_series(
            changed=case == "complete1",
            partial=case == "incomplete2",
            policy=["order"] if case == "complete1" else [],
        )
    )
    raw = json_bytes(report)
    md = render_markdown(report).encode()
    expected = report.exit_code if case in ("complete0", "complete1", "incomplete2") else 2
    reads = 0
    original = adapter._read_bounded

    def read(path: Path) -> bytes:
        nonlocal reads
        reads += 1
        return original(path)

    monkeypatch.setattr(adapter, "_read_bounded", read)

    def fake_run(args: list[str], **kwargs: Any) -> subprocess.CompletedProcess[bytes]:
        output = Path(args[args.index("--output") + 1])
        markdown = Path(args[args.index("--markdown") + 1])
        assert output.parent == markdown.parent and not output.exists() and not markdown.exists()
        code = report.exit_code
        stdout = raw
        stderr = b""
        if case == "incomplete2":
            # Even a fake green file at the NEW path must not be read on exit 2.
            stale = build(sample_series(changed=False))
            output.write_bytes(json_bytes(stale))
            markdown.write_text(render_markdown(stale))
        elif case == "missing":
            pass
        elif case == "empty":
            output.write_bytes(b"")
            markdown.write_bytes(b"")
        elif case == "old":
            stale = build(sample_series(changed=True, policy=["order"]))
            output.write_bytes(json_bytes(stale))
            markdown.write_text(render_markdown(stale))
        elif case == "truncated":
            output.write_bytes(raw)
            markdown.write_bytes(md[:-10])
        elif case in ("over-deadline", "unequal-bytes"):
            # Change one field in both canonical copies. Markdown omits this field.
            doc = json.loads(raw)
            if case == "over-deadline":
                doc["timing"]["total_seconds"] = doc["method"]["max_total_seconds"] + 1
            else:
                doc["completeness"]["bytes_consumed"] += 1
            stdout = (json.dumps(doc, sort_keys=True, separators=(",", ":")) + "\n").encode()
            output.write_bytes(stdout)
            markdown.write_bytes(md)
        elif case == "bad-json":
            stdout = b"{bad"
            output.write_bytes(stdout)
            markdown.write_bytes(md)
        elif case == "duplicate-json":
            stdout = raw.replace(b"{", b'{"kind":"catalog_stability",', 1)
            output.write_bytes(stdout)
            markdown.write_bytes(md)
        elif case in ("same-crlf", "same-whitespace", "same-second-json"):
            if case == "same-crlf":
                stdout = raw.replace(b"\n", b"\r\n")
            elif case == "same-whitespace":
                stdout = raw + b" "
            else:
                stdout = raw + raw
            output.write_bytes(stdout)
            markdown.write_bytes(md)
        elif case == "wrong-code":
            code = 1
            output.write_bytes(raw)
            markdown.write_bytes(md)
        elif case == "oversize-json":
            stdout = b"x" * (MAX_REPORT_BYTES + 1)
            output.write_bytes(stdout)
            markdown.write_bytes(md)
        elif case == "oversize-md":
            output.write_bytes(raw)
            markdown.write_bytes(b"x" * (MAX_REPORT_BYTES + 1))
        elif case == "stderr":
            output.write_bytes(raw)
            markdown.write_bytes(md)
            stderr = b"raw synthetic diagnostics"
        elif case in ("symlink", "hardlink"):
            source = tmp_path / "old.json"
            source.write_bytes(raw)
            if case == "symlink":
                output.symlink_to(source)
            else:
                output.hardlink_to(source)
            markdown.write_bytes(md)
        else:
            output.write_bytes(raw)
            markdown.write_bytes(md)
        return subprocess.CompletedProcess(args, code, stdout, stderr)

    monkeypatch.setattr(subprocess, "run", fake_run)
    assert adapter.main(["mcpbudget", "stability", "-c", "reviewed.toml"]) == expected
    if case in ("complete0", "complete1"):
        assert summary.read_bytes() == prior + md
    elif case == "write-failure":
        assert summary.is_dir()
    else:
        assert summary.read_bytes() == prior
    if case == "incomplete2":
        assert reads == 0
