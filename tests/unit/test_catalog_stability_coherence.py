"""Semantic counter validation and probability presentation regressions IA6-03/04."""

from __future__ import annotations

import json
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from mcpbudget._stability_model import Protocol, Reason, Settings
from mcpbudget._stability_report import build, json_bytes, load_report, render_markdown, render_text
from tests.unit.test_catalog_stability import sample_series


def _mutated(field: str) -> dict[str, Any]:
    value: dict[str, Any] = json.loads(json_bytes(build(sample_series(policy=["order"]))))
    c = value["completeness"]
    if field == "zero-records":
        c["records_consumed"] = 0
    elif field == "only-three-records":
        c["records_consumed"] = 3
    elif field == "brackets-only":
        c["bytes_consumed"] = 2 * c["traversals"]["started"]
    elif field == "few-bytes":
        c["bytes_consumed"] = 2 * c["traversals"]["started"] + 2 * c["records_consumed"] - 1
    elif field == "missing-total-time":
        value["timing"] = dict(collection_seconds=1.0, analysis_seconds=0.1, total_seconds=0.0)
    elif field == "overlapping-time":
        value["timing"] = dict(collection_seconds=0.7, analysis_seconds=0.7, total_seconds=1.0)
    elif field == "too-large-local-id":
        e = value["dimensions"]["order"]["examples"][0]
        e["tool_ids"][0] = c["records_consumed"] + 1
    elif field == "missing-page-result":
        c["process_details"][0]["pages_requested"] += 1
        c["pages_requested"] += 1
    elif field == "impossible-order-witnesses":
        d = value["dimensions"]["order"]
        d["fresh_process"]["witness_count"] = d["witness_count"] = 6
        d["examples_truncated"] = True
    else:
        raise AssertionError(field)
    return value


@pytest.mark.parametrize(
    "field",
    [
        "zero-records",
        "only-three-records",
        "brackets-only",
        "few-bytes",
        "missing-total-time",
        "overlapping-time",
        "too-large-local-id",
        "missing-page-result",
        "impossible-order-witnesses",
    ],
)
def test_inconsistent_report_totals_rejected(field: str) -> None:
    with pytest.raises(ValidationError):
        load_report(json.dumps(_mutated(field)).encode())


@pytest.mark.parametrize(
    "p,n,expected_text",
    [
        (0.9999999999999999, 3, "p=0.9999999999999999,"),
        (0.5, 45, "0.9999999999999432"),
        (0.5, 100, "approximately 1"),
        (5e-324, 2, "p=5e-324,"),
    ],
)
def test_probability_text_respects_open_interval(p: float, n: int, expected_text: str) -> None:
    # Construct a genuinely incomplete plan of N starts, not a fictional complete plan.
    from mcpbudget._stability_collect import Series

    original = sample_series()
    settings = Settings.resolve("quick", n, 1, 300.0, [], p)
    series = Series(settings, original.server, clock=lambda: 0.0)
    series.mark_series_reason("total_deadline")
    series.finish()
    report = build(series)
    assert report.exit_code == 2 and report.method.probability is not None
    line = next(line for line in render_text(report).splitlines() if "Conditional model" in line)
    assert expected_text in line and line in render_markdown(report)
    assert "p=1," not in line and "p=0," not in line
    if report.method.probability.planned_detection_probability < 1:
        assert not line.endswith("= 1.")
    assert "not completed" in render_text(report)


def test_mandatory_sdk_definition_minimum() -> None:
    raw = _mutated("few-bytes")
    c = raw["completeness"]
    c["bytes_consumed"] = 2 * c["traversals"]["started"] + 20 * c["records_consumed"]
    # Enough for generic JSON object braces/commas, but not a single minimal
    # accepted SDK Tool per counted record.
    with pytest.raises(ValidationError):
        load_report(json.dumps(raw).encode())


