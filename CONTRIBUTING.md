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
uv run --locked pytest -q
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

If [Gitleaks](https://github.com/gitleaks/gitleaks) is installed locally, scan staged changes before committing:

```sh
gitleaks git --staged --redact --no-banner
```

## Good places to start

If you are looking for a focused first contribution:

* **Onboarding UX:** Implement the proposed zero-config `mcpbudget demo` command ([docs/demo-command-proposal.md](docs/demo-command-proposal.md)) or a starter config generator (`mcpbudget init`).
* **Declarative response adapters:** Add well-tested, non-executable extraction adapters in `src/mcpbudget/assertions.py` for common structured or tabular MCP tool outputs.
* **Reproducible real-world benchmarks:** Contribute an isolated, synthetic-fixture benchmark harness under `benchmarks/` following [benchmarks/filesystem/](benchmarks/filesystem/README.md) and the candidate criteria in [docs/real-world-validation.md](docs/real-world-validation.md).
* **CI ergonomics:** Add a Markdown table / GitHub Actions job-summary output formatter for PR comments while keeping `--json` compact and machine-readable.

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
