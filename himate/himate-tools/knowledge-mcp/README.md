# Knowledge MCP

`@himate/knowledge-mcp` is an independent stdio adapter for the HiMate Knowledge CLI. It uses the official MCP SDK and exposes the `knowledge/1` business contract. Install the CLI separately; installing this package does not install, replace or upgrade the shared CLI runtime.

```sh
npm install --global @himate/knowledge-cli@0.26.31 @himate/knowledge-mcp@0.4.8 --registry <internal-registry> --allow-scripts=@himate/knowledge-cli,@himate/knowledge-mcp
knowledge-mcp --version
knowledge bind /absolute/native/knowledge-root
knowledge-mcp
```

Requires Node.js 20 or newer and a compatible CLI (`>=0.26.21 <0.27.0`). CLI dependencies and workspace configuration must pass `knowledge doctor --json` for the bound library. Launching without `--knowledge-root` requires a CLI with `knowledge bind` (0.26.31 or newer) and a verified npm installation or explicit trusted CLI configuration. A launch with an explicit `--knowledge-root` retains compatibility with older supported CLI versions and can use `knowledge_system_info` to diagnose a missing CLI.

Version 0.4.1 adds manual `knowledge_usage_export`, `knowledge_usage_upload` and `knowledge_usage_upload_status` tools. These require CLI 0.26.22 or newer; ordinary reading remains compatible with 0.26.21. Upload uses the execution account's existing collector configuration, never a caller-supplied URL or token. Configure and register daily reporting with the CLI on the actual execution endpoint; the MCP does not own a daily timer or install the collector. `knowledge_system_info.capabilities.usage_reporting` reports whether an allowed reporting operation is supported by the current CLI.

Version 0.4.3 declares its tested CLI pair in package metadata `knowledgeCompatibility`: CLI 0.26.26, compatible range `>=0.26.21 <0.27.0`, and contract `knowledge/1`. An installer can inspect this metadata without starting a knowledge session. Publishing a new MCP package does not install or replace the CLI by itself.

Version 0.4.3 declares `knowledgeCompatibility.requestBudgets: 1` and exposes complete request budgets plus the common installation-selection policy. A single execution-end MCP/CLI installation may serve separate trusted host and model profiles. These helpers describe tool execution and installation; the CLI continues to own knowledge business rules and persistent data.

Version 0.4.4 recommends CLI 0.26.27. Internal CLI releases may carry an embedded team reporting policy, applied by the existing `knowledge setup` and checked locally by `knowledge doctor`. The MCP adds no reporting tools, collector address, credentials or scheduler for this deployment. Generic CLI packages remain usable without team reporting. See the CLI's internal release instructions for paired package creation.

A managed host can explicitly allow `prepare-update` under `profile: "host"` to expose `knowledge_prepare_update`. It accepts no installation parameters, blocks new business calls, waits for already admitted calls, drains every retained usage batch and confirms durable incomplete-coverage acknowledgments. An `ok` / `prepared` result has `data.update_ready: true` and `pending_events: 0`; incomplete coverage stays incomplete. After success the instance permits diagnosis and repeated preparation, but business calls require a replacement connection. A failed preparation retains pending events, permits normal work again and can be retried. The tool is absent from model and default host scopes. It never downloads or installs a package. Older releases lack this preparation contract and must not be assumed safe to replace while active.

Any MCP harness can launch the server using its usual `command`/`args` configuration:

```json
{
  "command": "knowledge-mcp",
  "args": []
}
```

With no root argument, the adapter reads `knowledge bind --show --json` on the execution endpoint when it starts. It holds that native path for the connection. Rebinding the CLI changes new connections. Reconnect an existing client to switch libraries. Hosts can select a particular library for a connection with an explicit argument:

```json
{
  "command": "knowledge-mcp",
  "args": ["--knowledge-root", "/absolute/native/knowledge-root", "--config", "/trusted/mcp.json"]
}
```

On Windows, use native absolute paths such as `E:\\Knowledge\\radio`. A harness that cannot launch npm's `.cmd` shim directly can use `node` as its command and the installed package's `bin/knowledge-mcp.js` as its first argument. Logs use stderr; stdout contains only MCP messages.