@pytest.mark.parametrize("required", [False, True])
def test_valid_empty_series(required: bool) -> None:
    from mcpbudget._stability_collect import Series
    from tests.unit.test_catalog_stability import obs

    model = sample_series()
    settings = Settings.resolve("quick", 2, 1, 300.0, ["order"] if required else [], None)
    series = Series(settings, model.server, clock=lambda: 0.0)
    for p in series.processes:
        series.budget.begin()
        p.attempted = p.started = p.completed = True
        p.protocol = "2026-07-28"
        p.traversals_started = p.pages_requested = p.pages_received = 1
        p.observations.append(obs((), p.index))
        series.analyzer.add_process(p.observations)
    series.finish()
    report = load_report(json_bytes(build(series)))
    assert report.exit_code == (2 if required else 0)
    assert report.completeness.complete and report.completeness.records_consumed == 0
    assert report.completeness.bytes_consumed == 4
    assert report.dimensions["membership"].fresh_process.comparable_pairs == 1
    assert report.dimensions["order"].fresh_process.comparable_pairs == 0
    impossible = json.loads(json_bytes(report))
    impossible["completeness"]["bytes_consumed"] += 1
    with pytest.raises(ValidationError):
        load_report(json.dumps(impossible).encode())


@pytest.mark.parametrize("failure", ["before-request", "before-page", "uncharged", "bad-name"])
def test_failed_traversals_may_have_partial_charges(failure: str) -> None:
    from mcpbudget._stability_collect import Series

    model = sample_series()
    settings = Settings.resolve("quick", 2, 1, 300.0, [], None)
    series = Series(settings, model.server, clock=lambda: 0.0)
    for p in series.processes:
        p.attempted = p.started = True
        p.protocol = "2026-07-28"
        series.budget.begin()
        p.current = p.traversals_started = 1
        p.pages_requested = int(failure != "before-request")
        p.pages_received = int(failure in ("uncharged", "bad-name"))
        if p.pages_received:
            series.budget.record()
            if failure == "bad-name":
                series.budget.definition(len(b'{"inputSchema":{},"name":""}'))
        reason: Reason = "invalid_catalog" if p.pages_received else "process_timeout"
        p.fail(reason)
        series.mark_series_reason(reason)
    series.finish()
    report = load_report(json_bytes(build(series)))
    assert report.exit_code == 2 and not report.completeness.complete
    assert report.completeness.traversals.started == 2
    assert report.completeness.traversals.completed == 0
    assert report.completeness.records_consumed == (
        2 if failure in ("uncharged", "bad-name") else 0
    )
    if failure != "bad-name":
        assert report.completeness.bytes_consumed == 4


def test_timing_tolerates_only_small_accumulation_roundoff() -> None:
    raw = _mutated("missing-total-time")
    raw["timing"] = dict(collection_seconds=0.1, analysis_seconds=0.2, total_seconds=0.3)
    assert load_report(json.dumps(raw).encode()).timing.total_seconds == 0.3
    raw["timing"]["total_seconds"] = 0.299
    with pytest.raises(ValidationError):
        load_report(json.dumps(raw).encode())


def test_complete_field_scope_cannot_disagree_on_eligibility() -> None:
    doc = _mutated("zero-records")
    doc["completeness"]["records_consumed"] = 4
    d = doc["dimensions"]["input_schema"]
    d["status"] = "not_applicable"
    d["fresh_process"].update(status="not_applicable", comparable_pairs=0, fully_comparable_pairs=0)
    # This leaves decision, witness counts, and all report-shape fields unchanged.
    with pytest.raises(ValidationError):
        load_report(json.dumps(doc).encode())


# This oracle creates actual compact observations from independent JSON arrays
# and plausible sequential collector lifecycles, not altered report expectations.
_PLAN = st.lists(
    st.tuples(
        st.sampled_from(("modern", "legacy", "unknown")),
        st.lists(
            st.tuples(st.lists(st.integers(1, 8), unique=True, max_size=8), st.integers(1, 4)),
            max_size=3,
        ),
        st.integers(0, 4),
    ),
    min_size=2,
    max_size=6,
)


