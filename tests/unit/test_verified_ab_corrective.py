"""Independent observed-bound regressions for IA-AB-01, 02 and 03."""

from __future__ import annotations

import copy
import json
import tomllib
from pathlib import Path
from typing import Any, Literal

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from markdown_it import MarkdownIt
from mcp.types import CallToolResult

from examples.verified_ab import manifest, prepare, write_config
from mcpbudget import suite
from mcpbudget._ab_decision import build_report
from mcpbudget._ab_evidence import binding, canonical_bytes, decode_evidence, form_evidence
from mcpbudget._ab_plan import PairPlan, prepare_pair
from mcpbudget._ab_render import render
from mcpbudget.models import InspectionError


def measure_pair(
    root: Path, a: str, b: str, encoding: str = "o200k_base", **kwargs: Any
) -> tuple[PairPlan, dict[str, Any]]:
    pa, pb = prepare(root, a, b, **kwargs)
    for path in (pa, pb):
        config = tomllib.loads(path.read_text())
        config["tokenizer"]["encoding"] = encoding
        write_config(path, config)
    pair = prepare_pair(pa, pb)
    reference = suite.execute_workload(pair.reference, allow_calls=True, omit_timing=True)
    candidate = suite.execute_workload(pair.candidate, allow_calls=True, omit_timing=True)
    raw, verified = form_evidence(reference, candidate, pair)
    assert verified.reference.passed and verified.candidate.passed
    return pair, json.loads(raw)


@pytest.fixture(scope="module", params=["o200k_base", "cl100k_base"])
def noisy_pair(
    tmp_path_factory: pytest.TempPathFactory, request: pytest.FixtureRequest
) -> tuple[PairPlan, dict[str, Any]]:
    return measure_pair(
        tmp_path_factory.mktemp("corrective-noisy") / "inputs",
        "noisy",
        "noisy",
        request.param,
        empty_secondary=True,
    )


@pytest.fixture(scope="module")
def compact_pair(tmp_path_factory: pytest.TempPathFactory) -> tuple[PairPlan, dict[str, Any]]:
    return measure_pair(
        tmp_path_factory.mktemp("corrective-compact") / "inputs",
        "compact",
        "compact",
        repetitions=1,
        empty_secondary=True,
    )


def mutate_trial(
    pair: PairPlan, good: dict[str, Any], role: str, index: int, changes: dict[str, int]
) -> bytes:
    data = copy.deepcopy(good)
    row = data[role]["scenarios"][0]["results"][0]
    row["trials"][index].update(changes)
    row.update(suite._summarize_trials([suite._Trial.model_validate(v) for v in row["trials"]]))
    data["binding"] = binding(pair, data["profile"], data["reference"], data["candidate"])
    # These are genuine A/B-specific counterexamples: the existing ordinary
    # Format 2 reader accepts the coherent observation even after re-binding.
    suite._validate_workload_baseline_payload(data[role])
    return canonical_bytes(data)


@pytest.mark.parametrize("role", ["reference", "candidate"])
@pytest.mark.parametrize("channel", ["response", "structured"])
def test_IA01_only_nonmedian_trial_violates_token_byte_floor(
    noisy_pair: tuple[PairPlan, dict[str, Any]], role: str, channel: str
) -> None:
    pair, good = noisy_pair
    row = good[role]["scenarios"][0]["results"][0]
    last = row["trials"][2]
    assert last["content_group"] != row["trials"][0]["content_group"]
    floor = (last[channel + "_bytes"] + 127) // 128
    assert floor > 3
    # Boundary within the deliberately conservative certificate is admissible;
    # the validator is not trying to reconstruct missing original tokens.
    decode_evidence(mutate_trial(pair, good, role, 2, {channel + "_tokens": floor}), pair)
    with pytest.raises(InspectionError):
        decode_evidence(mutate_trial(pair, good, role, 2, {channel + "_tokens": floor - 1}), pair)