The optional trusted JSON fixes the CLI argv, execution identity and exposed operations. It must be owned by the operator; never build it from model arguments. Supply it with `--config /trusted/mcp.json`, or through `KNOWLEDGE_MCP_CONFIG_JSON` when no `--config` is present. An explicit file takes priority without parsing the environment value. This lets a remote launcher pass the same configuration without a local configuration-file path. Keep document contents out of this environment variable. For a checked-out CLI, use the actual interpreter and its CLI entry, including the `knowledge-cli/` subdirectory when present:

```json
{
  "cli": {
    "command": "/prepared/python3.12",
    "args": ["-B", "/checkout/himate/himate-tools/knowledge-cli/knowledge.py"]
  },
  "execution_id": "linux:lab-host",
  "allowed_operations": ["system-info", "overview", "cards", "graph", "read-context", "published-search", "published-read", "published-read-path", "refresh", "doctor"]
}
```

Without explicit CLI argv, the server uses the execution account's verified npm installation in `~/.himate/knowledge/.install.json`. It invokes the absolute npm launcher with the Node.js executable already running the MCP, so `knowledge` need not be on a non-interactive SSH session's PATH. For a launch with an explicit knowledge root, PATH discovery remains available when no managed installation marker exists, including Windows npm and HiMate command shims. With a known root, a malformed or mismatched managed installation is reported by `knowledge_system_info`. CLI entries inside the knowledge root are rejected. Tool requests cannot change the root, CLI or operation scope.

Cancellation stops the owned CLI process tree and returns `KNOWLEDGE_CANCELLED`; a stage timeout returns `KNOWLEDGE_CLI_TIMEOUT`. Stdin closure or SIGINT/SIGTERM stops new business admission and interrupts owned business CLI work, then uses the remaining reported `shutdown_ms` budget (10 seconds) to drain usage before closing the runner. Unconfirmed usage or process-tree stops are diagnosed on stderr and exit with failure. An OS stop failure returns `KNOWLEDGE_STOP_UNCONFIRMED` and blocks subsequent calls on that instance. Verify remaining processes before replacing it. A closed stdio transport alone does not prove remote descendants stopped. A client that force-kills earlier than the shutdown budget can still prevent a graceful drain; managed updates must first receive `knowledge_prepare_update` readiness, then close the instance. A legal JSON success emitted before an abnormal CLI exit cannot turn the exit into a successful tool result.

The default ordinary catalog preserves eleven business tools: search, card reading, source list/resolve/extract/renew/release, repository status/approved commit, and usage summary/sync. Discovery adds `knowledge_system_info`. A trusted `allowed_operations` list can select the existing page, raw-file, intake, source registration, ingestion, maintenance and patrol tools. `knowledge_system_info.data.operations` maps each exposed operation to its tool name; compare it with `tools/list` instead of maintaining a second command/schema table in a host. These startup choices select tools; a workflow host must retain its own per-call owner, node and range checks.

Page tools include overview, pagination, graph, controlled card-path reading, reading context, refresh and doctor. `knowledge_refresh` preserves the CLI's derived-view reindex behavior. Input schemas reject extra fields, search limits above 30 and graph page limits above 50. CLI status, phase and diagnostics remain in text and structured content; blocked/failed results and nonzero process exits set MCP `isError`.

Read the separately installed `hs-knowledge-query` Skill for search and evidence methods. Search returns `view_revision`; pass it to card reading to retain the published view. Unavailable historical revisions return the CLI's revision conflict rather than switching silently to the latest view.

Card responses add `citation_uri`, `citation_markdown` and `passages`. Copy a matching passage's citation or the whole card's citation. The public `@himate/knowledge-mcp/references` export contains the authoritative URI generator, parser and Marked paragraph generator; paragraph numbers count only top-level paragraph tokens. Hosts should parse these references and retain their supplied paragraph ordinals.

`root_id` includes execution identity and the canonical native root. Reading context also supplies `view_revision` and `projection_version`. Reader projection remains the CLI's authoritative projection. Source resolve supports registered documents and code; extract is for documents. Source responses preserve the CLI's material paths and reading leases and add `data.context` identifying their native knowledge root and execution endpoint. Read materials, images, plans, drafts and review files with the harness's native file/image or SSH tools at that endpoint. The CLI remains responsible for its existing source, transaction and publication checks.