@given(_PLAN, st.one_of(st.none(), st.integers(0, 40)))
@settings(max_examples=500, deadline=None, derandomize=True)
def test_generated_valid_lifecycle_and_charge_reports(
    plans: list[tuple[str, list[tuple[list[int], int]], int]], cancel_at: int | None
) -> None:
    from mcpbudget._stability_collect import Series
    from mcpbudget.inspection import canonical_json
    from tests.unit.test_catalog_stability import obs

    model = sample_series()
    chosen = Settings.resolve("quick", len(plans), 3, 300.0, ["order"], None)
    series = Series(chosen, model.server, clock=lambda: 0.0)
    expected_bytes = expected_records = calls = 0

    def cancelled() -> bool:
        nonlocal calls
        calls += 1
        return cancel_at is not None and calls >= cancel_at

    series.analyzer.cancelled = cancelled
    for p, (mode, rows, failure) in zip(series.processes, plans, strict=True):
        p.attempted = True
        if mode == "unknown":
            p.started = bool(failure)
            p.fail("unsupported_protocol" if p.started else "transport")
        else:
            p.started = True
            protocol: Protocol = "2026-07-28" if mode == "modern" else "2025-11-25"
            p.protocol = protocol
            for index, (numbers, pages) in enumerate(rows, 1):
                p.traversals_started += 1
                series.budget.begin()
                payloads = []
                names = []
                digests = {}
                for number in numbers:
                    payload = {
                        "name": f"tool{number}",
                        "inputSchema": {"enum": [True if (number + p.index + index) % 2 else 1]},
                    }
                    payloads.append(payload)
                    series.budget.record()
                    series.budget.definition(len(canonical_json(payload).encode("utf-8")))
                    name = series.identities.identity(str(payload["name"]))
                    names.append(name)
                    digests[name] = series.identities.tool(payload)
                expected_bytes += len(
                    json.dumps(
                        payloads,
                        ensure_ascii=False,
                        sort_keys=True,
                        separators=(",", ":"),
                        allow_nan=False,
                    ).encode("utf-8")
                )
                expected_records += len(numbers)
                sizes = tuple(
                    (i + 1) * len(names) // pages - i * len(names) // pages for i in range(pages)
                )
                p.pages_requested += pages
                p.pages_received += pages
                p.observations.append(
                    obs(tuple(names), p.index, index, defs=digests, pages=sizes, protocol=protocol)
                )
            if len(rows) < chosen.in_process:
                if failure:
                    series.budget.begin()
                    expected_bytes += 2
                    p.traversals_started += 1
                    p.current = p.traversals_started
                    p.pages_requested += int(failure >= 2)
                    p.pages_received += int(failure >= 3)
                    if failure >= 3:
                        # One last record can fail serialization with no byte
                        # charge, or fail the name check after being charged.
                        series.budget.record()
                        expected_records += 1
                        if failure == 4:
                            size = len(b'{"inputSchema":{},"name":""}')
                            series.budget.definition(size)
                            expected_bytes += size
                p.fail("invalid_catalog" if failure >= 3 else "process_timeout")
            elif failure == 4:
                p.fail("process_timeout")  # cleanup after all traversals
            else:
                p.completed = True
        if p.failure is not None:
            series.mark_series_reason(p.failure)
        series.analyzer.add_process(p.observations)
        if series.analyzer.interrupted:
            assert series.analyzer.interruption_reason is not None
            series.mark_series_reason(series.analyzer.interruption_reason)
            break
    series.finish()
    report = load_report(json_bytes(build(series)))
    c = report.completeness
    assert (c.bytes_consumed, c.records_consumed) == (expected_bytes, expected_records)
    if report.dimensions["order"].comparable_pairs:
        altered = json.loads(json_bytes(report))
        altered["completeness"]["records_consumed"] = 0
        with pytest.raises(ValidationError):
            load_report(json.dumps(altered).encode())


def _equal_complete_report(
    *, changed: bool = False, membership_change: bool = False
) -> dict[str, Any]:
    """Six completed catalogs, intentionally enough schema bytes for count-only perturbations."""
    from mcpbudget._stability_collect import Series
    from tests.unit.test_catalog_stability import obs

    original = sample_series()
    settings_ = Settings.resolve("quick", 3, 2, 300.0, ["order"], None)
    series = Series(settings_, original.server, clock=lambda: 0.0)
    for p in series.processes:
        p.attempted = p.started = p.completed = True
        p.protocol = "2026-07-28"
        p.traversals_started = p.pages_requested = p.pages_received = 2
        names = (2, 1, 3) if changed and p.index == 2 else (1, 2, 3)
        if membership_change and p.index == 2:
            names = (1, 2, 4)
        for walk in (1, 2):
            series.budget.begin()
            for name in names:
                series.budget.record()
                value = {"name": str(name), "inputSchema": {"description": "x" * 64}}
                series.budget.definition(
                    len(json.dumps(value, sort_keys=True, separators=(",", ":")).encode())
                )
            p.observations.append(obs(names, p.index, walk))
        series.analyzer.add_process(p.observations)
    series.finish()
    result: dict[str, Any] = json.loads(json_bytes(build(series)))
    return result


