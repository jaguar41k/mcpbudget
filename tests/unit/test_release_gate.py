"""Verify release provenance with temporary Git refs and synthetic archive files."""

import base64
import hashlib
import io
import json
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path
from unittest.mock import patch

import pytest

from scripts import check_sdist
from scripts import release_gate as gate

ROOT = Path(__file__).resolve().parents[2]


def git(repo: Path, *args: str) -> str:
    return subprocess.check_output(["git", "-C", str(repo), *args], text=True).strip()


def commit(repo: Path) -> str:
    git(repo, "add", ".")
    git(
        repo,
        "-c",
        "user.name=Local Test",
        "-c",
        "user.email=test@example.invalid",
        "commit",
        "--quiet",
        "-m",
        "synthetic release fixture",
    )
    return git(repo, "rev-parse", "HEAD")


PROJECT = b'[project]\nname="mcpbudget-cli"\nversion="1.2.3"\nrequires-python=">=3.11"\n'
SOURCES = {"pyproject.toml": PROJECT, "src/mcpbudget/__init__.py": b"# module", "LICENSE": b"MIT"}
INFO = "mcpbudget_cli-1.2.3.dist-info/"
SDIR = "mcpbudget_cli-1.2.3/"


@pytest.fixture
def candidate(tmp_path: Path) -> tuple[Path, gate.Binding]:
    repo = tmp_path / "source"
    repo.mkdir()
    git(repo, "init", "--quiet")
    for name, data in SOURCES.items():
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    sha = commit(repo)
    git(repo, "update-ref", "refs/tags/v1.2.3", sha)
    return repo, gate.Binding("1.2.3", "refs/tags/v1.2.3", sha, "123-1")


def build_dist(dist: Path, control: str = "") -> None:
    dist.mkdir()
    metadata = (
        "Metadata-Version: 2.4\nName: mcpbudget-cli\nVersion: 1.2.3\nRequires-Python: >=3.11\n\n"
    )
    module = "mcpbudget/__init__.py"
    files = {
        INFO + "METADATA": metadata.encode(),
        INFO + "WHEEL": b"Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n",
        INFO + "entry_points.txt": b"[console_scripts]\nmcpbudget = mcpbudget.cli:app\n\n",
        INFO + "licenses/LICENSE": b"MIT",
        module: b"# module",
    }
    source = {**SOURCES, "pyproject.toml.orig": PROJECT}
    if control == "extra":
        files["extra.py"] = b""
    if control == "changed":
        files[module] = source["src/" + module] = b"other"
    if control == "omit":
        del source["src/" + module]
    if control == "metadata-only":
        files = {INFO + "METADATA": metadata.encode()}
        source = {}
    if control == "alias":
        files["mcpbudget/./__init__.py"] = b"# module"
    if control == "entry":
        files[INFO + "entry_points.txt"] = b"[console_scripts]\nmcpbudget = other:app\n"
    if control == "wrong-python":
        files[INFO + "METADATA"] = metadata.replace(">=3.11", ">=3.12").encode()
    if control != "missing":
        with zipfile.ZipFile(dist / "mcpbudget_cli-1.2.3-py3-none-any.whl", "w") as wheel:
            record = ""
            for name, data in files.items():
                digest = (
                    base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode()
                )
                record += f"{name},sha256={digest},{len(data)}\n"
                wheel.writestr(name, b"bad" if control == "digest" and name == module else data)
            if control == "wheel-duplicate":
                with pytest.warns(UserWarning):
                    wheel.writestr(module, b"# module")
            if control != "metadata-only":
                if control == "record-duplicate":
                    record += record.splitlines()[0] + "\n"
                wheel.writestr(INFO + "RECORD", record + INFO + "RECORD,,\n")
    if control == "version":
        metadata = metadata.replace("Version: 1.2.3", "Version: 1.2.2")
    if control in ("dependencies", "wrong-python"):
        metadata = metadata.replace(">=3.11", ">=3.12")
    source["PKG-INFO"] = metadata.encode()
    with tarfile.open(dist / "mcpbudget_cli-1.2.3.tar.gz", "w:gz") as sdist:
        for name, data in source.items():
            info = tarfile.TarInfo(SDIR + name)
            info.size = len(data)
            sdist.addfile(info, io.BytesIO(data))
            if control == "sdist-duplicate" and name == "src/" + module:
                sdist.addfile(info, io.BytesIO(data))
        if control == "link":
            link = tarfile.TarInfo(SDIR + "link")
            link.type = tarfile.SYMTYPE
            link.linkname = "pyproject.toml"
            sdist.addfile(link)