Approved repository commits remain available in ordinary sessions: follow `hs-knowledge-commit`, obtain the user's explicit approval, then pass `approved: true` with the original message/upload options. Ingestion, maintenance and patrol tools call their original CLI commands. This adapter introduces no CLI reservation, runtime gate, control journal, task SHA or artifact/receipt protocol. CLI 0.26.21 installation and execution conditions are unchanged; MCP is a separate Node package.

`knowledge_raw_path` accepts both `docs-raw/specs/example.md` and legacy `specs/example.md`; explicit `path_base` distinguishes a category itself named `docs-raw`. For document reprocessing, a legacy relative source is canonicalized only when public `source list` finds the matching registered `docs-raw/` path and no exact ID/path match. Other arguments pass through to the CLI without new source-scope checks.

Published card bodies use an LRU keyed by root, execution identity, nonempty publication revision and projection version. Defaults are 128 entries, 8 MiB total and 2 MiB per entry. Trusted configuration may set `cache.max_entries`, `cache.max_bytes` and `cache.max_entry_bytes`; setting the entry limit to zero disables body storage. Health results are reused while the executable, runtime manifest, declared runtime/rule files and workspace configuration retain their file state. Publication file state is checked on every read, so external reindexing invalidates cached bodies. Late results from an older context are rejected and cannot populate the current cache. No Python modules or SQLite content are imported or read by the adapter.

Cold file discovery may perform two doctor calls: newly discovered paths must be stable across their own verification before a health result is cached. Warm reads start no extra doctor, overview or body CLI. Failed overviews are never cached, so cancellation, timeout and temporary errors can be retried without requiring an index change.

Startup `profile` defaults to `model`. Ordinary `knowledge_usage_sync` flushes the adapter's pending reads and returns usage; its schema accepts no supplied events. Only `host` permits explicit event synchronization. Model tool arguments reject event, origin, conversation and invocation overrides. Hosts can fix `usage_context: {"origin": "background"}` for page views and prefetch. This suppresses both CLI miss counts and cache-hit counts. The model profile always uses tool attribution. Profile and exposed operations are fixed at startup, and changing trusted configuration requires reconnection.

Trusted `conversation_id` and `invocation_id` are optional top-level fields, alongside `execution_id`. They are not repeated inside `usage_context` and do not change the count ledger's identity. A host page connection can use this configuration, replacing the IDs with its actual invocation identities:

```json
{
  "cli": {"command": "/prepared/python3.12", "args": ["-B", "/checkout/himate/himate-tools/knowledge-cli/knowledge.py"]},
  "profile": "host",
  "execution_id": "linux:lab-host",
  "conversation_id": "actual-conversation-id",
  "invocation_id": "actual-invocation-id",
  "usage_context": {"origin": "background"},
  "allowed_operations": ["system-info", "overview", "cards", "graph", "read-context", "published-search", "published-read", "published-read-path", "refresh", "usage-summary", "usage-sync", "environment-check"]
}
```

For an Agent connection, use `profile: "model"`, omit `usage_context`, and keep the actual trusted top-level identities. Omitting `allowed_operations` retains the eleven ordinary tools. Identity fields provide attribution and do not grant workflow permissions. The harness observes typed MCP tool results and their public knowledge URI/context. The host submits citations when an answer completes. The server does not call back into a host or start a telemetry service.

For tool reads, a cache miss is counted by the CLI; a hit queues one adapter-generated `cache_read` event. These events are batched independently of body reads. `knowledge_usage_summary` flushes pending events before returning counts. An event batch is removed only after an exact, complete, unique acknowledgment of its sent IDs. Failed, malformed or lost acknowledgments keep the same event IDs and timestamps pending for retry; `data.usage`, `pending_sync` and summary coverage expose pending/incomplete state. Queue memory is bounded at 1000 events. Graceful closure drains all retained batches and persists known coverage gaps; unacknowledged events report `KNOWLEDGE_USAGE_INCOMPLETE` on stderr and produce a nonzero exit. This does not claim that counts survived a failed drain or a forced kill.

If the queue overflows, `dropped_events` records the loss and this instance remains incomplete even after all retained events are acknowledged. Successful synchronization cannot prove that a dropped event was saved.

