# MCPBudget project status

## 0.4.0 · Explain measured differences

* Integrated the independently accepted [Explain](docs/explain-cost.md)
  changes on the 0.3.0 base. The optional observer measures the same calls
  in one or two encodings. Offline review needs no server or vocabulary.
* The corrective review closed all three findings on policy applicability,
  JSON feasibility and SDK serialization. On macOS with Python 3.12 the
  reviewed source passed 1,646 tests with two platform skips before the
  version bump. Focused installed-package checks passed on MCP SDK 2.3.0
  and 2.4.1. The schema-specific 2.3.0 test skips on 2.4.1.
* The first versioned CI run exposed a macOS cache mismatch in the
  network-disabled test peer. It now receives the parent tokenizer cache
  explicitly, including the default under the parent's temporary directory.
  All three local reproductions passed after the fix. The legacy fixture
  also uses UTF-8 bytes for stdio under redirected Windows code pages.
  The peer now creates its asyncio loop before installing the network
  guard so that the Windows loop can initialize its wakeup socket pair.
  A regression covers startup and checks that connection and DNS events
  are still blocked when serving. These changes affect test code only.
* The dependency lock changes only the project version. Regenerate strict
  A/B evidence after upgrading. Existing Format 2 compatibility rules apply.
  Release approval requires the versioned commit's platform and packaging checks.

## 0.3.0 · Verified A/B and catalog stability

* The CLI includes [Verified A/B](docs/verified-ab.md), [catalog stability](docs/catalog-stability.md),
  the [standalone demo](docs/demo-command.md) and workload Markdown summaries.
  The experimental dual-encoding Explain lab was outside the 0.3.0 distribution.
* Independent macOS validation of the corrected implementation passed 1,427
  tests with one Linux-specific skip. Both pre-release and versioned wheels
  passed the 43-case paired comparison matrix. The versioned rehearsal passed
  42 version checks and clean wheel and sdist smoke tests.
* Per-trial byte bounds and joint JSON-path checks reject inconsistent evidence.
  These checks assume trusted input artifacts. A strict A/B pair requires a
  matching producer version. Ordinary Format 2 compatibility is unchanged.
* On the integrated release branch both macOS suites passed 1,427 tests
  with one Linux-only skip. The first Ubuntu CI run exposed terminal styling
  inside help option names. All six affected assertions failed locally with
  forced formatting and passed after stripping only SGR codes in the tests.
  The Linux 3.12 job runs the full suite twice, so the verification timeout
  now allows 60 minutes. The publishing step still has its original limit.
* The first Windows matrix exposed a redirected legacy code page in workload
  explanations and a demo owner check that assumed direct launches. The CLI
  writes UTF-8 reports and the demo permits one verified Python launcher in
  a Windows venv. Targeted tests cover these paths before the full matrix.
