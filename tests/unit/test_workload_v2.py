"""Recovery regressions. Legacy JSON is byte-for-byte from the independent bool case."""

import json
from pathlib import Path
from typing import Any

import pytest
from mcp.types import CallToolResult, TextContent

from mcpbudget import assertions as a
from mcpbudget import suite as s
from mcpbudget._io import check_distinct_paths
from mcpbudget.models import InspectionError

CONFIG = """
version=1
[server]
transport="stdio"
command="unused"
[workload]
allowed_tools=["foo"]
fixture_id="experiment"
fixture_manifest="manifest.json"
warmup_runs=0
repetitions=1
[[scenarios]]
name="items"
tool="foo"
sizes=[1]
arguments={query="DEMO_ONLY"}
[scenarios.extract]
adapter="text_json"
[scenarios.assert]
manifest_key="case"
"""
FIXTURES = Path(__file__).parents[1] / "fixtures"


@pytest.mark.parametrize("name", ["old-raw", "rc", "h-raw", "f-raw"])
def test_authentic_v1(name: str) -> None:
    with pytest.raises(InspectionError, match="benchmark_version"):
        s.read_workload_baseline(FIXTURES / "legacy" / f"{name}.json")


def plan(tmp_path: Path, entry: dict[str, Any], config: str = CONFIG) -> s.WorkloadExecutionPlan:
    path = tmp_path / "workload.toml"
    path.write_text(config)
    (tmp_path / "manifest.json").write_text(json.dumps({"scenarios": {"case": {"1": entry}}}))
    return s.build_workload_plan(*s.load_suite_config(path))


@pytest.mark.parametrize(
    "entry,inline",
    [
        ({"expected_count": 0}, "count_equals_size=true"),
        ({"expected_count": 0}, "expected_count=1"),
        ({"expected_ids": None}, ""),
        ({"expected_ids": ["a", "a"]}, ""),
        ({"expected_ids": ["a"]}, 'expected_total_ids=["b"]'),
        ({"exact_records": [{"id": "a", "v": True}]}, "expected_values={v=1}"),
        ({"exact_records": [{"id": "a"}]}, 'expected_ids=["b"]'),
        ({"expected_total_ids": ["a", "b"]}, "expected_count=1"),
    ],
)
def test_contract_conflict(tmp_path: Path, entry: dict[str, Any], inline: str) -> None:
    with pytest.raises(InspectionError):
        plan(tmp_path, entry, CONFIG + inline)


@pytest.mark.parametrize("tags", [{"A": "bad", "AB ": "ok"}, {"AB ": "ok", "A": "bad"}, {"": "ok"}])
def test_ambiguous_tags(tags: dict[str, str]) -> None:
    with pytest.raises(ValueError):
        a.ExtractConfig(adapter="text_lines", prefix_tags=tags)


@pytest.mark.parametrize("bad", ["nan", "1979-05-27"])
def test_invalid_arguments(tmp_path: Path, bad: str) -> None:
    with pytest.raises(InspectionError):
        plan(tmp_path, {"expected_count": 1}, CONFIG.replace('"DEMO_ONLY"', bad))


def test_new_output_alias(tmp_path: Path) -> None:
    with pytest.raises(InspectionError):
        check_distinct_paths(tmp_path / "report", [tmp_path / "REPORT"], "csv")


def test_overflow_in_extra_field() -> None:
    response = CallToolResult(content=[TextContent(type="text", text='[{"id":"x","extra":1e400}]')])
    assert a.extract_records(response, a.ExtractConfig(adapter="text_json"))[1]


def test_undefined_cost_is_not_within_a_cap() -> None:
    assert s._evaluate_absolute_budgets(15, None, s.WorkloadBudget(max_tokens_per_useful_result=1))