A trusted host may submit CLI-compatible `cache_read` and `citation` events through `knowledge_usage_sync`, with `days`, `limit` and `include_card_counts`. With CLI 0.26.22+, a host can also send `incomplete: true` to persist a known collection gap, even with no events; it must require `acknowledged_incomplete: true` before treating that gap as confirmed. The flag is monotonic: false is omitted, never clears an existing gap, and legacy event-only synchronization still works with 0.26.21. Models cannot supply the flag. A host must retain unacknowledged events and retry the same event payload. Emit citations only for completed answers; tool responses and prefetch do not establish completed-answer citations. The CLI provides the persistent ledger and deduplication.

`knowledge_environment_check` calls public `doctor --environment-only`, optionally with `capability: "documents"` or `"libreoffice"`. It preserves the actual readiness stage and dependency details. If the MCP verified a managed npm launcher at startup, both the check and installation preflight add `--dependencies-only` because a shell shim is optional. `knowledge_environment_install` additionally requires `profile: "host"` and explicit inclusion of `environment-install` in `allowed_operations`; it calls public `setup --dependencies-only`. It prepares the chosen Python dependencies without installing the CLI package or registering a new command. Check the MCP/Node package installation and Python document capabilities separately. Missing CLI packages require the operator's ordinary package installation and reconnection. Installation has the advertised bounded environment timeout and supports normal request cancellation.

Discovery retains `timeouts.read_ms` (30 seconds), `refresh_ms` (120 seconds), `environment_ms` (900 seconds) and `shutdown_ms` (10 seconds). Its `operations_ms` contains only exposed operations and describes the main single CLI stage: source resolve/extract, repository commit, ingestion scan, maintenance prepare and patrol sync use 630 seconds; other original extra commands use 120 seconds. Health checks, compatibility path lookup, usage synchronization and shutdown are separate stages. These values are not an overall RPC deadline.

`timeouts.request_budget_version: 1` and `timeouts.requests_ms` advertise the complete RPC budget for every exposed operation. Clients use that operation's advertised value directly; a client with one connection-wide timeout uses the maximum exposed value. The public CommonJS entry `@himate/knowledge-mcp/request-budgets` provides `readRequestBudget`, `maxRequestBudget` and the 131,000 ms `DISCOVERY_REQUEST_MS` needed before the first system-info response. Missing, incomplete or invalid request directories require updating the MCP instead of guessing from a CLI-stage budget.

Execution budgets include up to two health checks, required publication or compatibility lookups, pending usage batches and the main CLI operation. One read-stage allowance covers native file checks with cooperative cancellation checks; it cannot interrupt a hung operating-system filesystem call. The client still applies the advertised whole-RPC limit, including the existing ten-second process-stop confirmation window and one second for returning the response. For example, published read advertises 161,000 ms, source extract 731,000 ms and environment installation 971,000 ms. These are upper limits; warm caches keep their existing fast paths.

Each request has one shared execution deadline while retaining individual CLI-stage limits. Expiration cancels owned work and returns `KNOWLEDGE_REQUEST_TIMEOUT` after bounded process-stop handling; an external cancellation retains `KNOWLEDGE_CANCELLED`. `KNOWLEDGE_STOP_UNCONFIRMED` takes precedence and keeps the instance fenced. Cancelling a request waiting for an existing background usage batch only cancels its wait. Managed preparation and normal shutdown keep their original inner drain limits.

The public CommonJS entry `@himate/knowledge-mcp/installation-policy` is the source for compatibility and candidate-selection rules. Installers and native/SSH launchers may use checked generated snapshots for single-file deployment. File location, owner, installation receipt and content hashes remain verified at the execution endpoint. Readiness uses the declared CLI compatibility range and required metadata capabilities; a newer compatible CLI is preserved rather than replaced with the recommended version. Generation checks keep the embedded selection rules identical to the published source.

For local verification, install the locked dependencies into a dedicated resource directory and point this package's `node_modules` directly at that entity. Set these environment variables before `npm test`:

```text
KNOWLEDGE_TEST_PYTHON=<registered Python executable>
KNOWLEDGE_TEST_CLI=<actual checked-out knowledge.py>
KNOWLEDGE_MCP_TEST_ROOT=<isolated run/work directory>
```

Tests use real CLI subprocesses and real MCP stdio, plus public-process fault injection for malformed output, compatibility metadata, lost acknowledgments and cancellation. They cover official v2 and legacy v1 clients, ordinary approved commits, original-file staging and original workflow command compatibility. Warm-read tests count business subprocesses separately from usage synchronization. These tests do not establish model-content, host UI, remote SSH, independent review quality or cross-client workflow protection.
