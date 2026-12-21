"""Bind mandatory release checks and distributions to one verified Git revision."""

import argparse
import base64
import csv
import hashlib
import io
import json
import os
import re
import stat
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

from scripts.check_sdist import source_root, test_environment, unique_path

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
    (
        "mypy-fixtures",
        ("uv", "run", "--locked", "mypy", "benchmarks/filesystem/generate_fixtures.py"),
    ),
    ("mypy-scripts", ("uv", "run", "--locked", "mypy", "-p", "scripts")),
    ("pytest", ("uv", "run", "--locked", "pytest", "-q", "--require-semantic")),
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
    return subprocess.run(command, cwd=cwd, check=False, env=test_environment()).returncode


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


def _require_receipt(binding: Binding, proof: Path) -> str:
    # Only the deterministic bytes emitted by test_source are admissible.
    # This rejects duplicate JSON keys, type substitutions and trailing data.
    path = proof / "tested.json"
    expected = json.dumps(_receipt(binding), sort_keys=True).encode()
    if path.is_symlink() or not path.is_file() or path.read_bytes() != expected:
        raise GateError("Invalid or missing test receipt for this SHA and run.")
    return hashlib.sha256(expected).hexdigest()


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


def _record(files: dict[str, bytes], name: str) -> None:
    expected = {name: ["", ""]}
    for path, data in files.items():
        if path != name:
            digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=")
            expected[path] = ["sha256=" + digest.decode(), str(len(data))]
    for row in csv.reader(io.StringIO(files[name].decode()), strict=True):
        if len(row) != 3 or expected.pop(row[0], None) != row[1:]:
            raise GateError("Invalid wheel RECORD row.")
    if expected:
        raise GateError("Incomplete wheel RECORD.")


def _wheel_metadata(path: Path, version: str, sources: dict[str, bytes]) -> bytes:
    info = f"{STEM}-{version}.dist-info/"
    payload = {name[4:]: data for name, data in sources.items() if name.startswith("src/")}
    payload[info + "licenses/LICENSE"] = sources["LICENSE"]
    payload[info + "entry_points.txt"] = b"[console_scripts]\nmcpbudget = mcpbudget.cli:app\n\n"
    expected = set(payload) | {info + key for key in ("WHEEL", "METADATA", "RECORD")}
    seen: set[str] = set()
    files: dict[str, bytes] = {}
    with zipfile.ZipFile(path) as archive:
        for entry in archive.infolist():
            name = entry.filename.removesuffix("/")
            unique_path(name, seen)
            mode = stat.S_IFMT(entry.external_attr >> 16)
            if entry.orig_filename != entry.filename or mode not in (
                0,
                stat.S_IFDIR if entry.is_dir() else stat.S_IFREG,
            ):
                raise GateError("Invalid wheel member.")
            if entry.is_dir():
                if entry.file_size or not any(k.startswith(name + "/") for k in expected):
                    raise GateError("Unexpected wheel directory.")
                continue
            limit = len(payload[name]) if name in payload else MAX_METADATA
            if name not in expected or entry.file_size > limit:
                raise GateError("Unexpected wheel member or size.")
            files[name] = archive.read(entry)
    if files.keys() != expected or any(files[k] != v for k, v in payload.items()):
        raise GateError("Wheel payload differs from the tested source.")
    _record(files, info + "RECORD")
    headers = BytesParser(policy=policy.default).parsebytes(files[info + "WHEEL"])
    for key, value in (
        ("Wheel-Version", "1.0"),
        ("Tag", "py3-none-any"),
        ("Root-Is-Purelib", "true"),
    ):
        if headers.get_all(key) != [value]:
            raise GateError("Invalid WHEEL metadata.")
    return files[info + "METADATA"]