def successful(command: list[str], cwd: Path) -> int:
    return 0


def test_seal_verify_and_detect_hash_drift(
    candidate: tuple[Path, gate.Binding], tmp_path: Path
) -> None:
    repo, binding = candidate
    dist, proof = tmp_path / "dist", tmp_path / "proof"
    build_dist(dist)
    gate.test_source(repo, binding, proof, runner=successful)
    gate.seal(repo, binding, dist, proof)
    gate.verify(repo, binding, dist, proof)
    payload = json.loads((proof / "release-manifest.json").read_text())
    assert payload["binding"]["sha"] == binding.sha
    assert (
        payload["receipt_sha256"]
        == hashlib.sha256((proof / "tested.json").read_bytes()).hexdigest()
    )
    assert set(payload["artifacts"]) == {path.name for path in dist.iterdir()}
    assert len((proof / "SHA256SUMS").read_text().splitlines()) == 2
    with (dist / "mcpbudget_cli-1.2.3-py3-none-any.whl").open("ab") as wheel:
        wheel.write(b"changed after verification")
    with pytest.raises(gate.GateError, match="artifact hashes"):
        gate.verify(repo, binding, dist, proof)


def test_wrong_tag_version_or_wrong_commit(candidate: tuple[Path, gate.Binding]) -> None:
    repo, binding = candidate
    for version, ref, message in (
        ("1.2.3", "refs/tags/v1.2.4", "Tag must be"),
        ("1.2.3", "refs/heads/phase-two-test", "Tag must be"),
        ("1.2.4", "refs/tags/v1.2.4", "Project version"),
    ):
        with pytest.raises(gate.GateError, match=message):
            gate.verify_source(repo, gate.Binding(version, ref, binding.sha, "123-1"))
    with (repo / "pyproject.toml").open("a") as project:
        project.write("# test second revision\n")
    actual = commit(repo)
    with pytest.raises(gate.GateError, match="Checkout SHA"):
        gate.verify_source(repo, binding)
    with pytest.raises(gate.GateError, match="Tag points"):
        gate.verify_source(repo, gate.Binding("1.2.3", binding.ref, actual, "123-1"))


def test_release_requires_fresh_passing_checks(
    candidate: tuple[Path, gate.Binding], tmp_path: Path
) -> None:
    repo, binding = candidate
    dist, proof = tmp_path / "dist", tmp_path / "proof"
    build_dist(dist)

    def fail_pytest(command: list[str], cwd: Path) -> int:
        return 1 if "pytest" in command else 0

    with pytest.raises(gate.GateError, match="Required check pytest failed"):
        gate.test_source(repo, binding, proof, runner=fail_pytest)
    assert not (proof / "tested.json").exists()
    with pytest.raises(gate.GateError, match="test receipt"):
        gate.seal(repo, binding, dist, proof)
    gate.test_source(repo, binding, proof, runner=successful)
    with pytest.raises(gate.GateError, match="test receipt"):
        gate.seal(
            repo, gate.Binding(binding.version, binding.ref, binding.sha, "124-1"), dist, proof
        )
    receipt = proof / "tested.json"
    changed = json.loads(receipt.read_text())
    changed["checks"]["pytest"] = 1
    receipt.write_text(json.dumps(changed))
    with pytest.raises(gate.GateError, match="test receipt"):
        gate.seal(repo, binding, dist, proof)


@pytest.mark.parametrize(
    ("control", "error"),
    [
        ("missing", "exactly one wheel and sdist"),
        ("version", "metadata"),
        ("dependencies", "metadata"),
    ],
)
def test_bad_archive_pair(
    candidate: tuple[Path, gate.Binding], tmp_path: Path, control: str, error: str
) -> None:
    repo, binding = candidate
    dist, proof = tmp_path / "dist", tmp_path / "proof"
    build_dist(dist, control)
    gate.test_source(repo, binding, proof, runner=successful)
    with pytest.raises(gate.GateError, match=error):
        gate.seal(repo, binding, dist, proof)