def test_IA01_exact_multiple_and_one_byte_over(
    compact_pair: tuple[PairPlan, dict[str, Any]],
) -> None:
    pair, good = compact_pair
    trial = good["candidate"]["scenarios"][0]["results"][0]["trials"][0]
    assert trial["response_bytes"] < 2560
    equal = mutate_trial(
        pair, good, "candidate", 0, {"response_tokens": 20, "response_bytes": 2560}
    )
    decode_evidence(equal, pair)
    with pytest.raises(InspectionError):
        decode_evidence(
            mutate_trial(
                pair, good, "candidate", 0, {"response_tokens": 20, "response_bytes": 2561}
            ),
            pair,
        )


def canonical_fixture_minimum() -> int:
    items = manifest()["scenarios"]
    result = 0
    for page in (0, 1):
        payload = {}
        for name, sizes in items.items():
            spec = sizes["4"]
            offset = sum(spec["expected_page_counts"][:page])
            size = spec["expected_page_counts"][page]
            payload[name] = spec["exact_records"][offset : offset + size]
        result += len(
            json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
        )
    return result


def test_IA02_disjoint_paths_include_all_required_keys(
    compact_pair: tuple[PairPlan, dict[str, Any]],
) -> None:
    pair, good = compact_pair
    trial = good["candidate"]["scenarios"][0]["results"][0]["trials"][0]
    minimum = canonical_fixture_minimum()
    assert minimum == trial["structured_bytes"]
    with pytest.raises(InspectionError):
        decode_evidence(
            mutate_trial(pair, good, "candidate", 0, {"structured_bytes": minimum - 1}), pair
        )


def test_IA02_both_disjoint_serialized_channels(
    compact_pair: tuple[PairPlan, dict[str, Any]],
) -> None:
    pair, good = compact_pair
    trial = good["candidate"]["scenarios"][0]["results"][0]["trials"][0]
    minimum = canonical_fixture_minimum()
    # All expected leaf values here are ASCII keys/strings, one-digit integers
    # and true. Their minimum text spelling equals canonical structured JSON.
    envelope = len(b'{"content":[]}') * 2
    impossible = trial["structured_bytes"] + minimum + envelope - 1
    assert trial["structured_bytes"] + trial["text_tokens"] < impossible < trial["response_bytes"]
    with pytest.raises(InspectionError):
        decode_evidence(
            mutate_trial(pair, good, "candidate", 0, {"response_bytes": impossible}), pair
        )


def parsed_data_rows(markdown: str) -> tuple[int, list[str]]:
    tokens = MarkdownIt("commonmark").enable("table").parse(markdown)
    count = 0
    table = False
    body = False
    after = False
    after_text = []
    for token in tokens:
        if token.type == "table_open":
            table = True
        elif token.type == "tbody_open":
            body = True
        elif token.type == "tr_open" and table and body:
            count += 1
        elif token.type == "tbody_close":
            body = False
        elif token.type == "table_close":
            table = False
            after = True
        elif token.type == "inline" and after:
            after_text.append(token.content)
    return count, after_text


def test_IA03_single_row_markdown_table(compact_pair: tuple[PairPlan, dict[str, Any]]) -> None:
    pair, raw = compact_pair
    report, rc = build_report(
        pair, decode_evidence(canonical_bytes(raw), pair), require_reduction=False
    )
    assert rc == 0
    n, after = parsed_data_rows(render(report, markdown=True))
    assert n == len(report.rows) == 1 and any("provider usage" in text for text in after)


def test_IA03_mixed_four_row_markdown_table(tmp_path: Path) -> None:
    pair, raw = measure_pair(
        tmp_path / "inputs",
        "mixed-a",
        "mixed-b",
        sizes=(4, 6),
        groups=("primary", "other"),
        repetitions=1,
    )
    report, rc = build_report(
        pair, decode_evidence(canonical_bytes(raw), pair), require_reduction=False
    )
    assert rc == 1 and report.outcome == "mixed"
    n, after = parsed_data_rows(render(report, markdown=True))
    assert n == len(report.rows) == 4 and any("Current B policy" in text for text in after)


