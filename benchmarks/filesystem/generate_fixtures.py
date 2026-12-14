"""Generate deterministic synthetic filesystem fixtures and manifest.json.

Produces only generated ASCII placeholder files inside a target directory.
Never reads or references the host user's personal files.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import shutil
from pathlib import Path
from typing import Any

FLAT_SIZES = (1, 10, 25, 50, 100, 250, 500)
LONG_SIZES = (1, 10, 25, 50, 100)
NESTED_SIZES = (10, 25, 50, 100)
CYCLE_BYTES = (512, 1024, 1536, 2048)


def format_size(num_bytes: int) -> str:
    """Match @modelcontextprotocol/server-filesystem formatSize() exactly."""
    units = ("B", "KB", "MB", "GB", "TB")
    if num_bytes <= 0:
        return "0 B"
    exponent = int(math.floor(math.log(num_bytes) / math.log(1024)))
    if exponent <= 0:
        return f"{num_bytes} B"
    idx = min(exponent, len(units) - 1)
    return f"{num_bytes / (1024**idx):.2f} {units[idx]}"


def write_synthetic_file(path: Path, size_bytes: int, label: str) -> None:
    prefix = f"# synthetic fixture {label}\n".encode("ascii")
    if size_bytes <= len(prefix):
        payload = prefix[:size_bytes]
    else:
        body_len = size_bytes - len(prefix)
        chunk = b"0123456789abcdef"
        payload = prefix + (chunk * ((body_len // len(chunk)) + 1))[:body_len]
    path.write_bytes(payload)


def generate(output_dir: Path, manifest_path: Path) -> str:
    if output_dir.exists():
        shutil.rmtree(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    scenarios: dict[str, dict[str, Any]] = {
        "flat_names": {},
        "flat_sizes": {},
        "flat_tree": {},
        "long_names": {},
        "long_sizes": {},
        "nested_tree": {},
    }

    # 1. Flat directories with short 12-character filenames (1..500 files).
    for count in FLAT_SIZES:
        folder = output_dir / f"flat-{count}"
        folder.mkdir(parents=True, exist_ok=True)
        name_records: list[dict[str, Any]] = []
        size_records: list[dict[str, Any]] = []
        tree_records: list[dict[str, Any]] = []
        expected_ids: list[str] = []
        for idx in range(1, count + 1):
            filename = f"doc-{idx:04d}.txt"
            num_bytes = CYCLE_BYTES[(idx - 1) % len(CYCLE_BYTES)]
            write_synthetic_file(folder / filename, num_bytes, f"flat-{count}/{filename}")
            expected_ids.append(filename)
            name_records.append({"name": filename, "type": "file"})
            size_records.append(
                {"name": filename, "type": "file", "size_text": format_size(num_bytes)}
            )
            tree_records.append({"path": filename, "type": "file", "parent": "", "depth": 0})
        scenarios["flat_names"][str(count)] = {
            "expected_count": count,
            "expected_ids": expected_ids,
            "exact_records": name_records,
        }
        scenarios["flat_sizes"][str(count)] = {
            "expected_count": count,
            "expected_ids": expected_ids,
            "exact_records": size_records,
        }
        scenarios["flat_tree"][str(count)] = {
            "expected_count": count,
            "expected_ids": expected_ids,
            "exact_records": tree_records,
        }

    # 2. Flat directories with 52-character filenames (1..100 files).
    for count in LONG_SIZES:
        folder = output_dir / f"long-{count}"
        folder.mkdir(parents=True, exist_ok=True)
        name_records = []
        size_records = []
        expected_ids = []
        for idx in range(1, count + 1):
            filename = f"service-telemetry-snapshot-archive-record-{idx:04d}.json"
            num_bytes = CYCLE_BYTES[(idx - 1) % len(CYCLE_BYTES)]
            write_synthetic_file(folder / filename, num_bytes, f"long-{count}/{filename}")
            expected_ids.append(filename)
            name_records.append({"name": filename, "type": "file"})
            size_records.append(
                {"name": filename, "type": "file", "size_text": format_size(num_bytes)}
            )
        scenarios["long_names"][str(count)] = {
            "expected_count": count,
            "expected_ids": expected_ids,
            "exact_records": name_records,
        }
        scenarios["long_sizes"][str(count)] = {
            "expected_count": count,
            "expected_ids": expected_ids,
            "exact_records": size_records,
        }

    # 3. 3-level nested directory structures (5 groups x 2 subdirs = 15 dirs + N files).
    for count in NESTED_SIZES:
        folder = output_dir / f"nested-{count}"
        folder.mkdir(parents=True, exist_ok=True)
        tree_records = []
        expected_ids = []
        leaf_dirs: list[tuple[str, Path]] = []
        for group_idx in range(1, 6):
            group_name = f"group-{group_idx:02d}"
            group_dir = folder / group_name
            group_dir.mkdir(parents=True, exist_ok=True)
            expected_ids.append(group_name)
            tree_records.append({"path": group_name, "type": "directory", "parent": "", "depth": 0})
            for sub_idx in range(1, 3):
                sub_name = f"sub-{sub_idx:02d}"
                sub_rel = f"{group_name}/{sub_name}"
                sub_dir = group_dir / sub_name
                sub_dir.mkdir(parents=True, exist_ok=True)
                expected_ids.append(sub_rel)
                tree_records.append(
                    {"path": sub_rel, "type": "directory", "parent": group_name, "depth": 1}
                )
                leaf_dirs.append((sub_rel, sub_dir))
        for idx in range(1, count + 1):
            parent_rel, parent_path = leaf_dirs[(idx - 1) % len(leaf_dirs)]
            filename = f"item-{idx:04d}.txt"
            rel_path = f"{parent_rel}/{filename}"
            num_bytes = CYCLE_BYTES[(idx - 1) % len(CYCLE_BYTES)]
            write_synthetic_file(parent_path / filename, num_bytes, f"nested-{count}/{rel_path}")
            expected_ids.append(rel_path)
            tree_records.append(
                {"path": rel_path, "type": "file", "parent": parent_rel, "depth": 2}
            )
        scenarios["nested_tree"][str(count)] = {
            "expected_count": len(tree_records),
            "expected_ids": expected_ids,
            "exact_records": tree_records,
        }

    manifest: dict[str, Any] = {
        "fixture_id": "filesystem-v1",
        "synthetic": True,
        "flat_sizes": list(FLAT_SIZES),
        "long_sizes": list(LONG_SIZES),
        "nested_sizes": list(NESTED_SIZES),
        "scenarios": scenarios,
    }
    canonical = json.dumps(
        manifest, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    )
    manifest_path.write_text(canonical + "\n", encoding="utf-8")
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    default_root = Path(__file__).resolve().parent
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=default_root / ".fixtures",
        help="Target directory for generated synthetic files.",
    )
    parser.add_argument(
        "--manifest",
        type=Path,
        default=default_root / "manifest.json",
        help="Path to write canonical manifest.json.",
    )
    args = parser.parse_args()
    digest = generate(args.output_dir, args.manifest)
    print(f"Generated synthetic fixtures at {args.output_dir}")
    print(f"Manifest SHA-256: {digest}")


if __name__ == "__main__":
    main()
