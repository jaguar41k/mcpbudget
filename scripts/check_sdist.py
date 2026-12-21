"""Run the shipped tests from a clean, unpacked source distribution."""

import argparse
import os
import subprocess
import sys
import tarfile
import tempfile
import unicodedata
from pathlib import Path


def test_environment() -> dict[str, str]:
    return {
        key: value
        for key, value in os.environ.items()
        if key.upper() not in ("PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV")
        and not key.upper().startswith("PYTEST_")
    }


def unique_path(name: str, seen: set[str]) -> None:
    key = unicodedata.normalize("NFD", name.casefold())
    if (
        key in seen
        or "\\" in name
        or ":" in name
        or any(part in ("", ".", "..") or part.endswith((" ", ".")) for part in name.split("/"))
    ):
        raise ValueError("Duplicate or ambiguous archive path.")
    seen.add(key)


def source_root(source: tarfile.TarFile) -> str:
    seen: set[str] = set()
    roots: set[str] = set()
    for member in source.getmembers():
        unique_path(member.name, seen)
        roots.add(member.name.split("/", 1)[0])
        if not (member.isfile() or member.isdir()):
            raise ValueError("Unexpected source distribution member.")
    if len(roots) != 1:
        raise ValueError("Expected one regular source distribution tree.")
    return roots.pop()


def check(archive: Path, *, offline: bool) -> None:
    with tempfile.TemporaryDirectory(prefix="mcpbudget-sdist-") as directory:
        parent = Path(directory)
        with tarfile.open(archive, "r:gz") as source:
            name = source_root(source)
            source.extractall(parent, filter="data")
        root = parent / name
        if not (root / "pyproject.toml").is_file() or not (root / "uv.lock").is_file():
            raise ValueError("Source distribution lacks pyproject.toml or uv.lock.")

        env = test_environment()
        env["UV_PROJECT_ENVIRONMENT"] = str(parent / "venv")
        env["UV_NO_PROGRESS"] = "1"
        uv = ["uv", "--offline"] if offline else ["uv"]
        subprocess.run(
            [*uv, "sync", "--locked", "--python", sys.executable],
            cwd=root,
            env=env,
            check=True,
        )
        for options in (["--collect-only", "-q"], ["-q", "--require-semantic"]):
            subprocess.run(
                [*uv, "run", "--locked", "--no-sync", "pytest", *options],
                cwd=root,
                env=env,
                check=True,
            )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--offline", action="store_true", help="Use cached dependencies only.")
    args = parser.parse_args()
    try:
        check(args.archive, offline=args.offline)
    except (OSError, ValueError, tarfile.TarError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"Source distribution verification failed: {exc}\n")


if __name__ == "__main__":
    main()