@pytest.mark.parametrize("records", [17, 19])
@pytest.mark.parametrize("membership_change", [False, True])
def test_uniform_catalog_or_page_sizes_require_integral_record_counts(
    records: int, membership_change: bool
) -> None:
    doc = _equal_complete_report(membership_change=membership_change)
    assert doc["completeness"]["records_consumed"] == 18
    assert doc["dimensions"]["pagination"]["status"] == "unchanged"
    doc["completeness"]["records_consumed"] = records
    with pytest.raises(ValidationError):
        load_report(json.dumps(doc).encode())


@pytest.mark.parametrize("extra_pages", [1, 6])
def test_uniform_page_partition_requires_consistent_process_page_totals(extra_pages: int) -> None:
    doc = _equal_complete_report()
    c = doc["completeness"]
    for key in ("pages_requested", "pages_received"):
        c[key] += extra_pages
        c["process_details"][0][key] += extra_pages
    # Totals agree and every process remains below max_pages; nevertheless the
    # declared unchanged partition across the connected series makes it impossible.
    with pytest.raises(ValidationError):
        load_report(json.dumps(doc).encode())


def test_uniform_membership_requires_exact_common_name_pair_capacity() -> None:
    doc = _equal_complete_report()
    d = doc["dimensions"]["order"]["fresh_process"]
    assert d["comparable_pairs"] == 3
    d["comparable_pairs"] = d["fully_comparable_pairs"] = 2
    with pytest.raises(ValidationError):
        load_report(json.dumps(doc).encode())


def test_uniform_membership_bounds_local_ids_by_distinct_catalog_size() -> None:
    doc = _equal_complete_report(changed=True)
    e = doc["dimensions"]["order"]["examples"][0]
    e["tool_ids"][0] = 4
    with pytest.raises(ValidationError):
        load_report(json.dumps(doc).encode())


def test_uniform_membership_bounds_witness_occurrences_per_changed_pair() -> None:
    doc = _equal_complete_report(changed=True)
    d = doc["dimensions"]["order"]
    assert d["fresh_process"]["changed_pairs"] == 2
    d["fresh_process"]["witness_count"] = d["witness_count"] = 7
    d["examples_truncated"] = True
    with pytest.raises(ValidationError):
        load_report(json.dumps(doc).encode())


def test_examples_cannot_name_more_affected_ids_than_count() -> None:
    doc = _equal_complete_report(changed=True)
    examples = doc["dimensions"]["order"]["examples"]
    assert len(examples) == 4 and doc["dimensions"]["order"]["affected_count"] == 2
    examples[-1]["tool_ids"][0] = 3
    with pytest.raises(ValidationError):
        load_report(json.dumps(doc).encode())


def test_examples_cannot_cover_more_pairs_than_changed_pairs() -> None:
    doc = _equal_complete_report(changed=True)
    examples = doc["dimensions"]["order"]["examples"]
    assert len(examples) == 4
    examples[-1]["left"]["process"] = 1
    examples[-1]["right"]["process"] = 3
    with pytest.raises(ValidationError):
        load_report(json.dumps(doc).encode())


def test_each_primary_witness_id_occurs_at_most_once_per_pair() -> None:
    doc = _equal_complete_report(changed=True)
    d = doc["dimensions"]["order"]
    examples = d["examples"]
    assert (
        examples[0]["left"] == examples[1]["left"] and examples[0]["right"] == examples[1]["right"]
    )
    # Model both IDs as affected so the count bound doesn't detect this by itself.
    d["affected_count"] = d["fresh_process"]["affected_count"] = 3
    d["witness_count"] = d["fresh_process"]["witness_count"] = 5
    d["examples_truncated"] = True
    examples[1]["tool_ids"] = [examples[0]["tool_ids"][0], 3]
    with pytest.raises(ValidationError):
        load_report(json.dumps(doc).encode())


def test_full_series_bytes_cannot_exceed_sum_of_catalog_limits() -> None:
    doc = _equal_complete_report()
    c = doc["completeness"]
    c["bytes_consumed"] = (
        c["traversals"]["completed"] * doc["method"]["limits"]["catalog_bytes"] + 1
    )
    assert c["bytes_consumed"] < doc["method"]["limits"]["series_bytes"]
    with pytest.raises(ValidationError):
        load_report(json.dumps(doc).encode())