def test_workflow_publish_has_success_and_hash_dependencies() -> None:
    flow = (ROOT / ".github" / "workflows" / "publish-pypi.yml").read_text(encoding="utf-8")
    assert "ref: $" + "{{ github.sha }}" in flow
    assert 'test "$checksums_sha" = "$EXPECTED_CHECKSUMS_SHA"' in flow.split("\n  publish:", 1)[0]
    assert "mypy-fixtures" in dict(gate.CHECKS)
    assert "needs: verify" in flow and "continue-on-error" not in flow
    assert "sha256sum --strict -c" in flow
    publish = flow.split("\n  publish:", 1)[1]
    assert "id-token: write" in publish
    assert "uv build" not in publish
    assert "needs.verify.outputs.receipt_sha" in publish
    assert '"$CHECKED_RECEIPT_SHA" proof/tested.json' in publish


@pytest.mark.parametrize(
    "control",
    [
        "wheel-duplicate",
        "sdist-duplicate",
        "alias",
        "link",
        "omit",
        "extra",
        "digest",
        "changed",
        "record-duplicate",
        "metadata-only",
        "entry",
        "wrong-python",
    ],
)
def test_invalid_contents(
    candidate: tuple[Path, gate.Binding], tmp_path: Path, control: str
) -> None:
    root, binding = candidate
    dist, proof = tmp_path / "dist", tmp_path / "proof"
    build_dist(dist, control)
    gate.test_source(root, binding, proof, runner=successful)
    with pytest.raises(gate.GateError):
        gate.seal(root, binding, dist, proof)
    assert not (proof / "release-manifest.json").exists()


@pytest.mark.parametrize(
    "control",
    [
        "receipt-duplicate",
        "manifest-duplicate",
        "manifest-float",
        "manifest-bool",
        "receipt-drift",
        "checksums-crlf",
    ],
)
def test_proof_bytes(candidate: tuple[Path, gate.Binding], tmp_path: Path, control: str) -> None:
    root, binding = candidate
    dist, proof = tmp_path / "dist", tmp_path / "proof"
    build_dist(dist)
    gate.test_source(root, binding, proof, runner=successful)
    gate.seal(root, binding, dist, proof)
    path = proof / ("tested.json" if control.startswith("receipt") else "release-manifest.json")
    data = path.read_bytes()
    if control == "checksums-crlf":
        path = proof / "SHA256SUMS"
        data = path.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
    elif control == "receipt-drift":
        data += b" "
    else:
        replacement = {"manifest-float": b'"pytest": 0.0', "manifest-bool": b'"pytest": false'}.get(
            control, b'"pytest": 1, "pytest": 0'
        )
        assert b'"pytest": 0' in data
        data = data.replace(b'"pytest": 0', replacement)
    path.write_bytes(data)
    with pytest.raises(gate.GateError):
        gate.verify(root, binding, dist, proof)


def test_required_pytest_cannot_be_filtered(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PYTEST_ADDOPTS", "-k test_pass")
    (tmp_path / "test_probe.py").write_text(
        "def test_pass(): pass\ndef test_required(): assert False\n"
    )
    assert gate._execute([sys.executable, "-m", "pytest", "-q"], tmp_path) == 1


@pytest.mark.parametrize("control", ["sdist-duplicate", "clean"])
def test_sdist_preflight_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, control: str) -> None:
    monkeypatch.setenv("PYTEST_ADDOPTS", "--collect-only")
    monkeypatch.setenv("PYTEST_PLUGINS", "synthetic")
    archive = tmp_path / "tiny.tar.gz"
    with tarfile.open(archive, "w:gz") as sdist:
        for name in ["pyproject.toml", "uv.lock"] + (["uv.lock"] if control != "clean" else []):
            sdist.addfile(tarfile.TarInfo("source/" + name))
    with patch.object(subprocess, "run") as runner:
        if control != "clean":
            with pytest.raises(ValueError):
                check_sdist.check(archive, offline=True)
            runner.assert_not_called()
        else:
            check_sdist.check(archive, offline=True)
            assert runner.call_count == 3
            for call in runner.call_args_list:
                assert not {"PYTEST_ADDOPTS", "PYTEST_PLUGINS"} & call.kwargs["env"].keys()


def test_mandatory_semantic_cases_cannot_be_filtered() -> None:
    assert "--require-semantic" in dict(gate.CHECKS)["pytest"]
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "--require-semantic",
            "tests/unit/test_semantic_oracle.py::test_pairwise_does_not_imply_joint",
        ],
        cwd=ROOT,
        env=check_sdist.test_environment(),
        capture_output=True,
        check=False,
    )
    assert result.returncode == 1 and b"Mandatory semantic tests" in result.stdout