@pytest.mark.parametrize("encoding,entries", [("o200k_base", 199998), ("cl100k_base", 100256)])
def test_IA01_independent_vocabulary_token_ceiling(encoding: str, entries: int) -> None:
    import tiktoken

    from mcpbudget._ab_profile import expected_profile, max_ordinary_token_bytes

    observed = tiktoken.get_encoding(encoding).token_byte_values()
    profile = expected_profile(encoding, "2026-07-28")
    assert len(observed) == entries
    assert max(map(len, observed)) == max_ordinary_token_bytes(profile) == 128
    with pytest.raises(InspectionError):
        max_ordinary_token_bytes(profile.model_copy(update={"tiktoken_version": "0.14.99"}))


def test_IA02_trie_ancestor_overlap_and_duplicate_paths() -> None:
    from mcpbudget._ab_bounds import ByteBound, path_bound

    # For potentially overlapping views the parent contributes its maximum,
    # not a second copy of the bytes of a nested child. This is a conservative
    # mathematical test; successful ancestor/descendant array extracts on the
    # same dictionary path need not be jointly satisfiable in the real engine.
    parent = ByteBound(120, (60, 60), 60)
    child = ByteBound(30, (10, 20), 20)
    both = path_bound([(["p"], parent), (["p", "x"], child), (["p"], parent)])
    single = path_bound([(["p"], parent)])
    assert both == single and both.total == 132


def _nested_pair(root: Path) -> tuple[PairPlan, dict[str, Any], list[dict[str, Any]]]:
    """Use a real generic SDK peer with a nested, nonuniform page fixture."""
    import shutil
    import sys

    pa, pb = prepare(root, "compact", "compact", repetitions=1, empty_secondary=True)
    pages = [
        {
            "group": {
                "rows": [{"id": "r0", "blob": "x" * 320}],
                "audit": [{"id": "a0", "blob": "y" * 200}],
                "empty": [],
            }
        },
        {
            "group": {
                "rows": [{"id": "r1", "blob": "z"}],
                "audit": [{"id": "a1", "blob": "w"}],
                "empty": [],
            }
        },
    ]
    fixture = {str(i): [page] for i, page in enumerate(pages)}
    (root / "fixture.json").write_text(json.dumps(fixture), encoding="utf-8")
    server = Path(__file__).parents[1] / "fixtures" / "phase523_server.py"
    shutil.copyfile(server, root / "peer.py")
    exact = {
        name: {
            "4": {
                "exact_records": [v for page in pages for v in page["group"][name]],
                "expected_page_counts": [len(page["group"][name]) for page in pages],
            }
        }
        for name in ("rows", "audit", "empty")
    }
    (root / "manifest.json").write_text(json.dumps({"scenarios": exact}), encoding="utf-8")
    for role, path in (("A", pa), ("B", pb)):
        cfg = tomllib.loads(path.read_text())
        cfg["server"]["command"] = sys.executable
        cfg["server"]["args"] = [
            str(root / "peer.py"),
            "--fixture",
            str(root / "fixture.json"),
            "--trace",
            str(root / (role + ".trace")),
        ]
        sc = cfg["scenarios"][0]
        sc["arguments"] = {}
        sc["extract"]["path"] = ["group", "rows"]
        for check in sc["checks"]:
            check["extract"]["path"].insert(0, "group")
        sc["checks"].append(
            {
                "name": "duplicate-view",
                "extract": copy.deepcopy(sc["extract"]),
                "assert": copy.deepcopy(sc["assert"]),
            }
        )
        write_config(path, cfg)
    pair = prepare_pair(pa, pb)
    a = suite.execute_workload(pair.reference, allow_calls=True, omit_timing=True)
    b = suite.execute_workload(pair.candidate, allow_calls=True, omit_timing=True)
    raw, verified = form_evidence(a, b, pair)
    assert verified.reference.passed and verified.candidate.passed
    return pair, json.loads(raw), pages