def test_untruncated_full_witnesses_determine_affected_count() -> None:
    doc = _equal_complete_report(changed=True)
    d = doc["dimensions"]["order"]
    assert not d["examples_truncated"] and d["fresh_process"]["witness_count"] == 4
    d["affected_count"] = d["fresh_process"]["affected_count"] = 3
    with pytest.raises(ValidationError):
        load_report(json.dumps(doc).encode())


def test_incomplete_report_record_capacity_cannot_be_fabricated() -> None:
    doc = _equal_complete_report(changed=True)
    # All observations are available but the final direct-child cleanup failed.
    # This preserves real earlier witnesses and requires exit 2 independently
    # of selected-policy violation. Full-series exact arithmetic must not be used.
    c = doc["completeness"]
    c["process_details"][-1]["completed"] = False
    c["processes"]["completed"] -= 1
    c["processes"]["failed"] += 1
    c["complete"] = False
    c["reasons"] = ["process_timeout"]
    c["failures"] = [{"process": 3, "traversal": None, "reason": "process_timeout"}]
    doc["decision"] = "inconclusive"
    doc["exit_code"] = 2
    assert load_report(json.dumps(doc).encode()).exit_code == 2
    c["records_consumed"] = 0
    with pytest.raises(ValidationError):
        load_report(json.dumps(doc).encode())


@pytest.mark.parametrize("changed", [False, True])
def test_complete_series_respects_observation_deadline(changed: bool) -> None:
    doc = _equal_complete_report(changed=changed)
    limit = doc["method"]["max_total_seconds"]
    for elapsed in (limit - 0.1, limit, limit + 5e-10):
        doc["timing"]["total_seconds"] = elapsed
        assert load_report(json.dumps(doc).encode()).exit_code == int(changed)
    for elapsed in (limit + 1e-6, limit + 1.0):
        doc["timing"]["total_seconds"] = elapsed
        with pytest.raises(ValidationError, match="deadline"):
            load_report(json.dumps(doc).encode())


@pytest.mark.parametrize("changed", [False, True])
def test_uniform_definitions_require_integral_bytes_per_walk(changed: bool) -> None:
    # Permuting tools changes their sequence but not the UTF-8 array length.
    doc = _equal_complete_report(changed=changed)
    c = doc["completeness"]
    total, walks = c["bytes_consumed"], c["traversals"]["completed"]
    assert walks == 6 and total % walks == 0
    assert load_report(json.dumps(doc).encode()).exit_code == int(changed)
    for delta in (-1, 1, walks - 1):
        c["bytes_consumed"] = total + delta
        with pytest.raises(ValidationError, match="byte"):
            load_report(json.dumps(doc).encode())


def test_incomplete_series_can_exceed_deadline_and_charge_partial_bytes() -> None:
    series = sample_series(partial=True)
    series.total_seconds = series.settings.max_total_seconds + 1
    series.mark_series_reason("total_deadline")
    series.budget.consumed_bytes += 1
    report = load_report(json_bytes(build(series)))
    assert not report.completeness.complete and report.exit_code == 2


@pytest.mark.parametrize("field", ["description", "inputSchema", "outputSchema", "title", "name"])
def test_changed_definition_allows_unequal_catalog_bytes(field: str) -> None:
    from mcpbudget._stability_collect import Series
    from mcpbudget.inspection import canonical_json
    from tests.unit.test_catalog_stability import obs

    model = sample_series()
    series = Series(model.settings, model.server, clock=lambda: 0.0)
    for p in series.processes:
        p.attempted = p.started = p.completed = True
        p.protocol = "2026-07-28"
        p.traversals_started = p.pages_requested = p.pages_received = 1
        tool: dict[str, Any] = {"name": "a", "inputSchema": {"type": "object"}}
        text = "x" * p.index
        tool[field] = {"type": "object", "description": text} if field.endswith("Schema") else text
        series.budget.begin()
        series.budget.record()
        series.budget.definition(len(canonical_json(tool).encode()))
        name = series.identities.identity(tool["name"])
        p.observations.append(obs((name,), p.index, defs={name: series.identities.tool(tool)}))
        series.analyzer.add_process(p.observations)
    series.finish()
    assert series.budget.consumed_bytes % 2 == 1
    assert load_report(json_bytes(build(series))).observation == "change_observed"
