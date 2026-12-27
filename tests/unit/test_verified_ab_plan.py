"""Independent, value-level controls for A/B plan admission before any MCP effect."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from examples.verified_ab import configuration, manifest, write_config
from mcpbudget import suite
from mcpbudget._ab_plan import check_outputs, prepare_pair
from mcpbudget._ab_render import plan_report
from mcpbudget.config import read_toml_file
from mcpbudget.models import InspectionError


def configs(tmp: Path, **options: Any) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    return (
        configuration(tmp, "A", "default", **options),
        configuration(tmp, "B", "compact", **options),
        manifest(),
    )


def save(
    tmp: Path, a: dict[str, Any], b: dict[str, Any], truth: dict[str, Any]
) -> tuple[Path, Path]:
    (tmp / "manifest.json").write_text(json.dumps(truth, ensure_ascii=False), encoding="utf-8")
    return write_config(tmp / "A.toml", a), write_config(tmp / "B.toml", b)


def test_P01_P06_P08_P13_P16_P25(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    a, b, truth = configs(tmp_path)
    a["workload"]["allowed_tools"].append("unused")
    b["workload"]["allowed_tools"].insert(0, "unused")
    a["workload"]["max_total_calls"] = 6
    b["workload"]["max_total_calls"] = 7
    b["workload"]["request_timeout_seconds"] = 22.0
    b["server"]["timeout_seconds"] = 21.0
    b["server"]["args"] = ["not-even-a-real-file", "--changed"]
    b["tokenizer"] = {"model": "gpt-4o"}
    # Different physical manifest ordering and location, same canonical values.
    b["workload"]["fixture_manifest"] = "other.json"
    (tmp_path / "other.json").write_text(json.dumps(truth, sort_keys=True), encoding="utf-8")
    pa, pb = save(tmp_path, a, b, truth)
    calls: list[Path] = []
    original_toml, original_manifest = read_toml_file, suite._load_manifest

    def read(path: Path) -> dict[str, object]:
        calls.append(path)
        return original_toml(path)

    def read_manifest(
        path: Path | None, settings_: suite.WorkloadSettings
    ) -> tuple[dict[str, Any] | None, str]:
        assert path is not None
        calls.append(path)
        return original_manifest(path, settings_)

    monkeypatch.setattr(suite, "read_toml_file", read)
    monkeypatch.setattr(suite, "_load_manifest", read_manifest)
    monkeypatch.setattr(
        suite, "execute_workload", lambda *_a, **_kw: pytest.fail("unexpected live call")
    )
    pair = prepare_pair(pa, pb)
    report = plan_report(pair)
    assert report["state"] == "eligible_not_measured" and "decision" not in report
    assert report["profile"]["protocol_version"] is None
    assert report["reference"]["planned_calls"] == report["candidate"]["planned_calls"] == 6
    assert report["total_planned_calls"] == 12
    assert (
        report["reference"]["max_total_calls"] == 6 and report["candidate"]["max_total_calls"] == 7
    )
    assert calls == [pa, tmp_path / "manifest.json", pb, tmp_path / "other.json"]


@pytest.mark.parametrize(
    "case",
    [
        "P04-server-id",
        "P04-synthetic",
        "P04-fixture",
        "P04-transport",
        "P05-empty",
        "P05-absent",
        "P05-shared",
        "P07-manifest-content",
        "P10-A-no-manifest",
        "P10-B-no-manifest",
        "P10-both-no-manifest",
        "P11-size",
        "P11-page-order",
        "P11-argument",
        "P11-typed-argument",
        "P11-page-count",
        "P12-duplicate-call",
        "P12-extract",
        "P14-allowlist",
        "P14-tool",
        "P14-scenario-order",
        "P15-repetitions",
        "P15-warmups",
        "P17-parity",
        "P17-secondary-extract",
        "P17-secondary-name",
        "P17-secondary-order",
        "P21-extract",
        "P23-page-vector",
        "P23-page-length",
        "P24-duplicate-scenario",
        "P24-duplicate-secondary",
        "P25-encoding",
    ],
)
def test_incompatible_contract(tmp_path: Path, case: str) -> None:
    a, b, truth = configs(tmp_path, groups=("primary", "other"), empty_secondary=True)
    sa, sb = a["scenarios"][0], b["scenarios"][0]
    if case == "P04-server-id":
        b["server_id"] = "other"
    elif case == "P04-synthetic":
        b["synthetic"] = False
    elif case == "P04-fixture":
        b["workload"]["fixture_id"] = "other"
    elif case == "P04-transport":
        b["server"] = {"transport": "streamable_http", "url": "http://127.0.0.1:1/mcp"}
    elif case == "P05-empty":
        b["revision"] = ""
    elif case == "P05-absent":
        b.pop("revision")
    elif case == "P05-shared":
        b["revision"] = a["revision"]
    elif case == "P07-manifest-content":
        changed = copy.deepcopy(truth)
        changed["scenarios"]["rows"]["4"]["exact_records"][-1]["value"] += 1
        (tmp_path / "changed.json").write_text(json.dumps(changed), encoding="utf-8")
        b["workload"]["fixture_manifest"] = "changed.json"
    elif case.startswith("P10-"):
        for cfg in (
            [a, b]
            if case == "P10-both-no-manifest"
            else [a]
            if case == "P10-A-no-manifest"
            else [b]
        ):
            cfg["workload"].pop("fixture_manifest")
            for sc in cfg["scenarios"]:
                for rule in [sc["assert"], *(chk["assert"] for chk in sc["checks"])]:
                    rule.update(truth["scenarios"][rule.pop("manifest_key")]["4"])
    elif case == "P11-size":
        sb["sizes"] = [6]
    elif case == "P11-page-order":
        sb["pages"].reverse()
    elif case == "P11-argument":
        sb["arguments"]["group"] = "changed"
    elif case == "P11-typed-argument":
        sa["arguments"]["flag"] = True
        sb["arguments"]["flag"] = 1
    elif case == "P11-page-count":
        sb["pages"].append({"page": 2})
    elif case == "P12-duplicate-call":
        sb["pages"] = [{"page": 0}, {"page": 0}]
    elif case in ("P12-extract", "P21-extract"):
        sb["extract"]["adapter"] = "text_json"
    elif case == "P14-allowlist":
        b["workload"]["allowed_tools"].append("unused")
    elif case == "P14-tool":
        sb["tool"] = "other_tool"
        b["workload"]["allowed_tools"].append("other_tool")
        a["workload"]["allowed_tools"].append("other_tool")
    elif case == "P14-scenario-order":
        b["scenarios"].reverse()
    elif case == "P15-repetitions":
        b["workload"]["repetitions"] += 1
    elif case == "P15-warmups":
        b["workload"]["warmup_runs"] += 1
    elif case == "P17-parity":
        sb["require_text_structured_equivalence"] = False
    elif case == "P17-secondary-extract":
        sb["checks"][0]["extract"]["adapter"] = "text_json"
    elif case == "P17-secondary-name":
        sb["checks"][0]["name"] = "renamed"
    elif case == "P17-secondary-order":
        sb["checks"].reverse()
    elif case.startswith("P23"):
        changed = copy.deepcopy(truth)
        changed["scenarios"]["rows"]["4"]["expected_page_counts"] = (
            [1, 3] if case.endswith("vector") else [4]
        )
        (tmp_path / "changed.json").write_text(json.dumps(changed), encoding="utf-8")
        b["workload"]["fixture_manifest"] = "changed.json"
    elif case == "P24-duplicate-scenario":
        b["scenarios"][1]["name"] = sb["name"]
    elif case == "P24-duplicate-secondary":
        sb["checks"][1]["name"] = sb["checks"][0]["name"]
    elif case == "P25-encoding":
        b["tokenizer"] = {"encoding": "cl100k_base"}
    else:
        raise AssertionError(case)
    with pytest.raises(InspectionError):
        prepare_pair(*save(tmp_path, a, b, truth))


def test_P09_same_manifest_filename_different_directory(tmp_path: Path) -> None:
    a, b, truth = configs(tmp_path)
    pa, pb = save(tmp_path, a, b, truth)
    other = tmp_path / "other"
    other.mkdir()
    (other / "manifest.json").write_text(json.dumps({**truth, "extra": True}), encoding="utf-8")
    moved = other / "B.toml"
    moved.write_bytes(pb.read_bytes())
    with pytest.raises(InspectionError):
        prepare_pair(pa, moved)


@pytest.mark.parametrize(
    "case",
    [
        "P18-count-only",
        "P18-inline-full",
        "P18-fake-manifest",
        "P18-listed-fields",
        "P18-secondary-listed",
        "P19-empty-primary",
        "P22-primary-pages",
        "P22-secondary-pages",
    ],
)
def test_weak_common_contract_not_promoted(tmp_path: Path, case: str) -> None:
    a, b, truth = configs(tmp_path)
    for cfg in (a, b):
        rules = cfg["scenarios"][0]["assert"]
        if case in ("P18-count-only", "P18-inline-full", "P18-fake-manifest"):
            rules.clear()
            rules.update(expected_count=4, expected_page_counts=[2, 2])
            if case != "P18-count-only":
                rules.update(
                    exact_records_mode="full",
                    exact_records=truth["scenarios"]["rows"]["4"]["exact_records"],
                )
        elif case == "P18-listed-fields":
            rules["exact_records_mode"] = "listed_fields"
        elif case == "P18-secondary-listed":
            cfg["scenarios"][0]["checks"][0]["assert"]["exact_records_mode"] = "listed_fields"
    if case == "P18-fake-manifest":
        truth["scenarios"]["rows"] = {}
    elif case == "P19-empty-primary":
        truth["scenarios"]["rows"]["4"] = {"exact_records": [], "expected_page_counts": [0, 0]}
    elif case == "P22-primary-pages":
        truth["scenarios"]["rows"]["4"].pop("expected_page_counts")
    elif case == "P22-secondary-pages":
        truth["scenarios"]["audit"]["4"].pop("expected_page_counts")
    pa, pb = save(tmp_path, a, b, truth)
    if case in (
        "P18-count-only",
        "P18-inline-full",
        "P18-fake-manifest",
        "P18-listed-fields",
        "P18-secondary-listed",
    ):
        suite.require_valid_plan(suite.prepare_workload(pa)[0], strict=True)
    with pytest.raises(InspectionError):
        prepare_pair(pa, pb)


def test_P20_P24_empty_secondary_and_primary_named_secondary(tmp_path: Path) -> None:
    a, b, truth = configs(tmp_path, empty_secondary=True)
    for cfg in (a, b):
        cfg["scenarios"][0]["checks"][0]["name"] = "primary"
    pair = prepare_pair(*save(tmp_path, a, b, truth))
    assert (
        pair.reference.scenarios[0].size_plans[0].secondary_checks[1].assertions.exact_records == []
    )
    assert pair.reference.scenarios[0].size_plans[0].secondary_checks[0].name == "primary"


@pytest.mark.parametrize("extra", [-1, 0, 1])
def test_S11_pair_call_cap(tmp_path: Path, extra: int) -> None:
    a, b, truth = configs(tmp_path, repetitions=1)
    truth = {"scenarios": {"50": {}, "49": {}, "1": {}}}
    for size in range(1, 21):
        for n in (50, 49, 1):
            truth["scenarios"][str(n)][str(size)] = {
                "exact_records": [{"id": "a"}],
                "expected_page_counts": [1] + [0] * (n - 1),
            }
    scs = []
    for idx, sizes in enumerate((list(range(1, 21)),) * 4 + (list(range(1, 20)), [1])):
        n = 49 if idx == 5 and extra == -1 else 50
        scs.append(
            {
                "name": f"sc{idx}",
                "tool": "list_items",
                "sizes": sizes,
                "size_arg": "limit",
                "pages": [{"page": i} for i in range(n)],
                "extract": {"adapter": "structured_json", "path": ["rows"]},
                "assert": {"manifest_key": str(n), "exact_records_mode": "full"},
            }
        )
    if extra == 1:
        scs.append(
            {
                **copy.deepcopy(scs[-1]),
                "name": "extra",
                "pages": [{"page": 0}],
                "assert": {"manifest_key": "1", "exact_records_mode": "full"},
            }
        )
    for cfg in (a, b):
        cfg["scenarios"] = copy.deepcopy(scs)
        cfg["workload"]["max_total_calls"] = 6000
    pa, pb = save(tmp_path, a, b, truth)
    if extra == 1:
        with pytest.raises(InspectionError, match="10,000"):
            prepare_pair(pa, pb)
    else:
        assert prepare_pair(pa, pb).total_calls == 10000 + extra * 2


@pytest.mark.parametrize(
    "case",
    [
        "S01-A",
        "S01-B",
        "S01-manifest",
        "S01-same-outputs",
        "S01-evidence-input",
        "S02-hardlink",
        "S02-symlink",
        "S02-casefold",
        "S02-unicode",
        "S02-directory",
    ],
)
def test_output_conflicts_before_effects(tmp_path: Path, case: str) -> None:
    a, b, truth = configs(tmp_path)
    pa, pb = save(tmp_path, a, b, truth)
    pair = prepare_pair(pa, pb)
    output = tmp_path / "out.json"
    other = tmp_path / "other.md"
    evidence = None
    snapshots = {
        pa: pa.read_bytes(),
        pb: pb.read_bytes(),
        tmp_path / "manifest.json": (tmp_path / "manifest.json").read_bytes(),
    }
    if case == "S01-A":
        output = pa
    elif case == "S01-B":
        output = pb
    elif case == "S01-manifest":
        output = tmp_path / "manifest.json"
    elif case == "S01-same-outputs":
        other = output
    elif case == "S01-evidence-input":
        evidence = output
    elif case == "S02-hardlink":
        output.hardlink_to(pa)
    elif case == "S02-symlink":
        output.symlink_to(pb)
    elif case == "S02-casefold":
        output = tmp_path / "a.TOML"
    elif case == "S02-unicode":
        output = tmp_path / "café.json"
        other = tmp_path / "cafe\u0301.json"
    elif case == "S02-directory":
        output = tmp_path
    with pytest.raises(InspectionError):
        check_outputs(pair, evidence_input=evidence, evidence_output=output, markdown=other)
    assert all(path.read_bytes() == content for path, content in snapshots.items())


@settings(
    max_examples=30, suppress_health_check=[HealthCheck.function_scoped_fixture], deadline=None
)
@given(st.permutations(["a", "b", "c"]), st.integers(min_value=-100, max_value=100), st.booleans())
def test_generated_typed_plan_invariants(
    tmp_path: Path, order: list[str], n: int, change_type: bool
) -> None:
    a, b, truth = configs(tmp_path)
    values = {"a": n, "b": True, "c": [1, 2]}
    a["scenarios"][0]["arguments"]["nested"] = values
    b["scenarios"][0]["arguments"]["nested"] = {k: values[k] for k in order}
    if change_type:
        b["scenarios"][0]["arguments"]["nested"]["b"] = 1
    pa, pb = save(tmp_path, a, b, truth)
    if change_type:
        with pytest.raises(InspectionError):
            prepare_pair(pa, pb)
    else:
        assert prepare_pair(pa, pb).total_calls == 12
