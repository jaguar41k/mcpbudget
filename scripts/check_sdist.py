"""Run the shipped tests from a clean, unpacked source distribution."""

import argparse
import os
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path


def check(archive: Path, *, offline: bool) -> None:
    with tempfile.TemporaryDirectory(prefix="mcpbudget-sdist-") as directory:
        parent = Path(directory)
        with tarfile.open(archive, "r:gz") as source:
            names = source.getnames()
            roots = {name.split("/", 1)[0] for name in names}
            if len(roots) != 1 or any(
                not (member.isfile() or member.isdir()) for member in source.getmembers()
            ):
                raise ValueError("Expected one regular source distribution tree.")
            source.extractall(parent, filter="data")
        root = parent / roots.pop()
        if not (root / "pyproject.toml").is_file() or not (root / "uv.lock").is_file():
            raise ValueError("Source distribution lacks pyproject.toml or uv.lock.")

        env = {
            key: value
            for key, value in os.environ.items()
            if key not in ("PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV")
        }
        env["UV_PROJECT_ENVIRONMENT"] = str(parent / "venv")
        env["UV_NO_PROGRESS"] = "1"
        uv = ["uv", "--offline"] if offline else ["uv"]
        subprocess.run(
            [*uv, "sync", "--locked", "--python", sys.executable],
            cwd=root,
            env=env,
            check=True,
        )
        for options in (["--collect-only", "-q"], ["-q"]):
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