def test_semantic_identity(tmp_path: Path) -> None:
    entry = {
        "expected_count": 1,
        "exact_records": [{"id": "a", "data": {"x": 1, "y": [True, 0.0]}}],
    }
    implicit = plan(tmp_path, entry)

    def identity(cfg: str) -> tuple[str, str, str]:
        sc = plan(tmp_path, entry, cfg).scenarios[0]
        return sc.assert_fingerprint, sc.extract_fingerprint, sc.size_plans[0].canonical_arguments

    assert identity(CONFIG) == identity(CONFIG + "unique_ids=true\nordered=true\n")
    reordered = {
        "exact_records": [{"data": {"y": [True, 0.0], "x": 1}, "id": "a"}],
        "expected_count": 1,
    }
    assert implicit == plan(tmp_path, reordered)
    reordered["exact_records"] = [{"data": {"y": [0.0, True], "x": 1}, "id": "a"}]
    changed = plan(tmp_path, reordered)
    assert implicit.fixture_fingerprint != changed.fixture_fingerprint
    assert implicit.scenarios[0].assert_fingerprint != changed.scenarios[0].assert_fingerprint
    page = CONFIG.replace("arguments=", "pages=[{x=1},{x=2}]\narguments=")
    assert identity(page) != identity(page.replace("{x=1},{x=2}", "{x=2},{x=1}"))
    nested = page.replace('query="DEMO_ONLY"', "q={v=1,b=true}")
    assert identity(nested) == identity(nested.replace("v=1,b=true", "b=true,v=1"))
    assert identity(nested) != identity(nested.replace("v=1", "v=1.0"))
    child = (
        '\n[[scenarios.checks]]\nname="child"\n'
        'extract={adapter="text_json"}\nassert={manifest_key="case"}\n'
    )
    assert identity(CONFIG + child) != identity(CONFIG)
    assert identity(CONFIG + child) != identity(
        CONFIG + child.replace('adapter="text_json"', 'adapter="structured_json"')
    )
    assert identity(CONFIG + child) != identity(
        CONFIG + child.replace('manifest_key="case"', "expected_count=1")
    )
    with pytest.raises(InspectionError):
        identity(CONFIG + child.replace("manifest_key=", "expected_count=2,manifest_key="))
    assert identity(CONFIG) != identity(
        CONFIG.replace("arguments=", "require_text_structured_equivalence=true\narguments=")
    )


def test_prefix_mapping_permutations(tmp_path: Path) -> None:
    cfg = CONFIG.replace(
        'adapter="text_json"', 'adapter="text_lines"\nprefix_tags={A="first",B="last"}'
    )
    other = cfg.replace('A="first",B="last"', 'B="last",A="first"')
    first, second = [plan(tmp_path, {"expected_count": 1}, c).scenarios[0] for c in (cfg, other)]
    assert first.extract_fingerprint == second.extract_fingerprint
    response = CallToolResult(content=[TextContent(type="text", text="A item")])
    assert a.extract_records(response, first.extract) == a.extract_records(response, second.extract)
    with pytest.raises(InspectionError):
        plan(
            tmp_path,
            {"expected_count": 1},
            cfg.replace("prefix_tags=", 'ignore_prefixes=["AB"]\nprefix_tags='),
        )


def test_decoded_numeric_contract(tmp_path: Path) -> None:
    def fingerprint(number: str) -> str:
        return (
            plan(tmp_path, {"exact_records": [{"v": json.loads(number)}]})
            .scenarios[0]
            .assert_fingerprint
        )

    assert fingerprint("1.0") == fingerprint("1.00000000000000001")
    assert (
        len(
            {
                fingerprint(v)
                for v in ("1", "1.0", "true", "0.0", "-0.0", "9007199254740993", "9007199254740992")
            }
        )
        == 7
    )
    assert fingerprint("0") == fingerprint("-0")
    for literal, equal in [
        ("1.00000000000000001", True),
        ("1.0000000000000002", False),
        ("1", False),
        ("true", False),
    ]:
        response = CallToolResult.model_validate(
            {
                "content": [{"type": "text", "text": '{"v":' + literal + "}"}],
                "structuredContent": {"v": 1.0},
            }
        )
        assert (not a.check_text_structured_json_equivalence(response)) == equal


