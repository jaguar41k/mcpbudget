# Security policy and boundary

MCPBudget separates **discovery-only** commands from **explicitly opted-in tool execution**:

* `inspect`, `snapshot`, `diff`, and `check` send discovery and session traffic only (or read local snapshot files offline). They never invoke a discovered MCP tool.
* `stability` is stdio-only and sends discovery/session traffic and repeated `tools/list` requests with SDK response caching disabled. It never invokes a tool or loads a tokenizer. Each fresh observation executes the configured reviewed program; there is no server sandbox.
* `demo` runs only the fixed bundled synthetic `list_items`
  workload through the official SDK. It accepts no server command, URL, config,
  fixture paths or data. The local worker uses a unique temporary working
  directory, fixed Python module arguments and a filtered environment. No ordinary
  workload or discovery authorization is changed. The worker has a bounded
  preparation deadline, and the SDK handles local subprocess cancellation.
  A warm tokenizer cache avoids the first-use public vocabulary download;
  do not assume a cold cache works without network access.
* `benchmark` invokes tools only when `--allow-calls` is explicitly passed, only against the bundled local `mcpbudget._search_server` fixture (`synthetic-search-v1`), and only for `search`.
* `workload plan` never starts or contacts a server. It validates local configuration and manifests only; arguments are hidden unless explicitly requested with `--show-arguments --json`.
* `workload run` and live `workload check` invoke tools only when `--allow-calls` is explicitly passed, only against the explicitly configured server, and only for tools listed in `workload.allowed_tools` after verifying catalog presence. `workload diff` and `workload check --current` are strictly offline and never launch a server.

Discovery over stdio still executes the specified program, and Streamable HTTP still contacts the specified endpoint. An allowlist does **not** substitute for OS- or container-level isolation. MCPBudget does **not** safely execute arbitrary untrusted MCP servers without external isolation.

* `workload ab plan` and `workload ab check` are
  strictly offline, including no tokenizer vocabulary loading or looking up
  server executables. `workload ab run --allow-calls` runs two explicitly
  reviewed, synthetic, stdio workloads sequentially, with a pair cap of 10,000
  calls including warmups. It is not a sandbox. Use the same external client
  and server isolation described below. An incomplete side produces no new
  successful decision. A complete incorrect reference still permits B to run.
* Paired A/B evidence is **private**: two Format 2 documents, `canonical_arguments`,
  fixed measurement profile and role/contract/content bindings. The binding is
  not authentication. Each canonical side is at most 32 MiB and the whole file
  at most 65 MiB. Public A/B reports omit labels, arguments, commands and raw
  response values. Never store sensitive arguments or share private evidence in
  public PR comments. Keep output paths stable and private; separately atomic
  writes do not implement a multi-file transaction.

## Operational isolation requirements

* **Review commands, packages, and configs before execution.** Pin package versions and digests, install third-party Node/Python servers with lifecycle scripts disabled (`npm install --ignore-scripts`), and never point a privileged CI job at untrusted pull-request code or config.
* **Isolate external MCP servers in containers.** For any external server (as implemented in [benchmarks/filesystem/](benchmarks/filesystem/README.md)), run inside an ephemeral, unprivileged container with:
  * `--network=none` (network disabled at runtime)
  * `--read-only` root filesystem and read-only synthetic fixture mounts (`readonly`)
  * Non-root user (`--user=65534:65534`), `--cap-drop=ALL`, `--security-opt=no-new-privileges`
  * Hard server resource bounds (`--memory=256m --memory-swap=256m --cpus=1 --pids-limit=64`) to bound server-side memory, CPU, and process creation
  * Zero mounts of home directories, personal files, SSH keys, API credentials, production data, or the Docker socket.
* **Constrain the MCPBudget client process too for untrusted servers.** Limiting only an external server container does **not** prevent that server from streaming an arbitrarily large single JSON line into the host MCPBudget process. When evaluating unfamiliar or untrusted servers, run **MCPBudget itself** inside a memory- and runtime-bounded container or under OS/cgroup limits (e.g., cgroup memory cap, `ulimit`, or bounded ephemeral CI runner).
* **Restrict HTTP endpoints.** Only `https://` or loopback `http://` (`localhost`, `127.0.0.1`, `::1`) without URL userinfo, query strings, or fragments is accepted. Ambient proxy env vars are disabled (`trust_env=False`), redirects remain same-origin without HTTPS downgrade, and `terminate_on_close=False` avoids sending HTTP `DELETE` during inspection.

## Post-decode SDK buffering limitation (`mcp 2.3.0`)

* Discovery enforces `max_pages`, cumulative normalized catalog size (`4 MiB`), and `timeout_seconds`. Workloads enforce `request_timeout_seconds` and `max_response_bytes` (up to `16 MiB`).
* **Critical limitation:** `mcp.client.stdio.stdio_client` accumulates stdout lines into an unbounded string buffer before JSON/Pydantic parsing, and `mcp.client.streamable_http` calls `await response.aread()` on `application/json` responses without a byte cap before parsing (`text/event-stream` enforces `DEFAULT_MAX_SSE_EVENT_SIZE = 1 MiB` pre-decode).
* **MCPBudget's post-decode size checks do NOT protect against pre-decode memory exhaustion in the MCPBudget client process.** Limiting memory only on the external server container is insufficient on its own, because a low-memory server can still stream gigabytes over stdout or HTTP without a newline. Replacing the official MCP SDK transport solely to add pre-decode framing is intentionally avoided in favor of enforcing OS/cgroup memory, CPU, and timeout limits on **both** the MCPBudget client process and the external server container.
* Subprocess cleanup in `mcp.client.stdio` runs inside a cancel-shielded scope (`SIGTERM` -> `SIGKILL` to the process tree on POSIX; Job Object termination on Windows) and can briefly outlast configured timeouts.
* Tokenizer vocabulary downloads run outside MCP deadlines; prepopulate `TIKTOKEN_CACHE_DIR` for isolated CI runs.

