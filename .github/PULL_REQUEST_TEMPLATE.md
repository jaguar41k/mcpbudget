## Summary

Describe the problem solved and the minimal change made.

## Verification

- [ ] `uv lock --check` passed (refresh `uv.lock` only for intentional dependency changes)
- [ ] `uv run --locked ruff check .` and `uv run --locked ruff format --check .` passed
- [ ] `uv run --locked mypy` passed
- [ ] `uv run --locked pytest -q` passed (including new behavioral tests for this change)
- [ ] `uv build --no-sources` succeeded

## Security & measurement boundaries

- [ ] Discovery commands (`inspect`, `snapshot`, `diff`, `check`) never execute MCP tools
- [ ] Active calls require explicit `--allow-calls` and explicit `allowed_tools`
- [ ] No secrets, personal paths, credentials, raw tool definitions, or private server logs are included
- [ ] All benchmark numbers are measured (not estimated or fabricated), clearly labeled as estimated serialized tokens, and separate upstream vs. experimental runs