def test_v2_matrix_and_invariants(
    tmp_path: Path, unaffected_filesystem_v2: tuple[Path, Path]
) -> None:
    cfg, fresh = unaffected_filesystem_v2
    active = s.build_workload_plan(*s.load_suite_config(cfg))
    files = [*sorted((FIXTURES / "legacy").glob("*.json")), fresh]
    assert len(files) == 5

    def check(left: Path, right: Path) -> bool:
        before = s.read_workload_baseline(left)
        s.ensure_artifact_matches_plan(before, active, label="baseline")
        return bool(
            s.compare_workloads(
                before, s.read_workload_baseline(right), plan=active, enforce_budgets=True
            )["passed"]
        )

    for left in files:
        for right in files:
            if left == right == fresh:
                assert check(left, right)
            else:
                with pytest.raises(InspectionError, match="benchmark_version"):
                    check(left, right)

    valid = s.read_workload_baseline(fresh)
    assert s.compare_workloads(valid, valid)["passed"] is None
    with pytest.raises(InspectionError):
        s.compare_workloads(valid, valid, enforce_budgets=True)
    bad = tmp_path / "bad.json"
    for version in [None, True, 2.0, 3, "2"]:
        data = valid.to_payload()
        if version is None:
            del data["benchmark_version"]
        else:
            data["benchmark_version"] = version
        bad.write_text(json.dumps(data))
        with pytest.raises(InspectionError):
            check(fresh, bad)
    for count in (0, 2):
        data = valid.to_payload()
        row = data["scenarios"][0]["results"][0]
        for trial in row["trials"]:
            trial.update(returned_record_count=count, valid_record_count=count)
        row.update(
            returned_record_count=count,
            valid_record_count=count,
            tokens_per_useful_result=round(row["response_tokens"] / count, 2) if count else None,
        )
        bad.write_text(json.dumps(data))
        # Internally coherent, impossible for the plan. Fail on either side.
        s.read_workload_baseline(bad)
        for pair in [(fresh, bad), (bad, fresh)]:
            with pytest.raises(InspectionError, match="required record count"):
                check(*pair)


def test_trial_summary_and_timing() -> None:
    data = json.loads((FIXTURES / "filesystem-v2.json").read_text())
    row = data["scenarios"][0]["results"][0]
    sample = row["trials"][0]
    trials = [
        s._Trial.model_validate(
            {
                **sample,
                "content_group": i,
                "response_tokens": n,
                "returned_record_count": k,
                "valid_record_count": k,
            }
        )
        for i, (n, k) in enumerate([(12, 5), (10, 1), (13, 3)])
    ]
    summary = s._summarize_trials(trials)
    assert summary["returned_record_count"] == 3 and summary["valid_record_count"] == 1
    assert summary["response_tokens"] == 12
    assert s._summarize_trials(trials[:2])["response_tokens"] == 10
    for changes in [
        {"tokens_per_useful_result": row["tokens_per_useful_result"] + 0.01},
        {"response_tokens_min": 0},
        {"trials": []},
        {"trials": row["trials"][:-1]},
        {"size_stable_across_trials": False},
        {"sample_count": 51},
    ]:
        with pytest.raises(ValueError):
            s._SizeResult.model_validate({**row, **changes})
    with pytest.raises(ValueError):
        s._TimingStats.model_validate({**s.summarize_timing([1, 2]), "p50": 1.5})


def test_secondary_observations_are_required(tmp_path: Path) -> None:
    child = """
[[scenarios.checks]]
name="child"
extract={adapter="structured_json",path=["items"]}
assert={expected_count=2}
"""
    scenario = plan(tmp_path, {"expected_count": 1}, CONFIG + child).scenarios[0]
    size = scenario.size_plans[0]
    trial = s._Trial(
        response_tokens=10,
        response_bytes=100,
        text_tokens=3,
        structured_tokens=5,
        structured_bytes=50,
        returned_record_count=1,
        valid_record_count=1,
        secondary_counts={"child": 2},
        errors=[],
        content_group=0,
    )
    s._verify_trial_evidence(trial, scenario, size)
    changes: dict[str, Any]
    for changes in (
        {"secondary_counts": {}},
        {"secondary_counts": {"child": 1}},
        {"structured_bytes": 0, "structured_tokens": 0},
        {"errors": ["check:child:count"]},
    ):
        with pytest.raises(InspectionError):
            s._verify_trial_evidence(trial.model_copy(update=changes), scenario, size)
    wrong = trial.model_copy(
        update={"secondary_counts": {"child": 1}, "errors": ["check:child:count"]}
    )
    s._verify_trial_evidence(wrong, scenario, size)


def test_shared_extractors_per_size(tmp_path: Path) -> None:
    cfg = (
        CONFIG.replace("sizes=[1]", "sizes=[1,2]").replace("DEMO_ONLY", "DEMO_ONLY-{size}")
        + """
[[scenarios.checks]]
name="other"
extract={adapter="text_json",name_field="unused",ignore_blank=false}
assert={count_equals_size=true}
"""
    )
    path = tmp_path / "workload.toml"
    path.write_text(cfg)
    manifest = tmp_path / "manifest.json"
    manifest.write_text(
        json.dumps(
            {"scenarios": {"case": {"1": {"expected_count": 1}, "2": {"expected_count": 1}}}}
        )
    )
    with pytest.raises(InspectionError, match="Conflicting record counts"):
        s.load_suite_config(path)
    path.write_text(cfg.replace('name_field="unused"', 'path=["nested"]'))
    s.load_suite_config(path)
    path.write_text(cfg)
    manifest.write_text(
        json.dumps(
            {"scenarios": {"case": {"1": {"expected_count": 1}, "2": {"expected_count": 2}}}}
        )
    )
    s.load_suite_config(path)


