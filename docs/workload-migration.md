# From 0.1.1 to 0.2.0

Run these commands from the v0.2.0 checkout.
TOML stays at version 1. Plan JSON has its own version 1. Workload measurements
stay at format 2. Keep the 0.1.0 warning below in force.

1. Preview both configurations locally. Resolve unsatisfiable counts,
   ID requirements and full records on the same extraction path before
   running. A full record must cover all required fields. Changing the ID
   column cannot change which values belong to the same record.
2. Review warnings before enabling strict mode. Set an intended count or
   equivalent completeness rule for `assertions.completeness_not_verified`.
   Move placeholders into argument values for `arguments.literal_template_key`.
   Specify `line_whitespace = "strip"` to keep historical trimming explicitly.
   Normal preview permits warnings. Strict plan, run and check reject them
   with exit 2. Hard configuration errors always return 2. A measured
   failure, including a bad reference, returns 1.
3. Reuse trusted 0.1.1 measurements only for unchanged effective contracts.
   Budget edits and total call or duration limits alone allow reuse. When
   upgrading a primary or secondary `flatten_children` extractor, regenerate
   **both baseline and current**, even if no collision occurred. The tree
   metadata names and collision policy are now part of the fingerprint.
   Resolve overlapping source and generated keys before remeasurement.
4. Also retake both sides when enabling `expected_page_counts`, switching
   to preserved whitespace or full records, or changing another effective
   assertion, extractor, fixture, call sequence or sampling setting. Invalidate
   both cache entries. Never manufacture page counts from totals. Older strict
   readers may reject optional page vectors. Use the same reviewed build for
   both runs and the check.

Run from the checkout with reviewed reference and candidate configurations.
Use fresh paths. Stop if the reference fails. A live check measures the
candidate and writes the current measurement for offline replay.

~~~sh
uv run --locked mcpbudget workload plan -c reference.toml --strict --json
uv run --locked mcpbudget workload plan -c candidate.toml --strict --json
uv run --locked mcpbudget workload run -c reference.toml --strict --allow-calls -o base-new.json
uv run --locked mcpbudget workload check -c candidate.toml --strict --allow-calls --baseline base-new.json -o current-new.json --json
uv run --locked mcpbudget workload check -c candidate.toml --strict --baseline base-new.json --current current-new.json --json
~~~

Compare decisions and exercise the missing-record control below on disposable
fixtures. Only workload check gives a comparison verdict. See [planning](workload-planning.md)
for disclosure rules and [the contract](workload-contract.md) for identity.

# Migrating workload checks to 0.1.1

## Public known issue for 0.1.0

MCPBudget 0.1.0 can report PASS for incorrect tool responses. Examples include
JSON true matching the number 1, missing identifiers passing a uniqueness
check, duplicate expected records collapsing in unordered comparisons, and
single-call workloads ignoring expected_total_ids. Offline checks could also
accept stale assertions or missing rows. Even authentic, structurally valid
measurements from an unchanged TOML and manifest can carry incorrect flags.
The files omit response bodies, so a reader cannot reconstruct the verdict.

Stop relying on format 1 for correctness or CI gates. Archive it for historical
measurement analysis only. Review any releases approved solely by those gates.
Keep JSON and CSV destinations separate from fixtures and configuration.
Use synthetic arguments because the JSON includes effective call arguments.
These instructions concern generalized workloads. Catalog snapshots have
their own version and validation.

## Regenerate both sides

1. Use a reviewed format 2 build (for example, 0.2.0). The TOML version stays 1. The **artifact**
   benchmark_version becomes 2. Remove null assertion slots, disambiguate
   prefixes and reconcile counts, records, IDs and per-size manifest entries.
2. Invalidate cached baselines **and** current reports, including CI artifacts
   passed between jobs. Use a new cache namespace such as workload-v2 and
   include the fixture, contract, tokenizer, sampling settings and server
   revision in cache keys. Disable fallback to older prefixes. Restrict
   baseline writes to trusted jobs. Never relabel or patch old JSON.
3. In an isolated environment, measure a known-good reference and the
   candidate independently. Review server commands and use fresh output
   paths. The two TOMLs below differ only in server revision and launch
   details. Require exit 0 from the reference run. Investigate exit 1
   before accepting a candidate. Stop on exit 2.

```sh
mcpbudget workload run -c reference.toml --allow-calls -o base-v2.json
mcpbudget workload run -c candidate.toml --allow-calls -o current-v2.json
mcpbudget workload check -c candidate.toml --baseline base-v2.json --current current-v2.json --json
```

4. Negative control on disposable data. Keep the candidate TOML and manifest
   unchanged. Configure the synthetic peer to return true in a field that
   exact_records requires to be integer 1, or omit one required record.
   The following live check must exit 1 and save a measurement with a
   correctness error. Replay must exit 1 for the same reason. Verify exit
   codes explicitly when the CI shell normally stops at the first failure.

```sh
mcpbudget workload check -c candidate.toml --baseline base-v2.json --allow-calls -o wrong-v2.json --json
mcpbudget workload check -c candidate.toml --baseline base-v2.json --current wrong-v2.json --json
```

   Restore the peer and remeasure. Verify exit 0 on the restored control.
   Replacing either file with an untouched format 1 file must give exit 2.
   With the same valid v2 files, setting max_response_tokens to 0 for
   a nonempty response must give exit 1 for budget. Reverting that policy
   must restore exit 0 without new calls.

## Exit status for workload check

0 requires compatible, correct measurements and passing current budgets.
1 covers incorrect results on either side or a budget violation. 2 covers
invalid inputs, incompatible evidence, strict warnings, timeouts and
execution errors. Strict mode does not solve general constraint matching.
See [known limits](semantic-validation.md).

## What the decision covers

* A check requires correct reference and current measurements. It applies
  the active absolute and growth limits to the current data. The saved
  run_budget describes the original policy. A run checks absolute caps only.
  Missing cost under a per-useful-result cap fails the budget. A diff has
  null verdicts. Its exit 0 confirms successful comparison only.
* Check stdout and its process exit code are the CI decision. The file from
  -o and CSV describe the measured candidate, even if a growth limit fails.
* Keep the same tokenizer version, encoding, transport, logical server,
  fixture, allowed tool set, repetitions, warmups, expanded calls and
  assertion/extraction contracts. Budget-only edits are supported.
  Baseline and current method fields show actual sample settings, client
  and protocol versions, request timeout and byte limit. Server revision,
  SDK, protocol and operational limits may differ. These differences can
  affect interpretation. Verify provenance and environment separately.
* Missing identifiers, stale contracts and inconsistent aggregates fail
  closed. A coherent forgery can still pass structural checks. Only reuse
  trusted format 2 measurements. See the [design](workload-contract.md).
