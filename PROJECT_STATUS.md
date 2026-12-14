# MCPBudget project status

Updated 2026-12-15. The active milestone is the local 0.1.1 corrective
candidate on `hotfix/correctness-v0.1.1-final`, based on `7e28eee`.
Independent review and the owner's decision are pending. Nothing has
been published, tagged, merged or pushed during recovery.

## Targeted follow-up to bdb6a0d

B1 reserves Unicode aliases with NFD before and after case folding and
protects directories and links to directories before writing. B2 groups
effective projections after resolving each size, including manifest rules.
It rejects provable count and record conflicts before server startup.
Format 2 and its fingerprints are unchanged.

Seven CLI regressions failed with the earlier wheel and passed with the
replacement. The original 25-pair compatibility matrix, fresh live and
offline controls, budget changes and aggregate mutations reproduced their
expected decisions. Historical Filesystem outputs remain byte-identical.
Filesystem alias rules, concurrent changes and the limits of shared
projection checks are documented in SECURITY.md and docs/workload-contract.md.

## Correctness boundary

The independent retest supersedes earlier claims of workload compatibility.
[Format 2](docs/workload-contract.md) jointly versions the assertion and
extraction engines. **All format 1 baselines and candidates must be
regenerated**, even with matching fingerprints. Invalidate old CI caches.
The [migration guide](docs/workload-migration.md) includes a draft public
notice and a negative control for operators.

* N1–N4 cover stale flags, ambiguous line parsing, predicate composition
  and evidence verified per measured trial. Offline checking re-evaluates
  budgets from trusted metrics. It cannot authenticate files or re-run
  assertions on missing response bodies.
* N5 uses strict decoded values, including finite binary64 and signed
  floating zero. Different decimal spellings can decode identically.
* N6 conservatively reserves case- and normalization-equivalent destinations.
  N10 validates arguments and page overlays. N11 binds the allowlist,
  repetitions and warmups and reports both measurement methods.
* N7–N9 and the other feature-branch work remain outside this hotfix.

## Local verification

* Verified both independent archives and reused the original synthetic
  legacy files. All 24 version pairs containing old evidence returned 2.
  The fresh boolean/integer mismatch returned 1 live and offline. Correct
  controls returned 0. Tightening and restoring budget policy gave 1 and 0.
* Repeated Filesystem measurements across three pinned upstream configurations
  and the local compact experiment in isolated Docker containers. The 140
  scenario-size cells matched historical byte, token and record metrics.
  All 700 new measured trials met the configured text contracts. The
  historical research files remain unchanged.
* Locked pytest passed on macOS with Python 3.11.15, 3.12.16, 3.13.12
  and 3.14.6. Ruff, strict mypy, lock verification, bundled CLI controls,
  Bandit, Gitleaks and locked dependency audits against PyPI and OSV passed.
  Wheel and sdist passed strict metadata checks.

## Before any release

Independent review, remote cross-platform CI, final artifact verification
and explicit owner approval remain outstanding. Publish the known issue
only with approval. Recommend yanking 0.1.0 only after a verified replacement
is published. No automatic release action is authorized.

Configured arguments remain in workload JSON. Use synthetic values.
SDK buffering before validation still needs process limits. See
[SECURITY.md](SECURITY.md). A digest-only argument format is deferred.