Catalog stability additionally limits post-decode canonical tool-array work to
4 MiB per traversal, 128 MiB and 250,000 records across a series (including
aborted traversals), and a monotonic total deadline that includes cleanup and
comparison. This is not a bound on SDK pre-decode buffers, peak RSS, arbitrary
metadata size or the server's own resource use. SDK shutdown may take time
beyond a deadline; the command then reports incomplete evidence and does not
start another process. Use OS isolation for both client and server.

## Untrusted server content, assertions, and privacy

* The CLI discards child stderr (`os.devnull`) and suppresses SDK logging and warnings. Never execute or interpolate tool descriptions, schemas, or responses as instructions or shell commands.
* Declarative workload assertions (`src/mcpbudget/assertions.py`) use strict Pydantic configs and fixed, non-executable adapters (`structured_json`, `text_json`, `text_lines`) with literal `{size}` / `{page}` placeholders only — no Python `eval`, no shell evaluation, and no user-supplied regexes.
* `safe_identifier` rejects empty identifiers, names longer than 256 characters, nonprintable/control/bidi characters, and legacy CI command markers (`##[`).
* Snapshots omit raw tool definitions by default (`--include-definitions` writes them to the file only, never to `--json` stdout) and never persist connection commands, arguments, or URLs.
* **Configured tool arguments in workload artifacts:** Workload JSON artifacts (`benchmark_version = 2`) persist configured `canonical_arguments` (effective tool call arguments) so offline checks can validate argument contract compatibility. Do **not** assume workload JSON artifacts are free of sensitive data simply because raw server responses are omitted; always use synthetic, non-sensitive workload arguments. Format 2 adds local trial equality groups and counts without exposing response digests.
* **Artifact trust boundary:** `read_snapshot`, `read_workload_baseline`, and manifest loading cap reads at `32 MiB`, reject duplicate JSON keys, reject non-RFC 8259 constants (`NaN`, `Infinity`, `-Infinity`), and validate schema/consistency invariants (1:1 size-to-result rows, numeric timing bounds, consistent pass/error flags). Structural validation does **not** cryptographically authenticate externally supplied artifacts; treat artifacts from untrusted sources as untrusted data.
* **Output collision & CSV export protection:** Output writers refuse to overwrite any input path (including resolved `fixture_manifest`, symlinks, and hard links) before writing anything, and CSV export validates finite nonnegative timing metrics while neutralizing spreadsheet formula prefixes (including leading-whitespace variants).

Stability results contain only local numeric tool identities, standard field
categories, counts and observation indices. No raw catalog, names, descriptions,
instructions, cursors, command arguments, stderr, or digest of a sensitive
value is written to a report or intermediate file. The temporary ID mapping
and keyed canonical fingerprints stay in process memory. SDK-visible metadata
may collapse wire distinctions; no claim is made about original wire bytes.

The stability Job Summary adapter uses fresh private output paths and validates
the JSON, actual exit and exact regenerated Markdown before appending. Use it
only with reviewed code/configuration on an unprivileged runner with read-only
repository permissions and no secrets. It does not publish an old report on
exit 2. Validation establishes format consistency, not authenticity of an
arbitrary executable or protection against a hostile concurrent filesystem.

## Supported versions

| Version | Supported |
| --- | --- |
| `0.2.x` | Yes |
| `0.1.x` | Yes |
| `< 0.1.0` | No |

## Reporting a vulnerability

**Do not open a public GitHub issue for security vulnerabilities.**

Report vulnerabilities privately through **GitHub Private Vulnerability Reporting** on the project repository (`Security` tab -> `Advisories` -> `Report a vulnerability`, or directly at `https://github.com/jaguar41k/mcpbudget/security/advisories/new`).

Include:

* Affected MCPBudget version and Python/OS environment.
* Sanitized reproduction steps and minimal synthetic configuration.
* Potential security impact and any suggested mitigation.

Never include real credentials, private tool names, private URLs, or unredacted server logs in reports.

### Output destinations

Preflight rejects directories and links to directories, including ancestors
used to reach any input. It checks existing inode aliases and conservatively
reserves equivalent names using NFD before and after Unicode case folding.
This can reject distinct names on case-sensitive volumes. Filesystem-specific
aliases beyond these checks and concurrent path changes can escape detection.
Use a private, stable output directory. Each replacement is atomic individually.
A later I/O failure cannot roll back an earlier successful replacement.


### Optional measured-cost Explain

Only `workload ab run --allow-calls --explain-out` enables additional
SDK-visible numeric measurements. The paired evidence and discovery
authorization do not change. The optional comparison encoding does not call
a tool twice. The diagnostic trace has stricter bounded calls, post-decode
raw bytes, block counts and file sizes; the SDK pre-decode limitation above
still applies. It contains no raw response/digest, argument values, tool or
field names, URLs or SDK error strings; even numeric evidence is private by
default. Standalone replay loads no vocabulary or server process and
validates consistency, not authenticity. A supplied pair plus trusted
configs can be matched on anonymous coordinates/metrics/receipts.

Diagnostic output staging protects all reviewed input paths and rejects
final output symlinks. Each file replaces atomically; ordinary detected
failures and failed stdout trigger best-effort rollback of this attempt,
not a multi-file transaction or guarantee under concurrent modification,
fatal interruption, power loss or rollback failure. Keep private directories
stable and check the actual exit status. See [cost diagnostics](docs/explain-cost.md).
