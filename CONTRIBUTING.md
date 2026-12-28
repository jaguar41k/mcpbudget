# Contributing to MCPBudget

Start with the [architecture decisions](docs/architecture.md), [security boundary](SECURITY.md), and [research context](docs/research.md). Keep pull requests small, focused, and backed by behavioral tests or reproducible local measurements.

## Local development setup

Requires Python 3.11+ and [uv](https://docs.astral.sh/uv/). Run from the repository root:

```sh
uv sync --locked
uv run --locked python -c "import tiktoken; tiktoken.get_encoding('o200k_base'); tiktoken.get_encoding('cl100k_base')"
uv lock --check
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked mypy
uv run --locked pytest -q --require-semantic
uv run --locked mcpbudget demo --json
uv run --locked mcpbudget inspect -c examples/demo.toml --json
uv run --locked mcpbudget check -c examples/demo.toml --baseline examples/baseline.json --json
uv run --locked mcpbudget benchmark -c examples/workload.toml --allow-calls --revision baseline --json
uv build --no-sources
uv run --locked python scripts/check_sdist.py dist/*.tar.gz
```

The source distribution includes the test suite, test fixtures and the local
example modules it imports. The wheel contains only the installed MCPBudget
package. The sdist check extracts a fresh tree, removes inherited Python
import paths and uses a separate environment. Use a single newly built
archive, not a directory with old distributions.

### Shortest locked regression checks (Phase 5.0–5.2 baseline)

To quickly verify that `v0.2.0` CLI interfaces, JSON/CSV contracts, fingerprints,
structural vs. `exact_records` substitution controls, verification transparency
(`--explain`), and live/offline parity stay intact before running the full
`--require-semantic` matrix:

```sh
uv lock --check
uv run --locked ruff check . && uv run --locked ruff format --check . && uv run --locked mypy
uv run --locked pytest -q tests/unit/test_phase523_coverage.py tests/unit/test_phase522_fields.py tests/unit/test_phase521_scope.py tests/unit/test_phase52_markdown.py tests/unit/test_phase5_interface_baseline.py tests/unit/test_phase5_verification_transparency.py tests/integration/test_phase5_regression_baseline.py tests/integration/test_phase5_cli_snapshots.py tests/integration/test_phase5_explain_cli.py
uv run --locked mcpbudget workload plan -c examples/workload-gate.toml --strict --json
uv run --locked mcpbudget workload plan -c examples/workload-gate.toml --strict --explain
uv run --locked mcpbudget workload check -c examples/workload-gate.toml --strict --allow-calls --baseline examples/workload-gate-baseline.json --json
```

Before reporting completion or preparing a release candidate, run the full check
list above including `pytest -q --require-semantic`, `mypy -p scripts`,
`mypy benchmarks/filesystem/generate_fixtures.py`, and `tests/unit/test_release_gate.py`.
For the composed-coverage oracle, run
`MCPBUDGET_EXTENDED=1 uv run --locked pytest -q tests/unit/test_phase523_coverage.py --hypothesis-show-statistics`.
Run `tests/integration/test_phase523_live.py` for local SDK and offline replay controls.
Phase 5.3 requires `tests/unit/test_demo.py` and `tests/integration/test_demo_cli.py`,
including the independent ordinary-workload reference and actual empty-folder
entry point. `scripts.release_smoke` also checks the demo in each separately
installed distribution. Prefetch the public tokenizer data before offline tests;
see [demo-command.md](docs/demo-command.md).

If [Gitleaks](https://github.com/gitleaks/gitleaks) is installed locally, scan staged changes before committing:

```sh
gitleaks git --staged --redact --no-banner
```

## Good places to start

If you are looking for a focused first contribution:

* **Onboarding UX:** The zero-config `mcpbudget demo` is implemented in the Phase
  5.3 review candidate. Evaluate the documented experience after independent
  acceptance; a starter config generator (`mcpbudget init`) is not part of this phase.
* **Declarative response adapters:** Add well-tested, non-executable extraction adapters in `src/mcpbudget/assertions.py` for common structured or tabular MCP tool outputs.
* **Reproducible real-world benchmarks:** Contribute an isolated, synthetic-fixture benchmark harness under `benchmarks/` following [benchmarks/filesystem/](benchmarks/filesystem/README.md) and the candidate criteria in [docs/real-world-validation.md](docs/real-world-validation.md).
* **CI ergonomics:** Test the [Job Summary recipe](docs/workload-planning.md#github-actions) with local, synthetic workloads and report hard-to-read comparisons.

## Contribution guidelines

* **Synthetic local fixtures only:** Integration tests spawn local stdio processes and bind temporary loopback HTTP ports (`127.0.0.1`). Never point automated tests at hosted services or external APIs.
* **Preserve security boundaries:** Discovery commands (`inspect`, `snapshot`, `diff`, `check`) must never invoke tools. Active tool calls must require both `--allow-calls` and an explicit allowlist.
* **Measurement stability:** Changes to canonical JSON normalization or snapshot/baseline formats require an explicit format-version bump and tests showing the exact delta.
* **Lockfile hygiene:** Update `uv.lock` via `uv lock` only for intentional dependency or package-version changes.
* **Honest reporting:** Clearly separate estimated serialized tokens from provider-reported billing usage, and never attribute local experimental patches to upstream MCP server maintainers.

## Release checklist

- [ ] Verify PyPI package name availability and similarity collisions before upload.
- [ ] Run Gitleaks across working tree, staged diff, and repository history; confirm zero personal paths or secrets.
- [ ] Confirm cross-platform CI (`ubuntu-latest`, `macos-latest`, `windows-latest`) passes on the release commit.
- [ ] Verify clean-environment installation from both built wheel (`.whl`) and source distribution (`.tar.gz`).
- [ ] Confirm GitHub Private Vulnerability Reporting is enabled on the repository (see [SECURITY.md](SECURITY.md)).
- [ ] Verify release notes, artifact contents, version, and SHA-256 checksums, and obtain explicit owner approval before tagging or publishing.


### Release workflow trust boundary

Use the manual Publish to PyPI workflow only after an approved version,
reviewed commit and release tag. The selected ref must be `refs/tags/vX.Y.Z`,
not a branch. `expected_version` and `pyproject.toml` must match the tag. The
workflow checks out the dispatch SHA, peels the tag to the same commit, runs
mandatory checks before building, and smoke-tests those exact dist files.
Build both distributions from the checked tag in an empty output directory
using uv 0.13.7. From that directory, run
`LC_ALL=C shasum -a 256 *.whl *.tar.gz | sort -k2 | shasum -a 256`
and supply the resulting hex digest as `expected_checksums_sha`. Verification
stops on any difference from the reviewed bytes. Do not start a dispatch for a local dry run.

The unprivileged job retains its source test receipt, SHA-256 manifest and
the two distributions. The PyPI job only downloads artifacts from the same
verified attempt and checks the workflow SHA, manifest and both files again.
It does not rebuild or use PyPI API secrets. PyPI Trusted Publishing and the
`pypi` environment remain the only publishing configuration. Re-run all jobs
for a new attempt; a publish-only retry does not reuse an old proof.

Mandatory source and unpacked tests discard inherited `PYTEST_*` settings.
Keep the locked environment and source trusted. Use a fresh private directory
for the exact generated proof files. The manifest binds the canonical
`tested.json` bytes and both archive hashes to the run. The publish job
checks the three proof digests again before checking both distributions.
Editing or reformatting proof files invalidates them.

The release gate targets this project's pinned uv layout. It checks unique
archive paths, the source include list, source bytes, normalized project
metadata, the console entry point, wheel RECORD and dependency metadata.
Review the gate when changing the build backend, layout or dependency syntax.
These checks assume a stable workspace and trusted runner. They cannot
authenticate fabricated receipts or replace independent CI approval.

The workflow does not attest cross-platform matrices or validate GitHub
tag protection and environment review rules. Maintain those independently.
Older refs containing a different version of the workflow do not acquire this
gate retroactively.

Use uv **0.13.7** for release builds, matching the workflows. Record
`uv --version` and use Python 3.12. Preserve executable modes when extracting
the source, especially benchmarks/filesystem/reproduce.sh. Build twice in
separate clean exports, compare both archives byte for byte and record SHA-256
with `sha256sum` or `shasum -a 256`. Other uv versions can change the wheel
generator field and RECORD. Never replace the tested archives after sealing.

To check local archives without a release tag, build outside the source tree
and test those files without opening a GitHub run:

```sh
out="$(mktemp -d)"
uv build --no-sources --no-create-gitignore --out-dir "$out"
uv run --locked python -m scripts.release_smoke "$out" --version 0.4.0
uv run --locked python scripts/check_sdist.py "$out"/*.tar.gz
```
