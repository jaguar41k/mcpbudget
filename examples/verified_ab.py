"""Generate a reproducible local Verified A/B example from a trusted source checkout."""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path
from typing import Any


def toml_value(value: Any) -> str:
    """Small serializer for strict JSON-compatible example config values (no nulls)."""
    if isinstance(value, dict):
        return "{" + ", ".join(f"{json.dumps(k)} = {toml_value(v)}" for k, v in value.items()) + "}"
    if isinstance(value, list):
        return "[" + ", ".join(toml_value(v) for v in value) + "]"
    if value is None:
        raise ValueError("TOML has no null value")
    return json.dumps(value, ensure_ascii=False, allow_nan=False)


def write_config(path: Path, config: dict[str, Any]) -> Path:
    path.write_text(
        "\n".join(f"{k} = {toml_value(v)}" for k, v in config.items()) + "\n", encoding="utf-8"
    )
    return path


def manifest(sizes: tuple[int, ...] = (4, 6)) -> dict[str, Any]:
    return {
        "scenarios": {
            "rows": {
                str(n): {
                    "exact_records": [
                        {"id": str(i), "unit": "kg", "value": i} for i in range(1, n + 1)
                    ],
                    "expected_page_counts": [n // 2, n - n // 2],
                }
                for n in sizes
            },
            "audit": {
                str(n): {
                    "exact_records": [{"id": "a0", "active": True}, {"id": "a1", "active": True}],
                    "expected_page_counts": [1, 1],
                }
                for n in sizes
            },
            "empty": {str(n): {"exact_records": [], "expected_page_counts": [0, 0]} for n in sizes},
        }
    }


def configuration(
    directory: Path,
    role: str,
    variant: str,
    *,
    sizes: tuple[int, ...] = (4,),
    groups: tuple[str, ...] = ("primary",),
    repetitions: int = 3,
    warmups: int = 0,
    ordered: bool = True,
    empty_secondary: bool = False,
    portable: bool = False,
) -> dict[str, Any]:
    scenarios: list[dict[str, Any]] = []
    for group in groups:
        checks = [
            {
                "name": "audit",
                "extract": {"adapter": "structured_json", "path": ["audit"]},
                "assert": {"manifest_key": "audit", "exact_records_mode": "full"},
            }
        ]
        if empty_secondary:
            checks.append(
                {
                    "name": "empty",
                    "extract": {"adapter": "structured_json", "path": ["empty"]},
                    "assert": {"manifest_key": "empty", "exact_records_mode": "full"},
                }
            )
        scenarios.append(
            {
                "name": group,
                "tool": "list_items",
                "sizes": list(sizes),
                "size_arg": "limit",
                "arguments": {"group": group},
                "pages": [{"page": 0}, {"page": 1}],
                "extract": {"adapter": "structured_json", "path": ["rows"]},
                "assert": {
                    "manifest_key": "rows",
                    "exact_records_mode": "full",
                    "ordered": ordered,
                },
                "checks": checks,
                "require_text_structured_equivalence": True,
            }
        )
    return {
        "version": 1,
        "server_id": "example",
        "synthetic": True,
        "revision": role,
        "server": {
            "transport": "stdio",
            "command": "python" if portable else sys.executable,
            "args": [
                "./verified_ab_server.py" if portable else str(directory / "verified_ab_server.py"),
                "--variant",
                variant,
                "--trace",
                role + ".trace" if portable else str(directory / (role + ".trace")),
            ],
        },
        "tokenizer": {"encoding": "o200k_base"},
        "workload": {
            "fixture_id": "verified-example",
            "fixture_manifest": "manifest.json",
            "allowed_tools": ["list_items"],
            "repetitions": repetitions,
            "warmup_runs": warmups,
        },
        "budgets": {"max_growth_tokens": 0},
        "scenarios": scenarios,
    }


def prepare(
    directory: Path, a: str = "default", b: str = "compact", **kwargs: Any
) -> tuple[Path, Path]:
    directory = directory.resolve()
    directory.mkdir(parents=True, exist_ok=False)
    shutil.copyfile(
        Path(__file__).with_name("verified_ab_server.py"), directory / "verified_ab_server.py"
    )
    (directory / "manifest.json").write_text(
        json.dumps(manifest(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return (
        write_config(directory / "A.toml", configuration(directory, "A", a, **kwargs)),
        write_config(directory / "B.toml", configuration(directory, "B", b, **kwargs)),
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path, help="New output directory")
    parser.add_argument("--negative", action="store_true", help="Drop one required record from B")
    args = parser.parse_args()
    prepare(args.out, b="loss" if args.negative else "compact", portable=True)
    print("Created synthetic A.toml, B.toml and manifest.json. No tool calls were made.")


if __name__ == "__main__":
    main()
