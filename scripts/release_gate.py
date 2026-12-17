"""Bind mandatory release checks and distributions to one verified Git revision."""

import argparse
import hashlib
import json
import os
import re
import subprocess
import tarfile
import tomllib
import zipfile
from collections.abc import Callable
from dataclasses import asdict, dataclass
from email import policy
from email.parser import BytesParser
from pathlib import Path
from typing import Any

PACKAGE = "mcpbudget-cli"
STEM = "mcpbudget_cli"
NUMBER = r"(?:0|[1-9][0-9]*)"
VERSION = re.compile(
    rf"{NUMBER}\.{NUMBER}\.{NUMBER}(?:(?:a|b|rc){NUMBER})?(?:\.post{NUMBER})?(?:\.dev{NUMBER})?"
)
MAX_METADATA = 1024 * 1024
CHECKS = (
    ("lock", ("uv", "lock", "--check")),
    ("ruff", ("uv", "run", "--locked", "ruff", "check", ".")),
    ("format", ("uv", "run", "--locked", "ruff", "format", "--check", ".")),
    ("mypy", ("uv", "run", "--locked", "mypy")),
    ("mypy-scripts", ("uv", "run", "--locked", "mypy", "-p", "scripts")),
    ("pytest", ("uv", "run", "--locked", "pytest", "-q")),
)


class GateError(ValueError):
    """A missing or inconsistent part of a candidate's release evidence."""


@dataclass(frozen=True)
class Binding:
    version: str
    ref: str
    sha: str
    run: str


def _git(root: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(root), *args], check=False, capture_output=True, text=True
    )
    if result.returncode:
        raise GateError("Git could not resolve the required checkout or tag.")
    return result.stdout.strip()


def verify_source(root: Path, binding: Binding) -> None:
    if VERSION.fullmatch(binding.version) is None:
        raise GateError("Expected a version in the project's normalized X.Y.Z format.")
    if binding.ref != f"refs/tags/v{binding.version}":
        raise GateError("Tag must be refs/tags/v followed by the exact project version.")
    if re.fullmatch(r"[a-f0-9]{40}", binding.sha) is None:
        raise GateError("Expected the full Git SHA from the workflow.")
    if re.fullmatch(r"[1-9][0-9]*-[1-9][0-9]*", binding.run) is None:
        raise GateError("Expected a workflow run ID and attempt.")
    project = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    if project.get("name") != PACKAGE or project.get("version") != binding.version:
        raise GateError("Project version or package name does not match the candidate.")
    if _git(root, "rev-parse", "--verify", "HEAD^{commit}") != binding.sha:
        raise GateError("Checkout SHA does not match the workflow SHA.")
    if _git(root, "rev-parse", "--verify", f"{binding.ref}^{{commit}}") != binding.sha:
        raise GateError("Tag points to a different commit than the candidate.")
    if _git(root, "status", "--porcelain", "--untracked-files=normal"):
        raise GateError("Release checkout must be clean.")


def _execute(command: list[str], cwd: Path) -> int:
    return subprocess.run(command, cwd=cwd, check=False).returncode


def _receipt(binding: Binding) -> dict[str, Any]:
    return {"binding": asdict(binding), "checks": dict.fromkeys((name for name, _ in CHECKS), 0)}


def test_source(
    root: Path,
    binding: Binding,
    proof: Path,
    *,
    runner: Callable[[list[str], Path], int] = _execute,
) -> None:
    verify_source(root, binding)
    proof.mkdir(parents=True, exist_ok=True)
    tested = proof / "tested.json"
    if tested.exists():
        raise GateError("Refusing to overwrite an existing test receipt; use a new run directory.")
    for name, command in CHECKS:
        status = runner(list(command), root)
        if status != 0:
            raise GateError(f"Required check {name} failed with exit {status}.")
    verify_source(root, binding)
    with tested.open("x", encoding="utf-8") as file:
        json.dump(_receipt(binding), file, sort_keys=True)


def _require_receipt(binding: Binding, proof: Path) -> None:
    try:
        # Canonical serialization also distinguishes the integers from bools and floats.
        observed = json.dumps(json.loads((proof / "tested.json").read_bytes()), sort_keys=True)
    except (OSError, ValueError):
        raise GateError("Missing or unreadable test receipt for this release.") from None
    if observed != json.dumps(_receipt(binding), sort_keys=True):
        raise GateError("The test receipt does not prove all required checks for this SHA and run.")


def package_paths(dist: Path, version: str) -> tuple[Path, Path]:
    wheel = dist / f"{STEM}-{version}-py3-none-any.whl"
    sdist = dist / f"{STEM}-{version}.tar.gz"
    if (
        not dist.is_dir()
        or set(dist.iterdir()) != {wheel, sdist}
        or any(item.is_symlink() or not item.is_file() for item in (wheel, sdist))
    ):
        raise GateError("Expected exactly one wheel and sdist for the candidate version.")
    return wheel, sdist