def test_shared_record_constraints() -> None:
    def check(specs: list[a.AssertionSpec]) -> None:
        a.validate_shared_projection([a.compose_assertions(item, None, 1) for item in specs])

    spec = a.AssertionSpec
    ordered = spec(expected_ids=["a", "b"])
    check([ordered, spec(expected_ids=["b", "a"], ordered=False)])
    check([ordered, spec(expected_ids=["x", "y"], id_field="other")])
    check([spec(expected_count=0, expected_values={"x": 1}), spec(expected_values={"x": 2})])
    check([spec(exact_records=[{"x": 1}]), spec(exact_records=[{"y": 2}])])
    for pair in (
        [ordered, spec(expected_ids=["b", "a"])],
        [
            spec(ordered=False, exact_records=[{"id": "a", "x": 1}]),
            spec(ordered=False, exact_records=[{"id": "a", "x": False}]),
        ],
        [ordered, spec(expected_values={"id": "a"})],
        [spec(exact_records=[{"x": 1}]), spec(exact_records=[{"x": True}])],
        [spec(expected_count=1, required_fields=["x"]), spec(expected_values={"x": None})],
    ):
        with pytest.raises(InspectionError):
            check(pair)


def test_prefixed_tree_contract_requires_fresh_evidence() -> None:
    bench = FIXTURES.parents[1] / "benchmarks" / "filesystem"
    active = s.build_workload_plan(*s.load_suite_config(bench / "workload.toml"))
    historical = s.read_workload_baseline(FIXTURES / "filesystem-v2.json")
    # Old measurements remain readable for historical diff, with no PASS verdict.
    assert s.compare_workloads(historical, historical)["passed"] is None
    with pytest.raises(InspectionError, match="extraction contract differs") as failure:
        s.ensure_artifact_matches_plan(historical, active, label="baseline")
    assert failure.value.code == "incompatible"


def test_tree_metadata_mapping_is_part_of_each_extraction_contract(tmp_path: Path) -> None:
    tree = CONFIG.replace('adapter="text_json"', 'adapter="text_json"\nflatten_children="children"')
    entry = {"expected_count": 1}
    default = plan(tmp_path, entry, tree).scenarios[0]
    assert (
        default.extract_fingerprint
        == plan(
            tmp_path,
            entry,
            tree.replace(
                'flatten_children="children"',
                (
                    'flatten_children="children"\n'
                    'tree_metadata_fields={path="path",parent="parent",depth="depth"}'
                ),
            ),
        )
        .scenarios[0]
        .extract_fingerprint
    )
    prefix = 'tree_metadata_fields={path="tree_path",parent="tree_parent",depth="tree_depth"}'
    renamed = plan(
        tmp_path,
        entry,
        tree.replace('flatten_children="children"', ('flatten_children="children"\n' + prefix)),
    ).scenarios[0]
    assert default.extract_fingerprint != renamed.extract_fingerprint
    assert default.assert_fingerprint == renamed.assert_fingerprint
    child = (
        '\n[[scenarios.checks]]\nname="child"\n'
        'extract={adapter="text_json",flatten_children="children"}\nassert={}\n'
    )
    renamed_child = child.replace(
        'flatten_children="children"', ('flatten_children="children",' + prefix)
    )
    assert (
        plan(tmp_path, entry, CONFIG + child).scenarios[0].extract_fingerprint
        != plan(tmp_path, entry, CONFIG + renamed_child).scenarios[0].extract_fingerprint
    )


@pytest.mark.parametrize(
    "extra",
    [
        'tree_metadata_fields={path="same",parent="same"}',
        'tree_metadata_fields={path="children"}',
        'tree_metadata_fields={path="name"}',
    ],
)
def test_tree_metadata_requires_distinct_unused_names(tmp_path: Path, extra: str) -> None:
    cfg = CONFIG.replace(
        'adapter="text_json"', f'adapter="text_json"\nflatten_children="children"\n{extra}'
    )
    with pytest.raises(InspectionError):
        plan(tmp_path, {"expected_count": 1}, cfg)
