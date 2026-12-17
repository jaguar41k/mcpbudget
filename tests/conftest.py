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