def _sdist_metadata(path: Path, version: str, sources: dict[str, bytes]) -> bytes:
    expected = {**sources, "pyproject.toml.orig": sources["pyproject.toml"]}
    required = set(expected) | {"PKG-INFO"}
    prefix = f"{STEM}-{version}"
    metadata = b""
    with tarfile.open(path, "r:gz") as archive:
        if source_root(archive) != prefix:
            raise GateError("Invalid sdist root.")
        for member in archive.getmembers():
            name = member.name.removeprefix(prefix + "/")
            if member.isdir():
                if member.name != prefix and not any(k.startswith(name + "/") for k in expected):
                    raise GateError("Unexpected sdist directory.")
                continue
            limit = (
                MAX_METADATA
                if name in ("pyproject.toml", "PKG-INFO")
                else len(expected.get(name, b""))
            )
            if name not in required or member.size > limit:
                raise GateError("Unexpected sdist member or size.")
            required.remove(name)
            stream = archive.extractfile(member)
            if stream is None:
                raise GateError("Unreadable sdist member.")
            with stream:
                data = stream.read(limit + 1)
            if name == "PKG-INFO":
                metadata = data
            elif name == "pyproject.toml":
                # uv emits normalized TOML plus the byte-exact .orig.
                if json.dumps(tomllib.loads(data.decode()), sort_keys=True) != json.dumps(
                    tomllib.loads(expected[name].decode()), sort_keys=True
                ):
                    raise GateError("Changed project metadata in sdist.")
            elif data != expected[name]:
                raise GateError("Sdist differs from the tested source.")
    if required:
        raise GateError("Missing source distribution files.")
    return metadata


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


def _hashes(dist: Path, version: str, root: Path) -> dict[str, str]:
    wheel, sdist = package_paths(dist, version)
    project = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    patterns = (
        project.get("tool", {}).get("uv", {}).get("build-backend", {}).get("source-include", [])
    )
    sources = {
        file.relative_to(root).as_posix(): file.read_bytes()
        for pattern in [*patterns, "src/mcpbudget/**/*", "pyproject.toml", "LICENSE"]
        for file in root.glob(pattern)
        if file.is_file() and "__pycache__" not in file.parts and file.suffix != ".pyc"
    }
    if not {"LICENSE", "src/mcpbudget/__init__.py"} <= sources.keys():
        raise GateError("Missing required source files.")
    try:
        wheel_data = _wheel_metadata(wheel, version, sources)
        sdist_data = _sdist_metadata(sdist, version, sources)
        fields = _metadata(wheel_data, version)
        declared = project["project"]
        if (
            wheel_data != sdist_data
            or fields["Requires-Python"] != (declared["requires-python"],)
            or fields["Requires-Dist"] != tuple(sorted(declared.get("dependencies", [])))
            or fields["Provides-Extra"]
        ):
            raise GateError("Distribution metadata disagree with each other or the source.")
    except GateError:
        raise
    except (
        OSError,
        ValueError,
        csv.Error,
        tarfile.TarError,
        zipfile.BadZipFile,
        RuntimeError,
        EOFError,
    ):
        raise GateError("Cannot read distribution archives.") from None
    result: dict[str, str] = {}
    for path in (wheel, sdist):
        with path.open("rb") as stream:
            result[path.name] = hashlib.file_digest(stream, "sha256").hexdigest()
    return result


def _checksum_text(hashes: dict[str, str]) -> str:
    return "".join(f"{digest}  {name}\n" for name, digest in sorted(hashes.items()))


def _proof_bytes(root: Path, binding: Binding, dist: Path, proof: Path) -> dict[str, bytes]:
    verify_source(root, binding)
    receipt = _require_receipt(binding, proof)
    hashes = _hashes(dist, binding.version, root)
    manifest = {**_receipt(binding), "receipt_sha256": receipt, "artifacts": hashes}
    return {
        "release-manifest.json": (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode(),
        "SHA256SUMS": _checksum_text(hashes).encode(),
    }


def seal(root: Path, binding: Binding, dist: Path, proof: Path) -> None:
    for name, data in _proof_bytes(root, binding, dist, proof).items():
        with (proof / name).open("xb") as file:
            file.write(data)


def verify(root: Path, binding: Binding, dist: Path, proof: Path) -> None:
    for name, data in _proof_bytes(root, binding, dist, proof).items():
        path = proof / name
        if path.is_symlink() or not path.is_file() or path.read_bytes() != data:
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
