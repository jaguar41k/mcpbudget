"""Verify release provenance with temporary Git refs and synthetic archive files."""

import io
import json
import subprocess
import tarfile
import zipfile
from pathlib import Path

import pytest

from scripts import release_gate as gate

ROOT = Path(__file__).resolve().parents[2]


def git(repo: Path, *args: str) -> str:
    return subprocess.check_output(["git", "-C", str(repo), *args], text=True).strip()


def commit(repo: Path) -> str:
    git(repo, "add", "pyproject.toml")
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


@pytest.fixture
def candidate(tmp_path: Path) -> tuple[Path, gate.Binding]:
    repo = tmp_path / "source"
    repo.mkdir()
    git(repo, "init", "--quiet")
    (repo / "pyproject.toml").write_text(
        '[project]\nname="mcpbudget-cli"\nversion="1.2.3"\n', encoding="utf-8"
    )
    sha = commit(repo)
    git(repo, "update-ref", "refs/tags/v1.2.3", sha)
    return repo, gate.Binding("1.2.3", "refs/tags/v1.2.3", sha, "123-1")


def build_dist(dist: Path, control: str = "") -> None:
    dist.mkdir()
    metadata = (
        "Metadata-Version: 2.4\nName: mcpbudget-cli\nVersion: 1.2.3\nRequires-Python: >=3.11\n\n"
    )
    if control != "missing":
        with zipfile.ZipFile(dist / "mcpbudget_cli-1.2.3-py3-none-any.whl", "w") as wheel:
            wheel.writestr("mcpbudget_cli-1.2.3.dist-info/METADATA", metadata)
    if control == "version":
        metadata = metadata.replace("Version: 1.2.3", "Version: 1.2.2")
    if control == "dependencies":
        metadata = metadata.replace(">=3.11", ">=3.12")
    archive_data = metadata.encode()
    with tarfile.open(dist / "mcpbudget_cli-1.2.3.tar.gz", "w:gz") as sdist:
        info = tarfile.TarInfo("mcpbudget_cli-1.2.3/PKG-INFO")
        info.size = len(archive_data)
        sdist.addfile(info, io.BytesIO(archive_data))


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
    assert "needs: verify" in flow and "continue-on-error" not in flow
    assert "sha256sum --strict -c" in flow
    publish = flow.split("\n  publish:", 1)[1]
    assert "id-token: write" in publish
    assert "uv build" not in publish
