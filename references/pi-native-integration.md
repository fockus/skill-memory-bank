# Native Pi adapter contracts

Stage 1 replaces the opted-in subagent extension's prompt-only router with native handlers. Installation/package wiring remains Stage 5; do not copy this extension alone into the host (its sibling helpers are required).

## Contents

- [Boundary ports (contract-first)](#boundary-ports-contract-first)
- [Work invocation and recovery](#work-invocation-and-recovery)
- [Supervising long role runs (scripts/mb-supervise.sh)](#supervising-long-role-runs-scriptsmb-supervisesh)
- [Opt-in managed startup and current acceptance boundary](#opt-in-managed-startup-and-current-acceptance-boundary)
- [Session memory (Stage 2)](#session-memory-stage-2)
- [GraphRAG and vectors (Stage 3)](#graphrag-and-vectors-stage-3)
- [Guard hooks (Stage 4)](#guard-hooks-stage-4)
- [Managed entrypoint install (Stage 5)](#managed-entrypoint-install-stage-5)

## Boundary ports (contract-first)

- Command host: `registerCommand(name, {description, handler(args, ctx)})`, `sendMessage(message, options)`, `sendUserMessage(text)`.
- Common backend port: `preflight(role, task, output)`, `dispatch(key, child, options)`, `guard()`. One driver consumes the selected adapter; it never retries another engine.
- Public bridge: `events.on(name, listener) -> unsubscribe`, `events.emit(name, request)`. Nico uses version-1 `ping`, `spawn`, `stop` and advertised async completion; Tintin 0.26.3 uses its distinct per-method v2 `ping`, `spawn`, `stop`, `consume` channels and completed/failed events. No private imports or replacement executor.
- Launch preflight: public `resolveSubagentLaunchContract(input) -> {ok, contract|message}`. Parent model and available model snapshot come from the live context. Infrastructure errors halt, never inline/CLI fallback.
- Portable argv runner: fixed script path plus string argv, live project cwd, inherited environment with `MB_AGENT=pi`, finite timeout/cancellation; script failure is an exception.

Mechanical context/start restoration executes `mb-context.sh` against the bank resolved by `_lib.sh`. It injects a custom context message, not a new user request. Work uses pipeline path selection, workflow, work-plan, durable work-state, review parser/severity, budget and protected-path scripts. Other template commands explicitly forward their own instructions to the model. `/mb goal` and `/mb-goal` are MB-owned; a top-level `/goal` is never registered. Every command template has a collision-resistant `/mb-<name>` alias; legacy `/start` restoration is registered explicitly. No top-level collision-prone toolkit names are claimed.

Native role model defaults inherit the parent's current provider/model. Legacy `opus`, `sonnet`, `haiku` aliases are ignored as legacy family hints, not provider grants. Nonempty unresolved bare names refuse. Provider-qualified model overrides must be available; cross-provider execution requires explicit owner authorization bound to the current run. Native command syntax `--model provider/id --authorize-provider provider` is an owner opt-in for that invocation, never a tool-facing authorization parameter. External `codex-cli` is selected only by pipeline; its runner owns model/thinking argv, so no native override is sent. Preflight validates the actual resolved native model and refuses cross-provider agent defaults too.

Work errors preserve source identity, state slots, child receipts and output files. Concurrent commands are refused; durable source claims also protect separate sessions. Missing banks are not initialized. Unknown steps are refused rather than silently skipped. The plan's native Eval absence remains UNVERIFIED, separate from test receipts. Independent verification/review/judge and real-host acceptance are separate gates, not attested by the fixture harness.

## Work invocation and recovery

- `/work sample --range 1` and `/mb-work sample --range 1` execute the same native driver as `/mb work sample --range 1`.
- Optional flags: `--backend nico|tintin`, `--pipeline NAME`, `--workflow NAME`, `--budget TOKENS`, `--max-cycles N`, `--model provider/id`, `--authorize-provider PROVIDER`. New-run selection is explicit backend, then bank `.mb-config` `pi_subagent_backend`, then Tintin (default, ADR-013). Unsupported flags refuse instead of being interpreted by a model.
- `/mb work --cancel` stops the extension-owned active lane. An in-flight spawn retains its bounded reply handshake so cancellation can persist and stop the exact child id; normal role runs have a finite deadline. Cancellation/stop failures disclose uncertainty and retain partial files.
- `--resume-run ID` requires one exact live source/item, unchanged source/pipeline hashes, recorded backend/session and agent/model/tool contracts, and a successful implementation terminal receipt. It does not reset state, red/green evidence, budget or cycles; it repeats fresh verification/review/judge. Unreconciled implementation cancellation refuses resume rather than relaunching a potentially live writer.
- When `roles.reviewer.parallel_with: main-agent` is selected, `--main-review FILE` must supply a bound owner receipt: `{ "runId": "...", "sourceHash": "...", "itemNo": 1, "cycle": 0, "review": { "verdict": "APPROVED", "counts": { "blocker": 0, "major": 0, "minor": 0 }, "issues": [] } }`. Read identity/hash/cycle from that run's retained reports/state. Missing/stale/negative main review never closes; no automatic inline reviewer is invented. Review after a fix needs a new cycle-bound receipt.
- GO_WITH_BACKLOG validates the judge acceptance summary and registers each bound suggestion through `mb-idea.sh` before `done`. Registration failure leaves the item open.
- The per-item loop follows `commands/work.md`. Items run one at a time in the planner's wave order. `mb-work-plan.sh --verify=<verify_cadence>` decides which items get the verifier. Under `plan`/`run` (the default `medium` preset), that is the last pending item only, as a barrier after every earlier item. Other items self-check, and cadence `off` appends one `verification skipped` progress line. A verify FAIL always sends the item back to the implementer, recorded as step `verify_fail`. A review CHANGES_REQUESTED (or a severity-gate failure) and a judge NO_GO go back only when the workflow selects `fix`; otherwise they halt. Each return spends one `mb-work-state.sh cycle` (`--max-cycles`, else `loop.max_cycles`, else 2). An exhausted budget halts with the item open. Before Stage 11 of the performance-simplification plan, every item was verified and only a judge NO_GO looped.
- Not native, refused instead of approximated: ensemble review profiles (the bundled `governed` preset), non-verify fix return steps, enabled QA (`qa` in the workflow JSON), and ADaPT splitting. An implementer report with `complexity_escalation` or status `BLOCKED` halts the item with it open. Agentic planning workflows also refuse native work execution until an existing executable plan/spec is selected. The per-item loop stays native rather than being delegated to a model reading `commands/work.md`, which is what OpenCode does. Delegation would drop the deterministic receipts, budget, protected-path, session-owner and resume checks above, and run gates inline, which this adapter refuses.
- Session ownership: the settle gate sets `MB_SESSION_ID` at `session_start`, so `mb-work-state.sh` records the session on runs started from that Pi session's shell. A resume prompt fires only for runs with the same id. Live check (2026-12-13, Pi 1.10.0, `pi --no-extensions -e <extension loading only adapters/pi_native_settle.mjs> --tools bash --session-id 5e55-0000-live-check -p …` in a throwaway project): the model's `bash` call to `printenv MB_SESSION_ID` returned `5e55-0000-live-check`, so bash tool calls inherit it.

After the durable `done` gate passes, native work flips the item's DoD checkboxes through `mb-work-checkbox.sh flip`, which is the only DoD writer. An absent native Eval surface is always reported UNVERIFIED; ordinary test RED/GREEN does not manufacture native Eval proof. Protected-path postchecks use reported changed files; pre-mutation tool guards are Stage 4, not an OS sandbox. The Stage 5 installer must package all sibling helpers and prepare inherited-model role definitions before any real host rollout.

## Supervising long role runs (`scripts/mb-supervise.sh`)

A fixed wall-clock timeout is the wrong control for role runs: it kills productive long sessions and
usually loses the final receipt. Use the progress-based supervisor instead — it is host-agnostic and
wraps any role CLI (Pi, Claude Code, Codex):

```bash
bash scripts/mb-supervise.sh --out DIR [--idle-seconds 900] [--max-seconds 0] \
  [--warn-at 900,1800,3600] [--interval 5] [--grace 10] -- <command> [args...]
```

- **No total cap by default.** `--max-seconds 0` means unlimited; a run is never cut for being long.
- **Stall detection, not duration.** The supervisor samples the process tree's CPU (`ps -o time=`) and
the growth of `DIR/stdout.log`/`DIR/stderr.log`. Only when neither moves for `--idle-seconds` does it
kill (TERM, then KILL after `--grace`) and exit **124**. A quiet agent between long tool calls still
burns CPU; a truly wedged one does neither.
- **Poll a file, don't block.** `DIR/heartbeat.json` (`state`, `elapsed_s`, `cpu_s`, `bytes`, `warns`)
is rewritten every interval, and `DIR/supervisor.log` records every state change — an orchestrator can
watch progress while other work continues.
- **Soft notices instead of kills** at `--warn-at`; exit **125** is reserved for an explicitly requested
hard cap, **126** for a command that cannot start, **2** for usage.
- A killed run keeps its partial output and heartbeat, so the caller can tell "stalled" from "failed" and
re-dispatch only the missing receipt (read-only) instead of relaunching a writer.

Behavioural contract: `tests/bats/test_mb_supervise.bats` (quiet tree killed, talky and CPU-busy trees
not killed, hard cap only when asked, soft notices, pollable heartbeat, usage errors).

## Opt-in managed startup and current acceptance boundary

The minimal `pi_native_bootstrap.mjs` composition uses public Pi SDK services,
DefaultResourceLoader, AgentSessionRuntime and existing InteractiveMode. Stage 5,
not Stage 1, installs the separate owned `<agentDir>/bin/mb-pi` entrypoint. Ordinary
`pi`, PATH, aliases and foreign settings are not replaced. Under AGR-090 the opted-in
MB extension also activates pinned Tintin in ordinary Pi and binds its attributed
public factory/registry to the live session context (`inventoryScope: owned-factories`,
not a claim about all host extensions). Managed startup retains its existing binding
without activating a second engine. Duplicate services, unresolved project trust,
stale sessions and changed settings refuse dispatch; child/bridge contexts never
activate an ordinary operator root. Ordinary Pi supports Tintin; explicit Nico
still requires the optional managed startup.

The root holds process-local authority tied to actual loaded factories, a live
session and a generation. Command/tool JSON cannot create authority. Replacement,
shutdown, disposal and settings changes invalidate it. A settings change discards
the captured snapshot: merely rebinding the session cannot reauthorize an old
snapshot; a fresh factory reload is required. Late events from replaced factories
are ignored. A synchronous factory-only cwd overlay uses an owned temp sidecar,
restores cwd before any queued emissions drain and refuses asynchronous factories;
it never replaces even temporarily a foreign settings file.

Tintin mentions must be actually `off` even when Nico is selected. Candidate
model-free SDK evidence observes unchanged mention input/no reminder after binding
and SDK resource/settings reload, actual source/version/inventory, unique services,
replacement and disposal. This is not actual TUI or native-leaf execution proof.
Unsupported Tintin worktree/auto-commit, required non-builtin tools, memory and
external runner contracts refuse rather than downgrade or substitute `codex-cli`.
Optional native resume/steer are not implemented by the adapter; portable work
resume re-runs gates using retained contracts, not a hidden native continuation.

Adapter-owned leaf profiles retain source prompt/role identity and explicit tool
scope while excluding native delegation surfaces. Nico uses public launch
preflight/digests; Tintin verifies its owned terminal record/session tools/model
and consumes the result. Nico runs only when explicitly selected: before each
child it registers the public `registerSubagentCapabilityCeiling` (role allowlist,
`allowedAgents: []`, `denyExtensions: true`) and refuses launch if that fails; its
runtime tool/resource inventory is reported `UNVERIFIED` (no public child-session
inventory in Nico 0.76). **Stage 1 remains BLOCKED on actual safe, pre-model native
leaf inspection:** Tintin's public RPC overwrites `onSessionCreated`; its public
record arrives asynchronously, and a pre-aborted signal has no demonstrated
zero-request startup boundary. Do not race stop, import private managers, inject
observer extensions into the leaf, replace the executor or claim mocked records
prove runtime leaf isolation. Fixture GREEN, producer evidence, independent gates
and Stage 5 live acceptance are separate. No real-host rollout is authorized by
this candidate reference.

## Session memory (Stage 2)

`pi_session_memory_extension.ts` registers handlers synchronously and delegates to `<skill>/adapters/pi_native_session.mjs`; a missing module disables capture with a notice, never blocks Pi. New Pi v2 session files use `<date>_<hhmm>_<session-hash>.md` (`agent: pi` in frontmatter); start/reload/resume match the full `session_id`, including in legacy `<sid8>` files. Restore (`_recent.md` + `handoff/latest.md`, `MB_AUTOLOAD_CONTEXT=off`), capture (`MB_SESSION_CAPTURE=off`) and pre-compaction `mb-handoff.sh` (`MB_PRECOMPACT_HANDOFF=off`, `MB_PRECOMPACT_BUDGET`) are independent; restore and the post-compaction capsule enter model context once as custom messages, never as user input. Shutdown runs `hooks/mb-session-summarize.sh` under the inherited backend policy (Pi default: no CLI) within `MB_SESSION_LLM_TIMEOUT` (default 30 s), otherwise writes a `summary_mode: deterministic` summary (`summarized` stays false), then `mb-session-recent-rebuild.sh`. Writes are serialized process-wide and bound to the live session generation.

## GraphRAG and vectors (Stage 3)

`pi_graph_rag_extension.ts` is thin glue over `<skill>/adapters/pi_native_graph.mjs`: `code_context`, `search_code`, `graph_neighbors|impact|tests` resolve the bank of the live `ctx.cwd` via `_lib.sh` (no model-supplied bank path), run the portable scripts with a 90 s bound and the tool's abort signal, throw on nonzero exit / `ok:false` even when stdout is JSON, and label weaker answers `status: degraded` (BM25 fallback, stale graph catch-up, warnings). `session_start` dispatches `mb-graph-query.py catchup` in the background (`MB_GRAPH_CATCHUP=off`, log `codebase/.graph-catchup.log`); successful `write`/`edit` of code files inside the project append to `codebase/.graph-dirty`; structural `grep`/`bash` results get the `mb-graph-nudge.sh` hint appended when `MB_GRAPH_NUDGE=on` (off by default); `session_compact` resets its counter.
FastEmbed model files live in `FASTEMBED_CACHE_PATH`, else `~/.cache/fastembed` (same as session recall), never the OS temp dir by default; a model only present in the legacy `<tmp>/fastembed_cache` is read in place. A missing/corrupt model with a warm matrix answers with BM25 plus an `embedding model unavailable (… from <dir>)` warning instead of crashing.

## Guard hooks (Stage 4)

`pi_native_hooks.mjs` (registered by the graph extension, which ships in both install tiers) reuses the portable scripts: `write`/`edit` → `hooks/mb-protected-paths-guard.sh` (forced `MB_PROTECTED_MODE=deny`, bank `pipeline.yaml` via `MB_PATH`, the path canonicalized and made project-relative first), `bash` → `hooks/block-dangerous.sh` then the protected guard. Exit 0 allows; any other outcome — guard exit 2, crash, 15 s timeout, cancellation, malformed input — blocks before the tool runs, with a bounded reason. A successful write/edit of `<bank>/plans/*.md` runs `mb-plan-sync.sh <plan> <bank>` once, of `<bank>/specs/**.md` runs roadmap-sync + traceability-gen; failures only append a bounded note. The bank resolver walks up from a project subfolder like `mb-graph.sh`.
Limits: this is a pattern guard over Pi's built-in `write`/`edit`/`bash`, not a sandbox — other tools (custom/extension tools, `powershell`, the user's own `!` shell), interpreter-level writes and redirects the regex parser misses (e.g. absolute targets outside a git checkout) are not checked; `MB_ALLOW_PROTECTED=1` bypasses the protected guard; plans written via `bash` are not synced.

## Managed entrypoint install (Stage 5)

`adapters/pi.sh install-global-extensions` (the opt-in Pi path) also installs the `pi_native_*.mjs` helpers next to the extensions, requests exactly `npm:@tintinweb/pi-subagents@0.26.3` in `settings.json` with `extensions: []` (AGR-116). Pi installs the package; the MB extension owns its single activation, not standalone discovery. Other installed versions fail before factory activation. Upgrade replaces an unchanged installer-owned former pin in place, keeping unrelated settings. The installer does not rewrite user-owned entries: to use ordinary Pi with Memory Bank, configure exactly the pinned source with `extensions: []` instead of standalone discovery. The installer also provides the owned `<agentDir>/bin/mb-pi`; a foreign `mb-pi` refuses the install. Run `mb-pi [--with-nico] [--check] [--] [message ...]` (SDK from `MB_PI_SDK_ROOT`, the agentDir managed install, or `pi` on PATH); its managed settings view hides every configured Nico/Tintin package extension and the discovered MB extension so each loads once. `adapters/pi.sh uninstall-global-extensions` removes only unchanged owned files (ledger `.mb-pi-native-owned.json`), restores replaced files from `.mb-pi-preimages/` and keeps user edits.

If you remove native extensions separately after opting in through the full installer, the full uninstall removes its skill entry only from the settings file that the standalone removal can prove it published. If you replace `settings.json`, or if an older standalone uninstall left no proof, full uninstall leaves the file alone. In that case you can remove `~/.pi/agent/skills/memory-bank` from the `skills` array yourself.
The regular installer retires unchanged, installer-owned `/mb`, `/start`, and
`/work` prompt templates only when the native files and pinned settings are in
place **and** the local Tintin `@tintinweb/pi-subagents@0.26.3` package matches
the approved npm release's manifest and complete `src/` factory payload, with
its direct non-SDK runtime imports resolvable. A matching name and version are
not enough. Repacked or edited payloads, and installations where Node cannot
resolve those imports for the check, keep the bundled prompt fallbacks where
possible without replacing user files or links. The installer does not load
package code or verify transitive dependencies, SDK compatibility, factory
activation, or live provider readiness. The ordinary Pi loader still enforces
the exact pin.

To recover native discovery, provision the exact package through Pi's package
management in the same profile (`<agentDir>/npm/node_modules/@tintinweb/pi-subagents`
by default; use the same `MB_PI_TINTIN_ROOT` if you override it for ordinary Pi).
Keep the settings entry pinned with `extensions: []` so Pi doesn't discover a
second Tintin extension. Then rerun the regular Memory Bank installer, without
opting in to native apply again, and restart ordinary Pi. The Memory Bank
installer does not download the dependency, and ordinary Pi needs no launcher.
If native apply itself was interrupted, the installer may defer the separate
skill-settings merge rather than erase evidence of the pending write. Retry
with native apply explicitly enabled, or uninstall the interrupted install.
Current native extensions leave ordinary Pi running with prompt discovery when this local dependency is unavailable.
For the verified, unchanged legacy loader from an owned full install, a skipped native upgrade may add only `-extensions/memory-bank-subagent.ts`; native files and user overrides are left alone. If a global extension pattern might govern that path (including brace or extended glob patterns), the installer neither adds its own exclusion nor retires the fallbacks on that basis.
The installer removes its own exclusion when the approved dependency returns, or after owned uninstall has removed the legacy extension. It leaves the exclusion in place if teardown preserves a replacement extension at that path. Settings edits retain separate proof for the exact Tintin pin and exclusion on the file the installer published; independently replacing `settings.json` does not transfer either claim. Once an installer run observes that the exclusion is absent, it stops managing the entry. If you add the same line again, it remains yours and is not removed by recovery or uninstall. For unverified installs, restore the pinned package or explicitly opt in to native repair; review any conflicting settings yourself.
