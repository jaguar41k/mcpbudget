"""Independent adjacent counterexamples: physically impossible full-record observations.

The first three counterexamples were reproduced against the first frozen wheel
with a correctly recomputed pair binding. Check only observable implications;
never claim to recover absent original response bodies.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any, Literal

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from examples.verified_ab import prepare, write_config
from mcpbudget import suite
from mcpbudget._ab_evidence import binding, canonical_bytes, decode_evidence, form_evidence
from mcpbudget._ab_plan import PairPlan, prepare_pair
from mcpbudget.models import InspectionError


def measured(
    root: Path,
    adapter: str = "structured_json",
    variant: str = "compact",
    parity: bool = False,
    flatten: bool = False,
    ordered: bool = True,
) -> tuple[PairPlan, dict[str, Any]]:
    import tomllib

    pa, pb = prepare(root, variant, variant, repetitions=1)
    manifest = json.loads((root / "manifest.json").read_bytes())
    if variant == "lines":
        manifest["scenarios"]["rows"]["4"] = {
            "exact_records": [{"line": f"line-{i}", "id": f"line-{i}"} for i in range(1, 5)],
            "expected_page_counts": [2, 2],
        }
    elif variant == "blank-lines":
        manifest["scenarios"]["rows"]["4"] = {
            "exact_records": [{"line": "", "id": ""}, {"line": "", "id": ""}],
            "expected_page_counts": [1, 1],
        }
    elif variant in (
        "structured-only-large",
        "text-only-large",
        "structured-only-uneven",
        "structured-only-balanced",
    ):
        manifest["scenarios"]["rows"]["4"] = {
            "exact_records": [
                {
                    "id": str(i),
                    "data": ("x" * (512 if variant.endswith("large") else 100))
                    if i <= (1 if variant.endswith("large") else 2)
                    else "tiny",
                }
                for i in range(1, 5)
            ],
            "expected_page_counts": [2, 2],
        }
    elif variant == "tree":
        rows = []
        for page in (0, 1):
            name = f"branch-{page}"
            rows.extend(
                [
                    {"name": name, "path": name, "parent": "", "depth": 0},
                    {
                        "name": "leaf",
                        "kind": "file",
                        "path": name + "/leaf",
                        "parent": name,
                        "depth": 1,
                    },
                ]
            )
        manifest["scenarios"]["rows"]["4"] = {"exact_records": rows, "expected_page_counts": [2, 2]}
    elif variant == "short-lexeme":
        manifest["scenarios"]["rows"]["4"] = {
            "exact_records": [{"id": str(page), "value": 1e20, "label": "é"} for page in (0, 1)],
            "expected_page_counts": [1, 1],
        }
    (root / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
    for path in (pa, pb):
        raw = tomllib.loads(path.read_text())
        sc = raw["scenarios"][0]
        sc["checks"] = []
        sc["assert"]["ordered"] = ordered
        sc["extract"] = {"adapter": adapter}
        sc["require_text_structured_equivalence"] = parity
        if adapter == "text_lines":
            sc["extract"].update(line_whitespace="preserve", ignore_blank=variant != "blank-lines")
            sc["assert"]["unique_ids"] = variant != "blank-lines"
        else:
            sc["extract"]["path"] = ["rows"]
        if flatten:
            sc["extract"]["flatten_children"] = "children"
            sc["assert"]["id_field"] = "path"
        write_config(path, raw)
    pair = prepare_pair(pa, pb)
    a = suite.execute_workload(pair.reference, allow_calls=True, omit_timing=True)
    b = suite.execute_workload(pair.candidate, allow_calls=True, omit_timing=True)
    data, verified = form_evidence(a, b, pair)
    assert verified.reference.passed and verified.candidate.passed
    return pair, json.loads(data)


def tamper(pair: PairPlan, good: dict[str, Any], changes: dict[str, int]) -> bytes:
    raw = copy.deepcopy(good)
    row = raw["candidate"]["scenarios"][0]["results"][0]
    for trial in row["trials"]:
        trial.update(changes)
    row.update(
        suite._summarize_trials([suite._Trial.model_validate(trial) for trial in row["trials"]])
    )
    raw["binding"] = binding(pair, raw["profile"], raw["reference"], raw["candidate"])
    # The ordinary Format 2 reader accepted these: v1 needs its own narrower proof bound.
    suite._validate_workload_baseline_payload(raw["candidate"])
    return canonical_bytes(raw)


@pytest.mark.parametrize(
    "case",
    [
        "structured-records",
        "per-call-minimum-tokens",
        "per-call-minimum-bytes",
        "text-lines-nonempty",
        "text-json-nonempty",
        "text-json-parity",
        "flattened-structured",
        "flattened-text",
    ],
)
def test_rebound_impossible_observations(tmp_path: Path, case: str) -> None:
    if case == "text-lines-nonempty":
        pair, good = measured(tmp_path / "inputs", "text_lines", "lines")
        changes = {"text_tokens": 0}
    elif case == "text-json-nonempty":
        pair, good = measured(tmp_path / "inputs", "text_json", "short-lexeme")
        changes = {"response_bytes": 40, "response_tokens": 2, "text_tokens": 2}
    elif case == "text-json-parity":
        pair, good = measured(tmp_path / "inputs", "text_json", parity=True)
        changes = {"structured_bytes": 4, "structured_tokens": 2}
    elif case == "flattened-structured":
        pair, good = measured(tmp_path / "inputs", variant="tree", flatten=True)
        changes = {"structured_bytes": 4, "structured_tokens": 2}
    elif case == "flattened-text":
        pair, good = measured(tmp_path / "inputs", "text_json", "tree", flatten=True)
        changes = {
            "structured_bytes": 0,
            "structured_tokens": 0,
            "response_bytes": 40,
            "response_tokens": 2,
            "text_tokens": 2,
        }
    elif case == "per-call-minimum-bytes":
        # Explicitly empty text-lines results may have zero text tokens, so use
        # a blank synthetic record and fabricate fewer than the required SDK envelope bytes/call.
        pair, good = measured(tmp_path / "inputs", "text_lines", "blank-lines")
        changes = {"response_bytes": 10, "response_tokens": 2}
    else:
        pair, good = measured(tmp_path / "inputs")
        changes = (
            {"structured_bytes": 4, "structured_tokens": 2}
            if case == "structured-records"
            else {"response_tokens": 1}
        )
    with pytest.raises(InspectionError):
        decode_evidence(tamper(pair, good, changes), pair)


@pytest.mark.parametrize(
    "adapter,variant,flatten",
    [
        ("text_lines", "lines", False),
        ("text_lines", "blank-lines", False),
        ("text_json", "short-lexeme", False),
        ("structured_json", "tree", True),
        ("text_json", "tree", True),
    ],
)
def test_real_legitimate_bound_controls(
    tmp_path: Path, adapter: str, variant: str, flatten: bool
) -> None:
    pair, good = measured(tmp_path / "inputs", adapter, variant, flatten=flatten)
    assert decode_evidence(canonical_bytes(good), pair).candidate.passed
    if variant == "blank-lines":
        row = good["candidate"]["scenarios"][0]["results"][0]
        # Two individually empty text blocks join with a newline and yield
        # a single empty-line record/page, even at 0 measured text tokens.
        assert row["text_tokens"] == 0 and row["returned_record_count"] == 2


def test_shape_impossible_but_rebound(tmp_path: Path) -> None:
    root = tmp_path / "inputs"
    pair, good = measured(root, "structured_json", "tree", flatten=True)
    manifest = json.loads((root / "manifest.json").read_bytes())
    manifest["scenarios"]["rows"]["4"]["exact_records"][1]["depth"] = 1.0
    (root / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    changed = prepare_pair(root / "A.toml", root / "B.toml")
    raw = copy.deepcopy(good)
    for key, plan in (("reference", changed.reference), ("candidate", changed.candidate)):
        side = raw[key]
        side["fixture_fingerprint"] = plan.fixture_fingerprint
        side["scenarios"][0]["assert_fingerprint"] = plan.scenarios[0].assert_fingerprint
    raw["binding"] = binding(changed, raw["profile"], raw["reference"], raw["candidate"])
    assert pair.fingerprint != changed.fingerprint
    suite._validate_workload_baseline_payload(raw["candidate"])
    with pytest.raises(InspectionError):
        decode_evidence(canonical_bytes(raw), changed)


def test_prefix_lines_source_bound_is_not_reconstructed_tag_value() -> None:
    from mcp.types import CallToolResult, TextContent

    from mcpbudget._ab_evidence import _projection_evidence
    from mcpbudget.assertions import AssertionSpec, ExtractConfig, extract_records

    config = ExtractConfig(
        adapter="text_lines",
        line_whitespace="strip",
        prefix_tags={"D ": "directory-with-long-tag-value", "F ": "file"},
        trailing_size=True,
    )
    text = "D folder  1 KB\nF filename  2 KB"
    result = CallToolResult(content=[TextContent(type="text", text=text)])
    records, errors = extract_records(result, config)
    assert not errors
    spec = AssertionSpec(exact_records=records, exact_records_mode="full")
    lower = _projection_evidence(None, config, spec, 1)
    assert lower.possible_shape and 0 < lower.minimum_text_bytes <= len(text.encode("utf-8"))


_SURROGATES: tuple[Literal["Cs"], ...] = ("Cs",)

json_values = st.recursive(
    st.none()
    | st.booleans()
    | st.integers(-(10**12), 10**12)
    | st.floats(allow_nan=False, allow_infinity=False, width=64)
    | st.text(alphabet=st.characters(exclude_categories=_SURROGATES), max_size=12),
    lambda children: (
        st.lists(children, max_size=3)
        | st.dictionaries(
            st.text(alphabet=st.characters(exclude_categories=_SURROGATES), max_size=6),
            children,
            max_size=3,
        )
    ),
    max_leaves=8,
)


@settings(max_examples=150, deadline=None)
@given(json_values, json_values, st.booleans())
def test_generated_lower_bounds_are_conservative(
    value_a: Any, value_b: Any, ascii_escape: bool
) -> None:
    from mcpbudget._ab_evidence import _projection_evidence
    from mcpbudget.assertions import AssertionSpec, ExtractConfig

    records = [{"id": "a", "value": value_a}, {"id": "b", "value": value_b}]
    spec = AssertionSpec(
        exact_records_mode="full", exact_records=records, expected_page_counts=[1, 1]
    )
    # Independent canonical structured serializer and actual textual spelling,
    # without using the candidate's bound implementation to generate expected data.
    raw = [{"rows": [r]} for r in records]
    canonical_len = sum(
        len(
            json.dumps(
                p, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
            ).encode("utf-8")
        )
        for p in raw
    )
    text_len = sum(
        len(
            json.dumps(
                p,
                ensure_ascii=ascii_escape,
                sort_keys=False,
                separators=(",", ":"),
                allow_nan=False,
            ).encode("utf-8")
        )
        for p in raw
    )
    for adapter in ("structured_json", "text_json"):
        extract = ExtractConfig.model_validate({"adapter": adapter, "path": ["rows"]})
        evidence = _projection_evidence(None, extract, spec, 2)
        assert evidence.possible_shape and evidence.minimum_structured_bytes is not None
        assert (
            evidence.minimum_structured_bytes <= canonical_len
            and evidence.minimum_text_bytes <= text_len
        )


def test_text_json_not_requiring_canonical_decimal_length() -> None:
    from mcpbudget._ab_evidence import _projection_evidence
    from mcpbudget.assertions import AssertionSpec, ExtractConfig

    text = '[{"id":"a","v":1e20}]'
    records = json.loads(text)
    spec = AssertionSpec(exact_records_mode="full", exact_records=records)
    bounds = _projection_evidence(None, ExtractConfig(adapter="text_json"), spec, 1)
    assert bounds.minimum_structured_bytes is not None
    assert bounds.minimum_structured_bytes > len(text.encode("utf-8"))
    assert bounds.minimum_text_bytes <= len(text.encode("utf-8"))


@pytest.mark.parametrize(
    "adapter,variant",
    [("structured_json", "structured-only-large"), ("text_json", "text-only-large")],
)
def test_aggregate_can_hide_impossible_historical_per_call_limit(
    tmp_path: Path, adapter: str, variant: str
) -> None:
    pair, good = measured(tmp_path / "inputs", adapter=adapter, variant=variant)
    side = good["candidate"]
    row = side["scenarios"][0]["results"][0]
    cap = (row["response_bytes"] + 1) // 2
    spec = pair.candidate.scenarios[0].size_plans[0].assertions
    assert (
        spec.exact_records is not None
        and max(len(canonical_bytes(r)) for r in spec.exact_records) > cap
    )
    assert row["response_bytes"] <= 2 * cap
    # The current operational plan may differ from the historical recorded limit;
    # the latter cannot be smaller than one necessarily observed complete record.
    side["max_response_bytes"] = cap
    good["binding"] = binding(pair, good["profile"], good["reference"], side)
    suite._validate_workload_baseline_payload(side)
    with pytest.raises(InspectionError):
        decode_evidence(canonical_bytes(good), pair)


def test_disjoint_serialized_fields_cannot_fit_separately_only(tmp_path: Path) -> None:
    pair, good = measured(tmp_path / "inputs", "text_json", parity=True)
    row = good["candidate"]["scenarios"][0]["results"][0]
    # Old format 2 compares structured bytes + text *tokens*, not text bytes.
    # A full text projection with parity requires a nontrivial minimum of both
    # disjoint serialized fields (never add channel TOKEN counts).
    forged = row["structured_bytes"] + row["text_tokens"] + 1
    assert forged < row["response_bytes"]
    with pytest.raises(InspectionError):
        decode_evidence(tamper(pair, good, {"response_bytes": forged, "response_tokens": 2}), pair)


def test_current_smaller_limit_does_not_rewrite_recorded_measurement(tmp_path: Path) -> None:
    import tomllib

    root = tmp_path / "inputs"
    pair, good = measured(root, variant="structured-only-large")
    for role in ("A", "B"):
        f = root / (role + ".toml")
        cfg = tomllib.loads(f.read_text())
        cfg["workload"]["max_response_bytes"] = 1
        write_config(f, cfg)
    changed = prepare_pair(root / "A.toml", root / "B.toml")
    assert changed.fingerprint == pair.fingerprint
    assert decode_evidence(canonical_bytes(good), changed).candidate.passed


def test_overlapping_full_projections_are_not_added(tmp_path: Path) -> None:
    import tomllib

    root = tmp_path / "inputs"
    pa, pb = prepare(root, "compact", "compact", repetitions=1)
    for path in (pa, pb):
        cfg = tomllib.loads(path.read_text())
        sc = cfg["scenarios"][0]
        sc["checks"].append(
            {
                "name": "same_primary_records",
                "extract": copy.deepcopy(sc["extract"]),
                "assert": copy.deepcopy(sc["assert"]),
            }
        )
        write_config(path, cfg)
    pair = prepare_pair(pa, pb)
    a = suite.execute_workload(pair.reference, allow_calls=True, omit_timing=True)
    b = suite.execute_workload(pair.candidate, allow_calls=True, omit_timing=True)
    raw, verified = form_evidence(a, b, pair)
    assert verified.candidate.passed and decode_evidence(raw, pair).candidate.passed


def test_ordered_page_segment_can_exceed_historical_per_call_cap(tmp_path: Path) -> None:
    pair, good = measured(tmp_path / "inputs", variant="structured-only-uneven")
    side = good["candidate"]
    row = side["scenarios"][0]["results"][0]
    cap = (row["response_bytes"] + 1) // 2
    spec = pair.candidate.scenarios[0].size_plans[0].assertions
    assert spec.exact_records is not None
    sizes = [len(canonical_bytes(r)) for r in spec.exact_records]
    assert max(sizes) + 16 <= cap < sum(sizes[:2]) + 2
    assert row["response_bytes"] <= 2 * cap
    side["max_response_bytes"] = cap
    good["binding"] = binding(pair, good["profile"], good["reference"], side)
    suite._validate_workload_baseline_payload(side)
    with pytest.raises(InspectionError):
        decode_evidence(canonical_bytes(good), pair)


def test_unordered_page_membership_is_not_assumed(tmp_path: Path) -> None:
    pair, good = measured(tmp_path / "inputs", variant="structured-only-balanced", ordered=False)
    side = good["candidate"]
    row = side["scenarios"][0]["results"][0]
    cap = (row["response_bytes"] + 1) // 2
    # The balanced peer placed one large and one tiny record on each page,
    # unlike the unordered manifest's literal storage order. Both pages are
    # equal size; tightening the recorded limit to that actual page size is valid.
    side["max_response_bytes"] = cap
    good["binding"] = binding(pair, good["profile"], good["reference"], side)
    assert decode_evidence(canonical_bytes(good), pair).candidate.passed