def test_IA02_shared_prefix_empty_and_repeated_checks_live(tmp_path: Path) -> None:
    pair, good, pages = _nested_pair(tmp_path / "inputs")
    row = good["candidate"]["scenarios"][0]["results"][0]
    actual = sum(
        len(json.dumps(p, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode())
        for p in pages
    )
    assert row["structured_bytes"] == actual
    assert decode_evidence(canonical_bytes(good), pair).candidate.passed
    with pytest.raises(InspectionError):
        decode_evidence(
            mutate_trial(pair, good, "candidate", 0, {"structured_bytes": actual - 1}), pair
        )
    # Each separate structured/text lower bound would fit, but the huge page
    # must contain BOTH disjoint SDK fields. The aggregate cap alone hides it.
    cap = (row["response_bytes"] + 1) // 2
    largest_json = max(
        len(json.dumps(p, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode())
        for p in pages
    )
    assert largest_json + 14 < cap < 2 * largest_json + 14
    good["candidate"]["max_response_bytes"] = cap
    good["binding"] = binding(pair, good["profile"], good["reference"], good["candidate"])
    suite._validate_workload_baseline_payload(good["candidate"])
    with pytest.raises(InspectionError):
        decode_evidence(canonical_bytes(good), pair)


# This property oracle constructs actual complete SDK objects independently of
# the bound code. Records extracted from the same legitimate output establish
# the intended full contract; no server or tokenization is simulated here.

_SURROGATES: tuple[Literal["Cs"], ...] = ("Cs",)

_values = st.recursive(
    st.none()
    | st.booleans()
    | st.integers(-(10**12), 10**12)
    | st.floats(allow_nan=False, allow_infinity=False, width=64)
    | st.text(alphabet=st.characters(exclude_categories=_SURROGATES), max_size=10),
    lambda children: (
        st.lists(children, max_size=3)
        | st.dictionaries(st.sampled_from(["a", "é", 'x"', "_meta"]), children, max_size=3)
    ),
    max_leaves=8,
)


@settings(max_examples=200, deadline=None)
@given(
    st.lists(st.lists(_values, max_size=4), min_size=1, max_size=4),
    st.booleans(),
    st.booleans(),
    st.sampled_from(["g", "é", 'qu"ote', "层"]),
)
def test_IA02_constructed_sdk_joint_bounds_never_overcount(
    records_by_page: list[list[Any]], ordered: bool, ascii_escape: bool, key: str
) -> None:
    from mcpbudget._ab_bounds import disjoint, path_bound
    from mcpbudget._ab_evidence import _projection_evidence
    from mcpbudget.assertions import AssertionSpec, ExtractConfig, extract_records

    docs = [
        {
            key: {
                "rows": [{"id": f"{i}.{j}", "value": v} for j, v in enumerate(values)],
                "audit": [{"id": f"a{i}", "active": True}],
                "empty": [],
            },
            "other": [{"name": f"folder{i}", "children": [{"name": "c", "v": 'é"\n'}]}],
        }
        for i, values in enumerate(records_by_page)
    ]
    payloads = [
        CallToolResult.model_validate(
            {
                "content": [
                    {"type": "text", "text": line}
                    for line in json.dumps(
                        doc, ensure_ascii=ascii_escape, sort_keys=False, indent=2, allow_nan=False
                    ).split("\n")
                ],
                "structuredContent": doc,
            }
        )
        for doc in docs
    ]
    structured_paths = []
    text_paths = []
    for path in ([key, "rows"], [key, "audit"], [key, "empty"], ["other"]):
        tree = path == ["other"]
        opt = {"flatten_children": "children"} if tree else {}
        for adapter in ("structured_json", "text_json"):
            config = ExtractConfig.model_validate({"adapter": adapter, "path": path, **opt})
            batches = []
            for result in payloads:
                rows, errors = extract_records(result, config)
                assert not errors
                batches.append(rows)
            records = [row for batch in batches for row in batch]
            if not ordered:
                records.reverse()
            spec = AssertionSpec(
                exact_records_mode="full",
                exact_records=records,
                expected_page_counts=[len(b) for b in batches],
                ordered=ordered,
                id_field="path" if tree else "id",
            )
            projection = _projection_evidence(None, config, spec, len(payloads))
            assert projection.possible_shape and projection.structured_bound is not None
            if adapter == "structured_json":
                structured_paths.extend([(path, projection.structured_bound)] * 2)
            else:
                text_paths.append((path, projection.text_bound))
    structured = path_bound(structured_paths)
    text = path_bound(text_paths)
    sdk_structured = [
        len(
            json.dumps(
                doc, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False
            ).encode()
        )
        for doc in docs
    ]
    sdk_text = [
        sum(len(block.text.encode()) for block in result.content if block.type == "text")
        for result in payloads
    ]
    sdk_total = [
        len(
            json.dumps(
                result.model_dump(mode="json", by_alias=True, exclude_unset=True),
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
                allow_nan=False,
            ).encode()
        )
        for result in payloads
    ]
    for bound, observed in (
        (structured, sdk_structured),
        (text, sdk_text),
        (disjoint((structured, text)), sdk_total),
    ):
        assert bound.total <= sum(observed)
        assert all(want <= have for want, have in zip(bound.pages, observed, strict=True))
        assert bound.largest <= max(observed)


@pytest.mark.parametrize(
    "a,b,groups,repetitions,unlimited,expected_rc,outcome,marker",
    [
        ("default", "compact", ("primary",), 1, True, 0, "reduced", "Current B policy"),
        ("swap", "aux", ("primary",), 1, False, 1, "invalid", "A primary"),
        ("default", "noisy", ("primary",), 3, False, 0, "inconclusive", "token range"),
        ("compact", "default", ("primary",), 1, False, 1, "increased", "B policy"),
        (
            "default",
            "compact",
            tuple(f"group{i}" for i in range(6)),
            1,
            False,
            0,
            "reduced",
            "provider usage",
        ),
    ],
)
def test_IA03_markdown_live_replay_all_rows_and_diagnostics(
    tmp_path: Path,
    a: str,
    b: str,
    groups: tuple[str, ...],
    repetitions: int,
    unlimited: bool,
    expected_rc: int,
    outcome: str,
    marker: str,
) -> None:
    import os
    import subprocess
    import sys

    root = tmp_path / "inputs"
    pa, pb = prepare(root, a, b, groups=groups, sizes=(4, 6), repetitions=repetitions)
    if unlimited:
        for path in (pa, pb):
            config = tomllib.loads(path.read_text())
            config["budgets"] = {}
            write_config(path, config)
    exe = Path(sys.executable).with_name("mcpbudget.exe" if os.name == "nt" else "mcpbudget")
    base = ["--reference-config", "A.toml", "--candidate-config", "B.toml", "--json"]
    cli = [str(exe), "workload", "ab"]
    live = subprocess.run(
        [
            *cli,
            "run",
            *base,
            "--allow-calls",
            "--save-evidence",
            "pair.json",
            "--markdown",
            "live.md",
        ],
        cwd=root,
        capture_output=True,
        timeout=100,
        check=False,
    )
    assert live.returncode == expected_rc and not live.stderr
    trace_before = [(root / f"{r}.trace").read_bytes() for r in "AB"]
    replay = subprocess.run(
        [*cli, "check", *base, "--evidence", "pair.json", "--markdown", "replay.md"],
        cwd=root,
        capture_output=True,
        timeout=100,
        check=False,
        env=dict(os.environ, PATH="/nonexistent", TIKTOKEN_CACHE_DIR=str(root / "absent-cache")),
    )
    assert replay.returncode == expected_rc and replay.stdout == live.stdout and not replay.stderr
    assert trace_before == [(root / f"{r}.trace").read_bytes() for r in "AB"]
    md = (root / "live.md").read_text()
    assert (root / "replay.md").read_text() == md
    doc = json.loads(live.stdout)
    n, after = parsed_data_rows(md)
    assert doc["outcome"] == outcome and n == len(doc["rows"]) == len(groups) * 2
    assert any(marker in text for text in after) and any("provider usage" in text for text in after)
    if outcome == "invalid":
        assert not doc["reference_correct"] and not doc["candidate_correct"]
        assert any("B secondary" in text for text in after)


def test_IA01_call_count_floor_even_when_byte_bound_is_smaller(tmp_path: Path) -> None:
    root = tmp_path / "inputs"
    pa, pb = prepare(root, "blank-lines", "blank-lines", repetitions=1)
    empty_records = [{"line": "", "id": ""}, {"line": "", "id": ""}]
    (root / "manifest.json").write_text(
        json.dumps(
            {
                "scenarios": {
                    "rows": {"4": {"exact_records": empty_records, "expected_page_counts": [1, 1]}}
                }
            }
        )
    )
    for path in (pa, pb):
        config = tomllib.loads(path.read_text())
        sc = config["scenarios"][0]
        sc["checks"] = []
        sc["extract"] = {
            "adapter": "text_lines",
            "line_whitespace": "preserve",
            "ignore_blank": False,
        }
        sc["assert"]["unique_ids"] = False
        sc["require_text_structured_equivalence"] = False
        write_config(path, config)
    pair = prepare_pair(pa, pb)
    a = suite.execute_workload(pair.reference, allow_calls=True, omit_timing=True)
    b = suite.execute_workload(pair.candidate, allow_calls=True, omit_timing=True)
    raw, observed = form_evidence(a, b, pair)
    assert observed.candidate.passed
    good = json.loads(raw)
    row = good["candidate"]["scenarios"][0]["results"][0]
    assert row["text_tokens"] == 0
    with pytest.raises(InspectionError):
        # 28 bytes fits in one ordinary token by the coarse vocabulary ceiling,
        # but there are two separately serialized complete SDK results.
        decode_evidence(
            mutate_trial(pair, good, "candidate", 0, {"response_tokens": 1, "response_bytes": 28}),
            pair,
        )


@pytest.mark.parametrize("encoding", ["o200k_base", "cl100k_base"])
def test_IA01_real_single_call_control(tmp_path: Path, encoding: str) -> None:
    root = tmp_path / "inputs"
    pa, pb = prepare(root, "default", "compact", repetitions=1, empty_secondary=True)
    data = manifest()
    for variants in data["scenarios"].values():
        entry = variants["4"]
        count = entry["expected_page_counts"][0]
        entry["expected_page_counts"] = [count]
        entry["exact_records"] = entry["exact_records"][:count]
    (root / "manifest.json").write_text(json.dumps(data))
    for path in (pa, pb):
        config = tomllib.loads(path.read_text())
        config["tokenizer"]["encoding"] = encoding
        del config["scenarios"][0]["pages"]
        write_config(path, config)
    pair = prepare_pair(pa, pb)
    a = suite.execute_workload(pair.reference, allow_calls=True, omit_timing=True)
    b = suite.execute_workload(pair.candidate, allow_calls=True, omit_timing=True)
    raw, observed = form_evidence(a, b, pair)
    assert observed.reference.passed and observed.candidate.passed
    assert pair.total_calls == 2 and decode_evidence(raw, pair).candidate.passed
    for role in "AB":
        assert len((root / (role + ".trace")).read_text().splitlines()) == 1