def _wheel_metadata(path: Path, version: str) -> bytes:
    with zipfile.ZipFile(path) as archive:
        members = [
            entry
            for entry in archive.infolist()
            if entry.filename == f"{STEM}-{version}.dist-info/METADATA"
        ]
        if len(members) != 1 or members[0].file_size > MAX_METADATA:
            raise GateError("Wheel must have one bounded, version-matched METADATA entry.")
        return archive.read(members[0])


def _sdist_metadata(path: Path, version: str) -> bytes:
    with tarfile.open(path, "r:gz") as archive:
        members = [
            entry for entry in archive.getmembers() if entry.name == f"{STEM}-{version}/PKG-INFO"
        ]
        if len(members) != 1 or not members[0].isfile() or members[0].size > MAX_METADATA:
            raise GateError("Sdist must have one bounded, version-matched PKG-INFO entry.")
        stream = archive.extractfile(members[0])
        if stream is None:
            raise GateError("Could not read sdist metadata.")
        with stream:
            return stream.read(MAX_METADATA + 1)


def _metadata(data: bytes, version: str) -> dict[str, tuple[str, ...]]:
    parsed = BytesParser(policy=policy.default).parsebytes(data, headersonly=True)
    fields = {
        key: tuple(sorted(str(value) for value in (parsed.get_all(key) or [])))
        for key in ("Name", "Version", "Requires-Python", "Requires-Dist", "Provides-Extra")
    }
    if fields["Name"] != (PACKAGE,) or fields["Version"] != (version,):
        raise GateError("Distribution metadata name/version does not match the release.")
    if len(fields["Requires-Python"]) != 1 or not fields["Requires-Python"][0]:
        raise GateError("Distribution metadata must state exactly one Python requirement.")
    return fields


def _hashes(dist: Path, version: str) -> dict[str, str]:
    wheel, sdist = package_paths(dist, version)
    try:
        if _metadata(_wheel_metadata(wheel, version), version) != _metadata(
            _sdist_metadata(sdist, version), version
        ):
            raise GateError("Wheel and sdist metadata disagree.")
    except (OSError, tarfile.TarError, zipfile.BadZipFile):
        raise GateError("Cannot read distribution archives.") from None
    result: dict[str, str] = {}
    for path in (wheel, sdist):
        with path.open("rb") as stream:
            result[path.name] = hashlib.file_digest(stream, "sha256").hexdigest()
    return result


def _checksum_text(hashes: dict[str, str]) -> str:
    return "".join(f"{digest}  {name}\n" for name, digest in sorted(hashes.items()))


def seal(root: Path, binding: Binding, dist: Path, proof: Path) -> None:
    verify_source(root, binding)
    _require_receipt(binding, proof)
    hashes = _hashes(dist, binding.version)
    with (proof / "release-manifest.json").open("x", encoding="utf-8") as file:
        json.dump({**_receipt(binding), "artifacts": hashes}, file, indent=2, sort_keys=True)
        file.write("\n")
    with (proof / "SHA256SUMS").open("x", encoding="utf-8") as file:
        file.write(_checksum_text(hashes))


def verify(root: Path, binding: Binding, dist: Path, proof: Path) -> None:
    verify_source(root, binding)
    _require_receipt(binding, proof)
    hashes = _hashes(dist, binding.version)
    manifest = json.loads((proof / "release-manifest.json").read_bytes())
    if manifest != {**_receipt(binding), "artifacts": hashes} or (
        (proof / "SHA256SUMS").read_text(encoding="utf-8") != _checksum_text(hashes)
    ):
        raise GateError("Release binding or artifact hashes do not match the sealed proof.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("source", "test", "seal", "verify"))
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--dist", type=Path)
    parser.add_argument("--proof", type=Path)
    args = parser.parse_args()
    binding = Binding(
        os.environ.get("EXPECTED_VERSION", ""),
        os.environ.get("GITHUB_REF", ""),
        os.environ.get("GITHUB_SHA", ""),
        os.environ.get("GITHUB_RUN_ID", "") + "-" + os.environ.get("GITHUB_RUN_ATTEMPT", ""),
    )
    try:
        if args.operation == "source":
            verify_source(args.root, binding)
        elif args.proof is None:
            raise GateError("This operation needs --proof.")
        elif args.operation == "test":
            test_source(args.root, binding, args.proof)
        elif args.dist is None:
            raise GateError("This operation needs --dist.")
        elif args.operation == "seal":
            seal(args.root, binding, args.dist, args.proof)
        else:
            verify(args.root, binding, args.dist, args.proof)
        print(f"Release {args.operation}: verified {binding.ref} at {binding.sha}.")
    except (OSError, ValueError, KeyError) as exc:
        parser.exit(1, f"Release verification failed: {exc}\n")


if __name__ == "__main__":
    main()