* [0.3.0](https://github.com/jaguar41k/mcpbudget/releases/tag/v0.3.0)
  shipped on [PyPI](https://pypi.org/project/mcpbudget-cli/0.3.0/).
  The final macOS source and sdist runs each passed 1,434 tests with two
  platform-specific skips. All 14 [tag CI jobs](https://github.com/jaguar41k/mcpbudget/actions/runs/52108542689) passed.
* The [Filesystem 2.6.0 benchmark](README.md#filesystem-benchmark) covers
  the released `--compact-tree` flag. Both synthetic trees passed the record
  checks, and both missing-entry controls failed as expected.
  Independent use in external projects is still being evaluated.

## Development history

The following entries describe earlier milestones at the time of each review.

## Phase 6 · Catalog stability (integrated locally, unreleased)

* Integrated the independently reviewed Corrective-01 snapshot over the
  Phase 5.3.1 working tree. The published 0.2.0 package does not contain
  this command. Version, dependencies, lock and hosted workflows are unchanged.
* The [stability command](docs/catalog-stability.md) compares complete
  SDK-visible catalogs across fresh stdio processes and repeated lists
  within each process. It never calls tools. Order is observed before the
  sorting used by ordinary discovery measurements.
* Corrective-01 closed IA6-01 through IA6-04. The independent macOS review
  passed 1,159 tests with one Linux-only skip. The two local filesystem
  and memory pilots exercised discovery only.
* The integration closes C1-01 and C1-02 in the shared report validator.
  Complete observations must fit the total deadline within clock tolerance.
  Equal names and definitions require equal canonical byte charges per walk.
  Unfinished work and changed definitions retain their separate semantics.
  The focused checks first reproduced six failures, then passed all 12
  cases on macOS with Python 3.12. Ruff and mypy passed locally.
* Keep native Windows, hosted CI and external user validation distinct
  from local verification. No release or publication has been performed.

## Phase 5.3.1 · Demo evidence and process lifetime (local corrective candidate)

* The supplied, independently reviewed 5.3 snapshot is the sole source base.
  The independent review accepted the demo with two non-blocking findings.
* Reproduced both findings: a warm-cache CLI that is the actual PID 1 of an
  unprivileged Linux PID namespace was rejected, and an altered raw comparison
  size could be hidden by plan-derived explanation. The narrow fixes admit a
  real matching PID 1 while rejecting mismatched or nonpositive direct-parent
  identities, and bind each raw comparison row to the plan and both artifacts
  before generating an observation. Integer size mismatches return 1;
  malformed or missing sizes return 2.
* The initial 44 focused regressions pass; the independent 81-perturbation
  oracle now rejects all altered inputs, with the original control accepted.
  See the separate 5.3.1 review bundle for final distribution and lifecycle
  evidence. No ordinary engine, CLI schema, dependency, lockfile, release
  configuration or package version (0.2.0) changes.
* Independent re-acceptance and publication are not performed by this local
  corrective candidate. Phase 5.4 and 6 remain out of scope.

## Phase 5.3 · Standalone demo (local candidate)

* Started from the independently accepted Phase 5.2.3 source snapshot, not the
  live repository. Its 697-test semantic series, 44 unchanged external tests
  and 39 saved compatibility pairs passed here before product changes.
* Added a fixed synthetic `mcpbudget demo` command with real SDK stdio execution,
  strict workload planning, Format 2 measurement and ordinary comparison. The
  four examples separate correctness from growth, show observed reasons and
  preserve the limits of `listed_fields`. Demo status is a separate self-check;
  the ordinary decision engine, serialized formats and dependencies are unchanged.
* Local focused decision/CLI tests, independent workload controls, installation,
  isolation and mutation evidence are documented in the Phase 5.3 review bundle.
  See [demo-command.md](docs/demo-command.md) for the documented interface.
* Package version 0.2.0 is retained. Independent acceptance, a user pilot,
  hosted CI and a future release are not completed here. Phase 5.4 and 6 remain
  outside this candidate. No repository integration, commit, tag or publication.

## Phase 5.2.3 · Composed order and field evidence (local corrective candidate)

* Work is confined to the supplied Phase 5.2.2 snapshot. The original 37 independent
  tests passed, and all seven CX-522-01…04 semantic counterexamples reproduced on the
  exact previous wheel using Linux x86_64/Python 3.12.16 and MCP SDK 2.3.0.
* A value-free order certificate now describes joint ordered ID and typed record
  constraints, after subtracting implied global predicates. Partial position matches,
  repeated-ID sequences, indistinguishable rules and fully distinguished positions
  are separate. Listed-field and constant boundaries stay visible for every role.
* The independent finite reference tests enumerate actual row permutations and check
  the engine and report claims separately, with explicit controls for strict types,
  missing keys, repeated IDs and overlapping predicates. 4,000 valid plus 300
  contradicting generated input examples passed the extended profile, along with
  finite and targeted cases. Final distribution tests and evidence are in the
  separate Phase 5.2.3 review archive.
* No change to decision semantics, evidence identity, serialized formats, dependencies,
  CLI flags or package version 0.2.0. No project commit, push, tag or publication.
  Independent acceptance and hosted CI remain open.

## Phase 5.2.2 · Composed field evidence

* Reproduced all five failing tests from the 5.2.1 audit. Cost notes now
  distinguish ID constraints from other values across constant and record
  rules, including partially blank templates. The summary describes verified
  order and the limits of constant-only rules on either projection.
* Added explicit regression cases and a mandatory generated composition test.
  The initial 106 focused checks passed locally. Distribution and rerun
  evidence is recorded separately in the Phase 5.2.2 review bundle.
  No changes to the decision engine, serialized format or package version.
  Independent acceptance and hosted CI remain open. No publication.

## Phase 5.2.1 · Scope of workload evidence

* Reproduced the 5.2 count-only, truncated primary and secondary, and
  expected-ID examples. Both report surfaces now qualify verified counts,
  expected IDs, other fields and missing completeness rules for each role.
  Cost notes remain visible in collapsed Markdown. Absolute caps do not
  imply a growth limit. No changes to decisions, artifacts or fingerprints.
* 108 focused tests passed on macOS arm64 with Python 3.12.16, including
  40 new cases. All six original IA regression tests passed locally.
  The trial-range property is now mandatory under `--require-semantic`.
* See the Phase 5.2.1 review bundle for the full rerun and installation
  evidence. Independent acceptance and hosted CI remain open. Local build
  version 0.2.0 retained. No release or publication.

## Phase 5.2 · Workload check PR summaries

* Phase 5.1.3 passed independent review. Addressed the two remaining
  presentation notes on a single full empty object and unknown errors
  with recorded page counts. No budget or correctness rule changed.
* Added atomic `workload check --markdown PATH` and a read-only Actions
  Job Summary recipe. Decisions, costs and coverage reuse the explanation
  model. The adapter checks both CLI status and fresh artifacts.
* Local development on macOS, Python 3.12.16. The 17 focused renderer,
  evidence and CI adapter cases passed. Hosted cross-platform CI and
  independent acceptance remain open. No version bump or publication.

## Phase 5.1.3 · Verification evidence and cost notes

* Addressed AUD-01 through AUD-09 in the explanation layer. Projection
  status follows property evidence. All directions of token change share
  the primary coverage and secondary summary. Expected empty counts,
  indistinguishable order, mixed trials and unknown errors stay explicit.
* Added raw comparison metadata and counts for reuse without parsing text.
  No changes to the decision engine, saved formats or package version.
* The unchanged independent suite reproduced 10 failures on 5.1.2. The
  25 new regression cases passed locally on Python 3.12.16, including a
  seeded coherence test now required by `--require-semantic`. See the
  Phase 5.1.3 review bundle for the full reruns and distribution checks.
* Independent acceptance completed before Phase 5.2. Local distributions
  retain the development version 0.2.0.

## Phase 5.1.2 · Consistent verification summaries

* F5. Token reduction notes use the combined baseline and current state of
  each secondary projection. They distinguish insufficient evidence from a
  verified projection and identify explicitly expected empty results.
* F6. Cost notes use the effective limits already displayed in the budget
  section. An unbounded successful check explicitly says no token limits
  were configured, including when a response grows.
* Empty primary trials are scoped to at least one observation. Order claims
  cover only positions constrained by the contract. The comparison engine,
  exit codes, fingerprints, artifact formats and default CLI are unchanged.
* Added 13 test cases and strengthened the partial-template regression.
  All 14 focused checks passed on Python 3.12.16, including live/offline
  comparisons. Ruff, mypy and extended semantic properties passed locally.
  See the Phase 5.1.2 review bundle for the full verification logs.
* Independent review and hosted CI remain outstanding. Phase 5.2 has not
  started. The existing 0.2.0 package version is for local validation only.

## Phase 5.1.1 · Verification Transparency Corrective Pass (F1–F4 accepted)

* Corrective pass after the Phase 5.1 independent audit (findings F1–F4,
  audit archive SHA-256 `0600563accae99c5e84c6a4d40aedd0e2554bc05c947b58250ec738fc830af4d`).
  All fixes live inside `src/mcpbudget/_transparency.py` with zero changes to
  `assertions.py`, `suite.py`, `_plan_report.py`, `cli.py`, `pyproject.toml`,
  `uv.lock`, `scripts/`, `examples/`, `.github/`, artifact schemas,
  fingerprints, or exit codes.
* Closed **F1 (Blocking)**: separated predicate configuration from actual
  field-value coverage (`_ValueCoverage`). Empty `expected_values = {}` and
  all-empty `exact_records = [{}, ...]` under `listed_fields` now report
  `insufficient_evidence` (never `verified`) and never claim verified field
  values on token reductions; partially empty templates report explicit partial
  coverage (`N/M templates constrain fields`); `mode=full` distinguishes exact
  empty key-set verification (`{}`) from field-value comparisons.
* Closed **F2 (Blocking)**: replaced 6-significant-digit `:g` formatting with
  lossless integer and shortest round-trip float limit formatting matching
  `suite.py`'s `Fraction(str(limit))` (distinguishing `37.999999` vs `38.0`,
  `29.499999` vs `29.5`, `33.333333` vs `33.333334`, and large integers without
  rounding or scientific truncation), showing exact numerator/denominator
  ratios and explicitly marking rounded 2-decimal displays on both passing and
  failing boundaries.
* Closed **F3 (Medium)** and **F4 (Recommended)** + `mixed` locality polish:
  scoped `[not_configured]` descriptions to neutral standalone-rule statements
  without contradicting adjacent active rules; implemented per-trial error
  attribution in `_transparency.py` so proven clean-extraction failures (e.g.
  trial 1 `missing_fields`) remain `failed` while extraction-failed trials
  (e.g. trial 2 `extract:missing_path` + side-effect `count`) report
  indeterminacy without misattributing side-effect `count` failures; prefixed
  passing rows inside a failing multi-size check with
  `Row-only (overall check FAILED):`.
* Added 4 unit regression tests (`tests/unit/test_phase5_verification_transparency.py`)
  and 1 end-to-end real-CLI regression test (`tests/integration/test_phase5_explain_cli.py`)
  covering F1–F4, close float/percent boundaries, empty/partial/full rules, and
  mixed multi-size locality.
* Local validation on macOS ARM64 (`uv 0.13.7`): `542 passed` (`537` Phase 5.1
  + `5` Phase 5.1.1, all 15 mandatory semantic tests executed) on the first
  attempt across Python 3.11.15 (`285.69s`), 3.12.16 (`290.47s`), 3.13.12
  (`317.91s`), and 3.14.6 (`333.02s`). `test_release_gate.py` `29 passed`;
  extended Hypothesis `3 passed` (`6,000/6,000`); `uv lock --check`, Ruff,
  format, `mypy`, `git diff --check`, `check_cli.py` (`10/10 OK`), P3
  `extra.py`/`strict.py`, reproducible wheel/sdist builds, `twine check --strict`,
  `release_smoke`, `check_sdist` (`542 passed` from unpacked sdist), and clean
  wheel install verification (including byte-identical `probes.py` and
  `boundaries.py` outputs from source and wheel) all pass.
* **Status & outstanding risks:** `READY FOR INDEPENDENT REVIEW`. Package
  version remains `0.2.0` (development candidate; not for publication under
  `0.2.0`). Native Linux x86_64, Windows hosted CI, and Phase 5.2–5.4 remain
  outstanding. No Git commit, push, tag, or publication performed.

## Phase 5.1 · Verification Transparency (corrective pass requested)

* Implemented opt-in `--explain` text mode for `workload plan` and
  `workload check` on top of accepted Phase 5.0.1 (`v0.2.0` base
  `26538bd385247986f1d3ce7c794d9901383bbb35`, package version unchanged at
  `0.2.0`, zero changes to `pyproject.toml`, `uv.lock`, `scripts/`, `examples/`,
  or `.github/`).
* Added a shared internal presentation layer (`src/mcpbudget/_transparency.py`)
  and single-compile plan helper (`_plan_report.compile_report`) wired into
  `src/mcpbudget/cli.py`:
  * Reuses `WorkloadExecutionPlan`, `_plan_report` check descriptors, verified
    format-2 `WorkloadBaseline` trials, and `suite.compare_workloads` verdicts
    with zero duplicate assertion or budget computation.
  * Distinguishes `configured`, `not_configured`, `verified`, `failed`, and
    `insufficient_evidence` across every scenario, size, and primary/secondary
    projection. `workload plan --explain` emits configuration intent only;
    `workload check --explain` produces byte-identical live and offline reports,
    marks per-record predicates `insufficient_evidence` after extraction
    failures, on 0-record results, or on combined order/value errors, qualifies
    token reductions by verified properties, and refuses verified savings on
    failed assertions or invalid baselines.
  * Rejects `--explain` combined with `--json` (including inherited top-level
    and group-level `--json`) with exit `2` and the standard JSON error envelope
    before reading configs, spawning servers, or writing outputs. Never exposes
    commands, URLs, resolved arguments, manifest contents, expected values, or
    response bodies.
* Closed optional P3 audit note: enforced strict duplicate-key and non-finite
  constant rejection at any nesting depth in test JSON parsers
  (`tests/integration/test_phase5_cli_snapshots.py`,
  `tests/integration/test_phase5_regression_baseline.py`), verified with
  `extra.py` (`empty`/`typed`/`duplicate` all exit `1`) and `strict.py`.
* Added 10 unit transparency tests (`tests/unit/test_phase5_verification_transparency.py`),
  7 end-to-end CLI `--explain` tests (`tests/integration/test_phase5_explain_cli.py`),
  and 5 duplicate-key/non-finite parser tests, plus updated [docs/guide.md](docs/guide.md),
  [docs/workload-planning.md](docs/workload-planning.md), and [CONTRIBUTING.md](CONTRIBUTING.md).
  All `v0.2.0` default CLI snapshots (`10/10` passing, exit-1, exit-2) and
  `probes.py` remain byte-for-byte unchanged without `--explain`.
* Local validation on macOS ARM64 (`uv 0.13.7`): `537 passed` (`515` Phase 5.0.1
  + `22` new, all 15 mandatory semantic tests executed) on Python 3.11.15
  (`295.08s`), 3.12.16 (`328.47s`), 3.13.12 (`324.21s`), and 3.14.6 (`351.74s`
  rerun after one transient 60s subprocess timeout during an unattended 25-minute
  sequential run; initial failure log preserved). `test_release_gate.py`
  `29 passed`; extended Hypothesis `3 passed` (`6,000/6,000`); `uv lock --check`,
  Ruff, format, `mypy` (source, `scripts`, fixture generator), `git diff --check`,
  reproducible wheel/sdist builds, `twine check --strict`, `release_smoke`,
  `check_sdist` (`537 passed` from unpacked sdist), and clean wheel install
  checks all pass.
* **Status & outstanding risks:** `READY FOR INDEPENDENT REVIEW`. Native Linux
  x86_64, Windows hosted CI, tracking occasional stdio subprocess timeouts on
  loaded/idle hosts, and Phase 5.2–5.4 remain outstanding. No Git commit, push,
  tag, or publication performed.

## Phase 5.0.1 · Regression Safety Corrective Pass (accepted)

* Corrective pass after the Phase 5.0 independent audit (`READY AFTER MINOR
  FIXES`, findings F1–F3). Base `v0.2.0`
  (`26538bd385247986f1d3ce7c794d9901383bbb35`) preserved with zero changes to
  `src/mcpbudget/`, `pyproject.toml`, `uv.lock`, `scripts/`, `examples/`, or
  `.github/`. Pre-existing Phase 5 planning documents remain intact.
* Closed **F1 (Medium)**: added pinned `v0.2.0` real-CLI snapshot fixture
  (`tests/fixtures/cli_v020_baseline.json`) and 14 real-CLI subprocess
  regression tests (`tests/integration/test_phase5_cli_snapshots.py`) covering
  exact text and JSON stdout (with no new flags) for `workload plan`, `run`,
  `check` (live and offline), and `diff`, plus exit-1 error text/JSON,
  exit-2 non-pass errors, and second-trial channel divergence (`trial2`).
  Proven empirically to detect `json` (`4 failed`), `text` (`4 failed`), and
  `both` (`6 failed`) `cli.py` mutations while passing `14/14` on unmodified
  code.
* Closed **F2 (Low)** and **F3 (Low)**: fixed the `$PWD` restore command in
  the Phase 5.0.1 review `Reproduce-RU.md` (`KIT="$PWD"` before `cd`), added
  unconditional `baseline_tokens == current_tokens` / `delta_tokens == 0`
  assertions (and `delta_bytes == 0` for `value_sub`) to A04/A05 in
  `tests/integration/test_phase5_regression_baseline.py`, aligned `DECISIONS.md`
  D2, and updated [CONTRIBUTING.md](CONTRIBUTING.md).
* Local validation on macOS ARM64 (`uv 0.13.7`): `515 passed` (`478` baseline +
  `23` Phase 5.0 + `14` Phase 5.0.1, all 15 mandatory semantic tests executed)
  on each of Python 3.11.15, 3.12.16, 3.13.12, and 3.14.6;
  `test_release_gate.py` `29 passed`; extended Hypothesis `3 passed`
  (`6,000/6,000`); `uv lock --check`, Ruff, Ruff format, `mypy` (source,
  `scripts`, and fixture generator), `git diff --check`, reproducible wheel
  (byte-identical to published `v0.2.0`) and sdist builds, `release_smoke`,
  `check_sdist` (`515 passed` from unpacked sdist), and `twine check --strict`
  all pass.
* **Status & outstanding risks:** `READY FOR INDEPENDENT REVIEW`. Independent
  re-acceptance on Linux x86_64, Windows hosted CI, and Phase 5.1–5.4
  implementation remain outstanding. No Git commit, push, tag, or publication
  performed.

## Phase 5 · planning after the 0.2.0 release

[MCPBudget 0.2.0](https://pypi.org/project/mcpbudget-cli/0.2.0/) was published
on 21 December 2026 from [the release tag](https://github.com/jaguar41k/mcpbudget/releases/tag/v0.2.0).
The release CI matrix passed. The tag run required one Windows 3.12 retry
after a subprocess timeout. Track recurrence without weakening checks.

A [local comparison with Inspector 2.20.0](docs/inspector-comparison.md) found
that successful calls can return fewer items or consume more tokens. Both
tools needed an explicit value check to reject a same-size substitution.
A [follow-up audit](docs/competitors-ru.md) exercised mcp-context-budget
0.4.0, mcp-size 0.4.0, Python mcp-testbench 0.4.0 and mcpcost 0.3.6 on
synthetic data. MCPBudget matched live and offline outcomes for five response
variants with explicit expected values. Two equal-token substitutions passed
the weaker contract. This is a reporting risk even when the verdict is correct.

The [Phase 5 proposal](docs/phase-5-spec-ru.md) puts check explanations and PR
summaries before a standalone demo. The [roadmap](ROADMAP.md) keeps paired
experiments ahead of multi-tokenizer analysis. Pilot demand, user experience
and an independent second workload remain open. No implementation or release
is part of this planning update. Historical milestones follow.

## Strict Workload Planning Phase 3.3 (local validation)

* Phase 3.2 input on f72cf5f preserved. The bounded model reproduced 731
  false accepts in 3,045 combinations with a complete collection. A partial
  constraint on another key or two incompatible ID sequences could slip
  through preflight. The corrected planner matched every case in this corpus
  and all 41,472 original pairs. See [validation limits](docs/semantic-validation.md).
* CI, source release checks and sdist tests require execution of the oracle
  and seeded properties. Hypothesis is a development dependency only.
  The first 450 generated unit cases and four local live/replay cases passed.
  Full environment logs are kept with the review snapshot outside the package.
* No version or evidence identity change. Independent acceptance, Windows,
  Linux x86_64, hosted workflows and any Phase 4 decision are outstanding.

## Strict Workload Planning Phase 3.2 (local review candidate)

* Preserved Phase 3.1 on f72cf5f. Reproduced the crossed-ID plan and tool
  call. Full lists now agree on row associations across identifier choices.
  A finite oracle found 4,888 false accepts before the change and zero
  discrepancies afterwards across 41,472 generated pairs.
* Local focused checks passed for all 18 new planning cases and 28 release
  tests. Release verification binds canonical proof bytes and checks the
  contents of both distributions against the source. Full validation logs
  and exact patches are kept outside the package for review.
* 0.2.0 is unreleased. Package and lock remain 0.1.1 pending Phase 4.
  Independent acceptance, final version, hosted CI on the final revision,
  release approvals and publication are outstanding. See the migration guide
  before using 0.1.1 tree measurements.

## Strict Workload Planning Phase 3.1 (local corrective work)

* Base `f72cf5f` on `feature/strict-workload-planning`. The review reproduced
  14 discrepancies across 23 cases. The additional name collision was
  visible in the preview when a secondary check was named `primary`.
* Shared full records now account for required ID columns, including
  unordered records. Template-key diagnostics cover `size_arg`. Plan JSON
  and text distinguish check roles. Measurement format 2 is unchanged.
* The first 16 targeted tests failed before the fixes and passed afterwards.
  Three more tests cover invalid, duplicated and unexpected identifiers
  in an unordered list keyed by another field. The independent verification
  record is kept separately from the distribution.
* No version bump, hosted CI or release. Windows and Linux x86_64 remain
  outstanding. Before upgrading from 0.1.1, regenerate both measurements
  for workloads using the changed tree projection described in the contract.

## Strict Workload Planning Phase 3 (ready for independent review)

* Separate local worktree/branch `feature/strict-workload-planning` from accepted Phase 2.1 HEAD `9ce7a4475e5e59a75cc3dd2068a602f13818c2e6`; tested SHA `a4661b0def1c9549b7f54c77f0bd644f3775babc`.
* Added offline workload plan and strict diagnostics, one immutable execution plan, call and time limits, explicit matching/normalization and optional per-page evidence. Historical fingerprints, baseline, summary, packaging and release binding remain intact.
* 401 tests passed on macOS ARM64/Python 3.11–3.14, Linux ARM64/Python 3.12, and from clean unpacked sdist. Both installed artifacts passed 21 earlier CLI cases, 8 Phase 3 cases, and the 0/1/1/2 gate. See the [Phase 3 report](PHASE-3-REPORT.md).
* Independent review is pending. No remote push, merge, tag, release, or publication. Windows, Linux x86_64, and hosted CI were not tested.

## Reliability Phase 2.1 (ready for independent re-acceptance)

* Separate local worktree/branch `fix/reliability-phase-2-corrective` from Phase 2 HEAD `0c57682834da5e6b1ced53b933e568cc8e9761d7`; tested implementation SHA `54477481aec213ac3bd18ee6bfdf02e442520a01`.
* Corrected JSON-only missing subcommands and prevalidated all Federal Regulations positive plans and both inspection catalogs. Negative benchmark reasons, historical summary bytes, Phase 1 baseline/fingerprints, packaging and release binding are unchanged.
* 377 tests passed on macOS ARM64/Python 3.11–3.14, Linux ARM64/Python 3.12, and from clean unpacked sdist. The wheel and sdist separately passed 21 installed JSON/text CLI contract cases and the live/offline 0/1/1/2 gate. See the [corrective report](PHASE-2-CORRECTIVE-REPORT.md).
* Independent Phase 2 input files were unavailable; the three failure scenarios were reconstructed and replayed on the exact Phase 2 HEAD. Independent re-acceptance remains pending; no Phase 3, remote push, merge, tag, or release.

## Reliability Phase 2 (ready for independent review)

* Separate local branch `fix/reliability-phase-2` starts at independently reviewed `25e69b5de675229df54ad0ff52a9046055805b90`; tested implementation SHA `2531afd99e138acc905dd3a308e634b2b6209d9e`.
* CLI JSON usage, self-contained sdist tests, SHA/tag-bound release verification and cause-aware historical benchmark checks are complete. No new runtime dependencies, Phase 1 baseline/fingerprints unchanged.
* 326 tests passed on macOS/Python 3.11–3.14 and Linux arm64/Python 3.12. All 326 also passed from an unpacked sdist. Both installed artifacts passed live/offline CLI and negative controls. See [the Phase 2 report](PHASE-2-REPORT.md).
* Windows, hosted CI and remote release protections were not tested. No push, tags, publication, release, or release workflow execution.

## Reliability Phase 1 (independently verified with non-blocking findings)

* **Active local review branch:** `fix/reliability-phase-1` from audited `6537b72cb5203eb65c9e5e16829c78dcc72d72cb`; implementation and tests at `586c3cdeede9dc598f712ea934817ebb1faf75ef`. Original branches and remotes were not changed.
* Fixed scalar channel validation, workload argument preflight, non-overwriting tree projection, and a live CI workload comparison against its own reviewed reference. Local negative controls returned 0/1/1/2 as designed.
* Full suite: 266 passing on each of macOS Python 3.11–3.14. Lock, Ruff, Mypy, staged secret scan, wheel/sdist builds, and clean installed CLI smoke tests passed. See [the Phase 1 report](PHASE-1-REPORT.md).
* **Phase 1 release considerations:** hosted CI and regeneration of both format 2 artifacts for any workload that flattens trees. Nothing was pushed, merged, tagged, or published.

## Previous stable release and experiment

* **Published stable release (`main` = `07c8ae7862e983fce5b6c180e08667b0462592d1`, tag `v0.1.1`):** Publicly live on GitHub (`https://github.com/jaguar41k/mcpbudget/releases/tag/v0.1.1`) and PyPI (`https://pypi.org/project/mcpbudget-cli/0.1.1/`). `mcpbudget-cli==0.1.0` has been yanked on PyPI; public notice updated at [Issue #1](https://github.com/jaguar41k/mcpbudget/issues/1).
* **Previous local experimental branch (`exp/post-release-validation`, unpushed, untagged, unmerged):** Post-release product validation based directly on stable `v0.1.1` `main` (`07c8ae7`). Core `src/mcpbudget/` and workload format 2 semantics are **100% unmodified** (`git diff main -- src/` is empty). The existing unaudited Advisor branch remains unmerged.

## Post-release validation work on `exp/post-release-validation`

1. **Public Issue #1 updated:** Preserved the historical `v0.1.0` correctness warning, documented `v0.1.1` publication and `v0.1.0` PyPI yank, and added direct GitHub Release / PyPI links, mandatory regeneration of both workload artifacts, CI cache invalidation, and negative-control instructions.
2. **Federal Regulations case study (`benchmarks/federal-regulations/`, read-only study of `cyanheads/federal-regulations-mcp-server#102`):**
   * Pinned unmodified upstream `@cyanheads/federal-regulations-mcp-server@0.7.0` (`166e6b7b60190746d984cfdc61cebc016d1e66be`, `per_page=100`) vs. clearly labeled local experimental patch (`per_page=1500`, `synthetic = true`, NOT upstream) inside hardened `--network=none --read-only` Docker containers replaying identical deterministic synthetic Federal Register API fixtures (`131` public-inspection filings; `1,051` open-comment documents).
   * Verified completeness, uniqueness, cross-page uniqueness, and exact record equality across both strategies with `MCPBudget 0.1.1` (`benchmark_version = 2`), measured total & peak single-call tokens/bytes/calls/latency across all three views, and verified 4 automated negative controls (`missing` & `duplicate` records failing closed with exit `1`).
   * Zero outreach sent to upstream maintainers.
3. **Client-aware pre-API capture prototype (`examples/client_aware_demo/`, `tests/integration/test_client_aware_demo.py`):**
   * Added `openai-agents==0.27.0` strictly under `[dependency-groups] client-demo` (core `[project.dependencies]` untouched).
   * Captures actual outbound HTTP `POST /v1/responses` payloads emitted by `openai-agents==0.27.0` before model API dispatch alongside MCP wire metrics, keeping full MCP result, text content, structured content, actual forwarded tool-output estimate, and provider-reported usage (`null` when unmeasured) strictly distinct.
   * Quantifies repeated conversation-history transmission across sequential model requests (`2.00×` cumulative amplification on 3 paginated turns vs. `1.00×` on 1 single call), preserves privacy by default (`store_raw_payloads = false`, SHA-256 digests only), and adds 8 positive and negative regression tests (including unobserved forwarding → `null`, sensitive canary non-leakage, `isError=True` overriding `use_structured_content=True`, and malformed usage rejection).

## Outstanding risks & boundaries

* **Experimental branch only:** `exp/post-release-validation` is local only — not pushed, not merged to `main`, and not part of any release.
* **Synthetic vs. live boundaries:** Both the Federal Regulations replay fixture and client-aware demo use deterministic synthetic data; loopback latency ≠ WAN latency, and local `tiktoken` estimates ≠ provider billing or prompt-cache discounts.
* **Format 2 and `SECURITY.md` boundaries unchanged:** Pre-decode SDK buffering (`mcp 2.3.0`) still requires OS/cgroup limits on both client and server processes for untrusted servers; offline workload validation does not cryptographically authenticate files.
