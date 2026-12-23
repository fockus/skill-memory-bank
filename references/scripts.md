# Scripts reference

Every script under `scripts/`, grouped by area. `SKILL.md` keeps only the entry points agents call
directly; this file is the single full table (the doc-count test checks it against `scripts/`).

## Contents

- [Bank core](#bank-core)
- [Plans and specs](#plans-and-specs)
- [Work loop, review, drive and flow](#work-loop-review-drive-and-flow)
- [Graph and search](#graph-and-search)
- [Session memory](#session-memory)
- [Coordination and agreements](#coordination-and-agreements)
- [Team runs and resource locks](#team-runs-and-resource-locks)
- [Install and maintenance](#install-and-maintenance)
- [Internal libraries](#internal-libraries)

## Tools — shell scripts

All scripts live in `scripts/` next to this `SKILL.md`. In global installs, the bundle is typically available through host aliases:
- Claude Code: `~/.claude/skills/memory-bank/`
- Codex: `~/.codex/skills/memory-bank/`
- Cursor: `~/.cursor/skills/memory-bank/`

Scripts work with `.memory-bank/` in the current directory or through the `mb_path` argument.

### Bank core

| Script | Purpose |
|--------|---------|
| `_lib.sh` | Shared helpers sourced by other scripts |
| `_lib_users.sh` | Multi-user bank helpers (sourced by `_lib.sh`): `mb_user_nick`, `mb_user_dir`, `mb_users_rebuild` |
| `_lib_plans.sh` | Plan state (sourced by `_lib.sh`; hooks source it alone): `mb_plan_status`, `mb_plan_closed`, `mb_active_plan` — the one "active plan" definition |
| `_mb_skill_python.py` | Interpreter bootstrap for Python entry points: re-execs once under `$MB_PYTHON` or the wheel install's `<prefix>/bin/python3` when a bare `python3` cannot import `memory_bank_skill` |
| `_install_options.sh` | Sourced by `install.sh`: install options and file ownership when no previous install manifest exists (`pipx install --force`, a cleaned Homebrew keg) |
| `mb-context.sh [--deep]` | Build context from core files (`STATUS` + `plan` + `checklist` + `RESEARCH` + codebase summary). `--deep` shows full codebase docs, `--full` disables the per-file byte cap (`MB_CONTEXT_MAX_BYTES` / `context_max_bytes`, default 12 KB) |
| `mb-statusline.py [--install]` | Claude Code statusline showing context-window fill `%` (`used/limit`, 1M-aware) + model · branch · project. Reads the status JSON on stdin; `--install` wires it into `~/.claude/settings.json` (backup, no clobber) |
| `mb-search.sh <q> [--tag t]` | Keyword search across the memory bank. `--tag` filters via `index.json` |
| `mb-note.sh [--track <name>] <topic>` | Create `notes/YYYY-MM-DD_HH-MM_<topic>.md`; a Russian topic is written in Latin letters. Collision-safe (`_2` / `_3`) |
| `mb-idea.sh <title> [HIGH\|MED\|LOW]` | Capture a new idea in `backlog.md` with monotonic `I-NNN` |
| `mb-idea-promote.sh <I-NNN>` | Promote an idea (I-NNN) into an active plan |
| `mb-backlog-migrate.sh [--dry-run\|--apply] [mb_path]` | Migrate a legacy `backlog.md` to the state machine (token table, `Out of scope` move, typed `[SPEC:]` entries) with backup |
| `mb-bank-lint.sh <roadmap\|backlog\|all> [--mb PATH]` | Read-only lint of roadmap frontmatter and `backlog.md`: one `severity=… code=…` line per finding |
| `mb-qa-bug.sh [--mb B] add\|set\|list` | QA bug registry `qa/bugs.md`: monotonic `BUG-NNN`, severity `critical\|major\|medium\|low`, open-title dedupe, status `open\|fixed\|wontfix` |
| `mb-qa-bug.sh [--mb B] list --json [--open] [--run ID]` | Bugs in the normalized review shape (`counts` `{blocker,major,medium,minor}` + `issues`); `--run` keeps one run's bugs |
| `mb-qa-bug.sh [--mb B] gate --run ID [--gate JSON]` | Apply `qa.gate` (max open bugs per severity) to one run's open bugs through `mb-work-severity-gate.sh`; a pass also needs `qa/runs/ID/report.md` with an executed (PASS/FAIL) scenario and no BLOCKED/SKIP; exit 0 pass · 1 fail · 2 input error or no QA evidence |
| `mb-adr.sh <title>` | Capture an Architecture Decision Record in `adr.md` (ADR-NNN) |
| `mb-adr-migrate.sh [--dry-run\|--apply] [mb_path]` | Move ADR blocks/lines from `backlog.md` into `adr.md` verbatim, sorted by ID (idempotent, `.bak` backup) |
| `mb-init-bank.sh` | Deterministic, locale-aware `.memory-bank/` scaffolder |
| `mb-config.sh` | Memory Bank config resolver + locale auto-detector; `set publish_gate block\|warn\|block-without-ci` (AGR-142) |
| `mb-metrics.sh [--run]` | Language-agnostic metrics (12 stacks). `--run` captures `test_status=pass\|fail` |
| `mb-index.sh` | Registry of all entries (core + notes/plans/experiments/reports) |
| `mb-index-json.py` | Build `index.json` (frontmatter notes + lessons headings). Atomic write |
| `mb-drift.sh` | 8 deterministic drift checkers (path, staleness, script coverage, dependency, cross-file, index sync, command, frontmatter) |
| `mb-doc-toc.py [--check] <file>` | Rewrites the `<!-- toc:start -->…<!-- toc:end -->` block of a long command file (read-whole line with the line count, one `L<start>–L<end>` row per `##` section); `--check` exits 1 when stale (a test runs it on `commands/team.md`) |
| `mb-progress-chain.sh` | `--rebuild-tail` / `--verify` the `progress.md` append-only hash chain (`index.json:progress_chain`); CRITICAL drift on tamper (handoff-v2) |
| `mb-rules-check.sh` | Deterministic rules enforcement (SRP / Clean Architecture / TDD delta) |
| `mb-rules.sh render\|sync\|list\|enable\|disable\|add\|remove\|init` | Managed `## Key rules` block at the top of CLAUDE.md / AGENTS.md (after the language block). `render --target=project\|global` prints it; `sync --scope=project\|user` writes existing project / global host files; the selection subcommands edit the scope's `key_rules` profile field and re-sync (`/mb rules`, install onboarding `init --interactive`) |
| `mb-done-gates.sh` | Mandatory `/mb done` gate set (tests + rules + placeholder scan); `--force --reason` records a NOTE in `progress.md` (handoff-v2); tests run through `mb-evidence.py` (`--changed-since HEAD` with a git remote, `--full` without one) |
| `mb-evidence.py test\|review\|check\|digest` | Tool-recorded evidence keyed by the working-tree digest: runs a test command itself (`--full` = whole suite, `--changed-since <ref>` = the affected tests, both reused for an unchanged tree; `--against <ref>` = red proof on base code in a temporary worktree), records one independent review of the diff, `check fast-track` gates the small-tier fast track (`references/effort-tiers.md`), `check publish [--rev] [--ask]` the push/PR by `publish_gate` (AGR-142) |
| `mb_evidence_store.py` | Tree digest, bounded command runs, sealed records and the base-code rerun behind `mb-evidence.py`. Not a standalone entry point |
| `mb-guard-level.sh <model>` | Control level of a model — light, bounded or strict — from one table for every code agent; `guard_levels=<glob>:<level>,…` in `<bank>/.mb-config` goes first (AGR-190) |
| `mb-topic.py new\|check\|pack\|refresh` | Topic pages `wiki/<topic>.md`: one page of at most 8000 characters per topic, a source behind every fact. `refresh` runs one model over the new source lines and writes only a page that passes the check; the end of a session does it for pages with 10 or more new lines, once a day (`topic_wiki=off` in `.mb-config` stops it) |
| `mb-exec.py` | Runs one task with an external model (Pi, Codex) and accepts it by facts: allowed files, no commit, a passing check; Pi runs in the macOS sandbox |
| `mb_evidence_merge.py` | GitHub merge pinned to the tested PR head SHA behind `mb-evidence.py merge` (`merge_gate=block`). Not a standalone entry point |
| `mb_evidence_review.py` | Fast-track review prompt, report parsing and the review record (keyed by diff digest) behind `mb-evidence.py`. Not a standalone entry point |
| `mb_review_rounds.py prepare\|record\|dispute` | Full-track review rounds on the same review record (`track: full`): `mb-review.sh` reuses an unchanged diff's review (exit 3) and narrows a later round to the changes since the last one plus earlier findings; `record` stores a parsed review, `dispute` attaches the implementer's reason to a finding for the lead or judge |
| `mb-test-run.sh [--changed-since <ref>] [--files <list>] [--allow-full]` | Structured test runner with per-stack output parsing → strict JSON; runs every detected stack (bats + pytest + go); the flags run only tests related to the changed files (an unmapped file runs its package's tests; nothing mapped → `selection: "none"`, never a full run; `reason` says which). A selection over half the suite's test files runs nothing (the full suite runs before a release) unless `--allow-full` |
| `_test_select.sh` | Helper sourced by `mb-test-run.sh`: test-stack detection and targeted test selection (naming convention + code graph) |
| `mb-find-polluter.sh <path> <test_glob>` | Bisect which test creates an unwanted file/state (runs each test file via `npm test`, stops at the first polluter). Used by `mb-debugger`; adapted from superpowers (MIT) |
| `mb-checklist-prune.sh [--apply]` | Compact `checklist.md` to the v2 format — fold a plan's per-stage blocks into one `## <title> — k/n` block, move closed plans and fully-done `plans/done`-linked sections **verbatim** into `progress.md`. Cap `MB_CHECKLIST_MAX_LINES` → `.mb-config` `checklist_max_lines=` → 100; still over cap → exit 3 with a per-plan diagnostic (live work is never cut). **Rule: `checklist.md` = open TODO only; commit hashes / test counts / closeouts go to `progress.md`.** Composed by `mb-core-cap.sh fix` |
| `mb-checklist-v2.py <cmd>` | Single reader/writer for the `checklist.md` v2 format (`plan` / `apply` / `upsert` / `flip` / `extract`), used by `mb-checklist-prune.sh`, `mb-plan-sync.sh`, `mb-plan-done.sh` and `mb-work-checkbox.sh` |
| `mb-status-rotate.sh [--keep N] [--dry-run|--apply]` | Archive dated `## ` sections of `status.md` past the newest N (default 3) into `progress.md` as `## [status archive] …` blocks, through the locked append-only helper. Undated sections (`## Current phase`, `## Open backlog`) never move. Called by the actualize step (`/mb done`, `/mb update`) before `status.md` is rewritten |
| `mb-core-cap.sh check\|fix [--mb <path>] [--json]` | Hard line caps for the two core registries (AGR-043): `status.md` = current state, `checklist.md` = plans in flight, everything else in `progress.md`. `check` prints `status_lines/status_cap checklist_lines/checklist_cap over=<csv|none>` (exit 1 when over); `fix` composes `mb-status-rotate.sh --apply` + `mb-checklist-prune.sh --apply` and re-checks — exit 1 = still over (dispatch MB Manager `actualize --strict`), exit 3 = live plans do not fit (owner decision, never a trim). Caps `MB_STATUS_MAX_LINES` / `MB_CHECKLIST_MAX_LINES` → `.mb-config` → 60 / 100; `MB_CORE_CAP=off` disables |
| `mb-compact.sh [--apply]` | Status-based compaction decay — archive old done plans + low-importance notes |
| `mb-handoff.sh` | Handoff capsule manager — `--actualize` / `--read` / `--rotate` a ≤1500-byte session capsule under `handoff/` (handoff-v2) |
| `mb-tags-normalize.sh [--apply]` | Levenshtein-based tag synonym detection + merge across `notes/` |
| `mb-roadmap-sync.sh` | Regenerate `roadmap.md` autosync block from `plans/*.md` frontmatter |
| `mb-traceability-gen.sh` | Regenerate `traceability.md` from specs + plans + tests |
| `mb-language.py` | `/mb language`: per-project response / code-comment language as a managed block at the top of the project's `AGENTS.md` and `CLAUDE.md` (`set`, `off`, `show`) |
| `mb-context-slim.py` | Slim a full agent prompt on stdin → terse version on stdout |
| `mb-cost-report.py [--project <dir>] [--since N] [--json]` | `/mb cost` engine: mine Claude Code transcripts (`~/.claude/projects/<slug>/`) into per-session, per-subagent-role and per-work-item (`mb-work-state.sh init` → `mb-work-checkbox.sh flip`) cost. Parsing in `memory_bank_skill/cost_report.py` |
| `mb-effort-report.sh [--json] [--repo <dir>] [--since <ref> [--until <ref>]] <session.jsonl>…` | Per-task effort: tokens (usage deduped per message id, subagent transcripts folded in), wall / active duration, turns, tool calls, dispatches, test / full-suite runs, test cases and docs written; with a git range — tests, docs and code lines added. Read-only, no network |
| `mb-profile.sh` | Rule profile manager: `init`, `show`, `path`, `validate`, `set` — user/project scopes |
| `mb-glossary.sh` | Atomic upsert of a single `<term> — <definition>` line in `<bank>/glossary.md`; term and definition are read from files, so no quoting loss (REQ-017) |
| `mb-secret-scan.sh` | Canonical secret-scan dispatcher (`transcript` and `brief-input` policies); patterns are single-sourced from `mb-import.py`, never a second regex set |
| `mb-backlog-state.sh` | Backlog state machine, hierarchy, and briefs: `transition <I-NNN> <STATE>`, `annotate --brief --parent` |

### Plans and specs

| Script | Purpose |
|--------|---------|
| `mb-plan.sh <type> <topic>` | Create `plans/YYYY-MM-DD_<type>_<topic>.md` with `<!-- mb-stage:N -->` markers |
| `mb-plan-sync.sh <plan>` | Synchronize a plan ↔ checklist + roadmap + status (idempotent) |
| `mb-plan-done.sh <plan>` | Close a plan: `⬜→✅` + move to `plans/done/` |
| `mb-ears-validate.sh <file>` | Validate REQ bullets against the 5 EARS patterns |
| `mb-req-next-id.sh` | Emit the next monotonic `REQ-NNN` identifier |
| `mb-sdd.sh <topic>` | Create a Kiro-style spec triple under `specs/<topic>/` (requirements / design / tasks). Scaffolds an optional `## Scenarios` (GIVEN/WHEN/THEN) section |
| `mb-scenario-extract.py <file>` | Extract `<!-- mb-scenario:N -->` GIVEN/WHEN/THEN blocks → normalized test-plan (JSON Lines: covers + steps + stable `test_id`). `--validate` checks present scenarios are well-formed. Opt-in layer; absent scenarios → empty/no-op |
| `mb-spec-validate.sh <topic\|spec-dir\|spec-file>` | Validate spec triple integrity (EARS, parseable tasks, per-task Covers/DoD/Testing, no REQ orphans). Present GIVEN/WHEN/THEN scenarios are structure-checked; `--require-scenarios` (opt-in) enforces ≥1 scenario per REQ; `--require-tests` (opt-in) enforces ≥1 covering test per REQ (scans `<repo>/tests`, `<mb>/tests`, or `MB_TEST_ROOTS`). `--json` mode for structured output |
| `mb-spec-tasks-migrate.sh <topic\|tasks-file> [--apply\|--dry-run]` | Migrate legacy `## N. ...` tasks to `<!-- mb-task:N -->` format. Dry-run default, --apply writes backup before changes, idempotent |
| `mb-openspec.sh` | Thin dispatcher for the OpenSpec import adapter: `import\|list\|status\|sync` → `mb-openspec.py` |
| `mb-openspec.py` | One-way OpenSpec `changes/<id>/` → MB spec triple `specs/<topic>/` import + drift-aware `list`/`status`/`sync` (opt-in `--normalize` LLM slot layer) |
| `mb-brief.sh` | Deterministic helper behind `/mb brief`: `create` (topic + candidate + `--input` documents), `context`, `accept` — the file effects of the brief stage live in a script, not a prompt |
| `mb-brief-validate.sh` | Structural validator for a brief one-pager — section order, required fields, single-page budget |
| `mb-estimate-check.sh` | Deterministic size-estimate validator: the `/mb discuss` context estimate and the spec-triple / candidate budget gate. No LLM, no PyYAML |
| `mb-interview-artifact-check.sh` | Deterministic structural validator for `/mb discuss` interview artifacts — `plan`, `--require-closed`, `--print-digest`. No LLM |
| `mb-interview-artifact-write.sh` | Deterministic writer for `/mb discuss` file effects: atomic publish, and byte-identity of a rejected target is a script-proven fact rather than a prompt promise |
| `mb-sdd-candidate.sh` | Candidate lifecycle for `/mb sdd` generation: the seam separating a GENERATED `tasks.md` from an ACCEPTED one (`<bank>/tmp/sdd/<topic>/tasks.candidate.md`) |
| `mb-sdd-self-check.sh` | Deterministic executor of the C8 generation self-check battery over a published draft triple, so `commands/sdd.md` decides draft→ready by exit code, not prompt judgement. Pure checker — writes nothing |
| `mb-sdd-review-result.sh` | Executable owner of the spec-review exit codes: validation, the append-only record, and 0/1/2 — `commands/sdd.md` owns only the model dispatch |
| `mb-sdd-layers-render.py` | Deterministic renderer for the test-layer tasks and the `## Quality DoD` block |
| `mb-quality-dod.sh` | Render the one canonical `## Quality DoD` block; the orchestrator runs it ONCE per item and hands the same file to implementer, reviewer, and judge |
| `mb-rules-resolve.sh` | Resolve the rule sources a spec is judged against — `discovery` and `validation` modes behind one JSON contract |
| `mb-contract-gate.sh` | Execute a spec's Contract-checkers registry (the fenced ```json``` block of the `**Layer:** contract` task) |

### Work loop, review, drive and flow

| Script | Purpose |
|--------|---------|
| `mb-pipeline.sh` | Manage the project's `pipeline.yaml` (spec §9) |
| `mb_pipeline_adopt.py` | `mb-pipeline.sh pins` / `adopt-defaults`: values pinned above the shipped default; `--yes` applies them with a backup |
| `mb-pipeline-validate.sh` | Structural validation for `pipeline.yaml` (spec §9) |
| `mb-work-resolve.sh` | Resolve `<target>` arg into a plan/spec path (spec §8.2) |
| `mb-work-range.sh` | Emit per-stage indices (plan mode) or per-sprint paths |
| `mb-work-plan.sh` | Emit per-stage execution plan as JSON Lines (spec §8) |
| `mb-work-budget.sh` | Token budget tracker for `/mb work --budget` |
| `mb-supervise.sh --out DIR [--idle-seconds N] [--max-seconds N] [--warn-at S,...] -- <command>` | Runs a role command without a wall-clock cut-off: kills only a stalled process tree (no CPU or output growth for `--idle-seconds`, exit 124), an explicit `--max-seconds` cap exits 125; writes stdout/stderr logs, `heartbeat.json` and `supervisor.log` in `--out` ([pi-native-integration.md](pi-native-integration.md)) |
| `mb-work-protected-check.sh` | Match files against `pipeline.yaml:protected_paths` |
| `mb-work-review-parse.sh` | Validate reviewer output for `/mb work` review-loop |
| `mb-work-severity-gate.sh` | Apply `pipeline.yaml:severity_gate` to review counts |
| `mb-work-trend.sh` | Review-cycle trend: weighted score (10×blocker + 3×major + 1×minor) vs the previous cycle → `improving` / `stagnant` / `regressing` / `null` (work-loop-v2 G2) |
| `mb-work-pivot.sh` | Decide `refine` / `pivot_in_role` / `pivot_via_architect` from the trend + cycle count, instead of grinding the same fix (`pivot_after_cycles`, `pivot_escalate_to_architect_on`) |
| `mb-work-contract.sh` | Per-stage "what done means" contract under `<bank>/contracts/<topic>_stage-<N>.md` — `create` / `read` / `validate` / `path`; the reviewer can judge against it |
| `mb-workflow.sh` | Resolve the active workflow + per-step `model`/`thinking` config from `pipeline.yaml` for `/mb work` |
| `mb-drive.sh` | `/mb drive` CLI: `start` (run file `.drive/<run_id>.json`), `resume`, `phase execution` (planning gate), `next` (ONE action: `plan` / `work` / `team` / `pivot` / `qa` / `wait` / `final_qa` / `stop_*`), `returned` (budget, stalls, QA, goal ticks), `status` |
| `mb-drive-stop.sh` | Drive stop telemetry: `record --reason\|--action` writes the stop into the run file, the `mb-flow` fence and `progress.md`; `state` / `path` print the selected run file |
| `mb_drive_state.py` | Drive run files `.drive/<run_id>.json` and run selection; `start`, `resume`, `returned`, `stop` behind `mb-drive.sh` |
| `mb_drive_decide.py` | Drive facts, the pure `decide()` table behind `next`, the planning gate (`phase execution`) and `status` |
| `mb_drive_qa.py` | Drive final QA: `selection` prints the final run id and the run's `@<topic>` selectors; blocking bugs become fix plans |
| `mb_goal_evidence.py` | Goal evidence links (`plan:` / `check:`) behind `mb-goal-acceptance.sh`: plan closure, lazy checks, `--tick` |
| `mb-work-state.sh` | Durable `/mb work` loop-state + `max_cycles` enforcement; `qa-cycle [--max N]` counts QA re-runs (default 3, exit 3 when exhausted); optional per-run isolation/claim under `MB_WORK_PARALLEL` |
| `mb-work-close.sh` | `mb-work-state.sh close <item>`: protected-path check, `done`, checkbox flip and graph catch-up in one call, run id and source from the run state |
| `mb-work-checkbox.sh` | Deterministic DoD-checkbox flip, gated on the run's work-state phase (single-writer for `checklist.md`) |
| `mb-work-diff.sh` | Baseline-scoped diff for a `/mb work` run — feeds verify/review with the stage's own changes only |
| `mb-work-progress-append.sh` | Locked, atomic, append-only writer for `<bank>/progress.md` (safe under concurrent runs) |
| `mb-work-codex-preflight.sh` | Fail-safe codex CLI availability/auth health-check before a cross-model review wave |
| `mb-agent-caps.sh` | Capability-aware dispatch: resolve CLI transport (pi/opencode/codex/claude-agent) + concrete model per role by probing CLI presence and model availability |
| `mb-reviewer-resolve.sh` | Pick the active reviewer agent name |
| `mb-review.sh` | Review orchestrator entry point: deterministic 5-section payload assembly (diff + calibration examples + test evidence + auto-findings), model-agnostic, `--emit-payload`/`--input` |
| `mb-review-cache.sh` | Touched-file test-evidence cache: `compute_touched_sha` + TTL HIT/MISS resolution under `.memory-bank/tmp/` |
| `mb-review-examples.sh` | Layered calibration-example loader: project-over-skill precedence by `example_id`, fence-aware parser, per-category rotation, path-traversal/symlink-safe; renders the `## Calibration examples` payload section |
| `mb-diff-scope.sh` | L5 diff-scope backstop: compare changed files against an allowed glob scope and report out-of-scope changes (exits 0, JSON report; ADR-4) |
| `mb-fanout.sh` | Stateless fan-out helper: run N branch prompts concurrently via background jobs, capture JSON results, and aggregate into one object — exit-code authority for failed branches (REQ-DF-084) |
| `mb-flow-branch-sink.sh` | Per-branch result sinks with write-once discipline for `<!-- mb-flow -->` fence: each parallel branch writes to its own `.mb-flow/branch-<i>.json` to prevent races (ADR-9) |
| `mb-flow-route.sh` | Deterministic route resolver: apply route-floor rules (REQ-DF-022) to an LLM-proposed or user-supplied route and write the resolved `route:` into the `<!-- mb-flow -->` fence in status.md |
| `mb-flow-sync.sh` | Regenerate the `<!-- mb-flow -->` runtime fence in status.md: emit route, phase, checks, gate, last-verify-sha, stall-count, and stop-reason fields (REQ-DF-030/031/032, REQ-DR-033) |
| `mb_flow_busy.py` | Closure-gate busy predicate (I-288): exit 0 + summary when an open `/mb team` has dispatched/verifying/reviewing/fixing tracks or a `/mb work` run is in progress, both within `--max-age-min`; exit 1 idle |
| `mb-flow-verify.sh` | THE firewall fan-out: run route-relevant check runners, normalize verdicts via `mb-work-severity-gate.sh`, and exit 0/1/2 — the sole exit-code authority of the dynamic-flow firewall (ADR-3) |
| `mb-goal-acceptance.sh` | L5 goal-acceptance aggregator: parse `## Acceptance criteria` checkboxes in goal.md and report whether every criterion is satisfied (exits 0, JSON report; REQ-DF-042) |
| `mb-goal-validate.sh` | Validate a goal.md before a Dynamic Flow run: enforce required sections, acceptance-criteria items, and field completeness — fail-loud exit 1 on malformed goals (REQ-DF-004) |
| `mb-lint-run.sh` | L5 lint runner: auto-detect project stack via `mb-metrics.sh`, map to linter (ruff/shellcheck), run it, and report findings (exits 0, JSON report; ADR-3; unknown stack = SKIP) |
| `mb-no-todo.sh` | L5 residual-placeholder runner: scan target files for TODO/FIXME/HACK markers, reusing `mb_rules_check_lib.sh::scan_placeholders` patterns and exemptions (exits 0, JSON report; REQ-DF-042) |
| `mb-subinvoke-resolve.sh` | Resolve the per-agent shell sub-invoke command template for the active agent (mirrors `mb-reviewer-resolve.sh`); used by `mb-fanout.sh` to bake `--cmd` when the operator does not supply one (REQ-DF-082) |

### Graph and search

| Script | Purpose |
|--------|---------|
| `mb-codegraph.py` | Code graph orchestrator. Extractors in `memory_bank_skill/`: `codegraph_python` (stdlib `ast`), `codegraph_shell` (Bash/Bats via stdlib `re`) — both always on — `codegraph_treesitter` (multi-language, opt-in), `codegraph_analytics` (communities/cohesion/betweenness, optional networkx — `hooks/mb-semantic-bootstrap.sh` installs it with tree-sitter, and the builder re-execs under that venv), `codegraph_cochange` (git co-change edges via opt-in `--cochange`) |
| `mb-graph.sh` | Short front door the hooks print: `who-calls\|impact\|tests <Symbol>`, `status`, `search "<query>"` (one token → BM25, phrase → embeddings); finds the bank from any project subdirectory; exit 4 = no Memory Bank |
| `mb-graph-query.py` | Query `codebase/graph.json`: `neighbors`, `impact`, `tests`, `explain`, `summary` with JSON/markdown output |
| `mb-code-context.py` | GraphRAG-lite evidence pack: optional semantic candidates + graph expansion + text/read fallback |
| `mb-rag.py status\|init\|update` | Plain `status` is read-only; `status --auto-refresh` may queue a bounded refresh of an enrolled index. `init` selects a model, `update` rebuilds on request. [Setup and refresh limits](code-graph.md#project-code-search-with-qwen3-or-perplexity). |
| `mb-semantic-search.py` | Semantic code search over `graph.json` (+ wiki): `--backend auto` (embeddings when `fastembed` installed, else pure-Python BM25 — the $0 zero-dep base), `--source-only`, disk cache in `.index/codesearch/` warmed by `/mb graph --apply`. Modules in `memory_bank_skill/`: `semantic_search`, `semantic_embeddings`, `codegraph_loader` |
| `mb-wiki.py` | `/mb wiki` engine (deterministic prep): `plan`/`packs`/`write-article`/`merge-edges`/`index`. LLM articles + surprising-connection edges via host subagents. Modules: `wiki_evidence`, `wiki_store` |

### Session memory

| Script | Purpose |
|--------|---------|
| `mb-session-doctor.sh` | Diagnose session-memory subsystem health (unsummarized sessions, missing index/adapters, legacy stubs) |
| `mb-session-spend.sh` | Session token-spend tracker (sprint context guard) |
| `mb-session-recent-rebuild.sh` | Regenerate `session/_recent.md` from `session/*.md` (keeps newest `MB_RECENT_KEEP`; deterministic, idempotent) |
| `mb-recap.sh <sid>` | `/mb recap`: reconstruct a full `progress.md` entry from `session/<sid>*.md` via one Haiku call, replacing that session's auto-capture stub idempotently (`recapped` frontmatter). Missing session → exit non-zero, no writes; real entry already present → refuse |
| `mb-conflicts.sh [--judge] [--threshold N]` | `/mb conflicts`: report memory entries with high lexical overlap **and** opposing/replacement assertions (en+ru markers) as conflict candidates — `$0` pass (token-set Jaccard > `N`, default 0.3) over `notes/` + `lessons.md` + recent `progress.md`, zero LLM calls. `--judge` confirms/rejects each pair via one Sonnet call + prints a suggested `[SUPERSEDED: YYYY-MM-DD -> <ref>]` marker. PRINT-ONLY — never writes to any bank file |
| `mb-consolidate.sh [--apply] [--days N]` | `/mb consolidate`: fold sessions older than `N` days (default 30) that cluster by shared files / lexical overlap into 5–15 line `notes/` candidates, archive those session files VERBATIM → `session/archive/`, and move their contiguous auto-capture progress STUBS VERBATIM → `progress-archive.md`. Zero LLM calls. Dry-run is the DEFAULT (writes nothing — bank byte-identical); `--apply` performs it. Real progress entries are immutable and never move |
| `mb-auto-commit.sh` | Local bank checkpoint at `/mb done` or Stop, enabled by the user profile or `MB_AUTO_COMMIT=1`. `--force` allows a manual checkpoint. Preserves unrelated staging, never pushes. |
| `mb-freshness.sh [--porcelain\|--stop-nudge\|--banner]` | Deterministic MB-vs-code drift alarm (`behind`/`dirty`); drift-gated Stop nudge + SessionStart banner (`MB_DRIFT_WARN_COMMITS`/`MB_DRIFT_WARN_DIRTY_LINES`, opt-out `MB_FRESHNESS_BANNER=off`). See `docs/concepts/session-memory.md` for the auto-commit recipe |
| `mb-session-prune.sh` | Archive contentless session stubs out of `<bank>/session/` into `session/archive/stubs/`; dry-run is the default, `--apply` performs the move. Also flags/repairs bloated files (`>MB_SESSION_BLOAT_BYTES`) with post-`## Summary` bullets |
| `mb-session-repair.sh [--apply] <file>` | Repair a session file corrupted by the legacy append-after-`## Summary` bug: move turn-bullets back into `## Live log`, reset `summarized=false`, re-cap over-long bullets, keep a `archive/pre-repair/` backup. Dry-run default, idempotent, fail-safe |
| `mb-settings-ensure-timeout.py` | Surgically ensure the SessionEnd `mb-session-end.sh` hook command carries a per-command `timeout` so the Haiku summarizer is not SIGKILLed before writing `## Summary` |

### Coordination and agreements

| Script | Purpose |
|--------|---------|
| `mb-coord.sh active [--tail N]` / `mb-coord.sh append --type <T> --title <t>` | Read/write the cross-session board `COORDINATION.md` without loading it: `active` prints active FREEZEs (tagged, plus `[legacy]` ones declared in a **bolded** body marker), HANDOVERs with no ACK, the last N entries (default 3) and a `board: <entries>, <bytes>` line — a few hundred bytes instead of hundreds of KB. `append` writes `## <TYPE> · YYYY-MM-DD · <title>` through a locked atomic append. `active` starts with the running tracks from `reports/*/team.json`. `compact [--keep-days N] [--dry-run]` moves everything that is no longer current into `archive/coordination/<YYYY-MM>.md`; `append` does it after every write. No board → `no board`, exit 0 |
| `mb-agents.sh register\|status\|heartbeat\|update\|peek` | External-harness coordination on the agents-board plugin's bank (`$HERMES_HOME/.memory-bank/agents/`): register as `kind=session` with `platform=<harness>`, list active/all rows with filters (`status --json` prints the same rows as a JSON array), heartbeat the liveness touch (never resurrects a finished entry), change the task or finish with a summary, and print a framed peek. Imports the plugin's own `registry`/`peek`/`frame` modules — a missing plugin is exit 3, never a reimplementation |
| `mb-inbox.sh send\|read\|confirm\|pending` | Thin wrapper over the plugin's own `inbox` module: `send <id> <text> [--urgent]` appends one scrubbed record (`--urgent`, plugin 0.5.0, also asks the plugin for the owner's notify copy on its own 20/h bucket; quiet hours do not apply, and a disabled notify config answers `urgent copy skipped: notify_disabled` without failing the send); `read <id>` prints unread messages and the batch's `position-token:` on stderr; `confirm <token>` consumes only that printed batch after processing (messages appended in between stay unread); `read <id> --clear-read` consumes immediately in the same command and is not an acknowledgement for an earlier read; `pending [--json]` lists unread state without consuming — effective position is `max(.pos, .qpos)`, so a JSON row is `{agent, unread_bytes, oldest_pending_line_iso}` (`oldest_pending_line_iso` is null when the unread span starts with no parseable record; human line otherwise), exit 0, never writes a position |
| `mb-notify-send.sh "<text>"` | One owner-chat line through the agents-board plugin's own notify seam: imports `notify` (same synthetic-package path as `mb-inbox.sh`), reads `settings.notify` from the gateway `config.yaml`, takes the token from env or `<hermes home>/.env` (never echoed), applies quiet hours (a digest is non-urgent), spends one token under the same `max_per_hour` policy numbers (default 10) — the bucket is process-local, so this one-shot CLI starts full and the gateway's failure notifications keep their own bucket (no starvation in either direction) — and prints the Bot API receipt JSON (`sent`, `message_id`, `chat_id`). Exit 0 sent · 2 usage · 3 plugin missing · 4 notify disabled/unconfigured · 5 quiet hours · 6 rate limited (defensive only: a fresh process starts with a full bucket, unreachable from the CLI) · 7 send failed |
| `mb-heartbeat.sh [--agents-dir <dir>\|--mb <bank>] [--state <path>] [--now <iso>] [--min-age-minutes N]` | The whole coordination-heartbeat decision for the cron relay, no LLM and no send: reads pending inboxes with the plugin's read-only `max(.pos, .qpos)` math, keeps rows older than 5 minutes (a `null` oldest — a corrupt/unparseable tail — is digest-worthy immediately and labelled `неизвестен/битые записи`), computes the canonical-row sha256 signature and compares it with `<hermes home>/cache/scratch/heartbeat-last.json`, and honours quiet hours without consuming the digest (no state write, so it fires after the window). Prints one JSON line `{action: digest\|unchanged\|quiet, digest_text, rows}` and exits 0; the caller sends `digest_text` through `mb-notify-send.sh` only for `digest`. Never writes `.pos`/`.qpos`, never appends to an inbox |
| `mb-peek.sh <agent_id> [--lines N]` | Thin wrapper over `mb-agents.sh peek`: the framed (untrusted-data) tail of another agent's context |
| `mb-agree.sh` | Single writer for the running list of agreements (`agreements.md`): `add\|scope\|defer\|reject\|done\|supersede\|question\|resolve\|list\|review\|sync\|promote` + managed-block sync; in a multi-user bank `add`/`question` go to `users/<nick>/agreements-pending.md` and `promote` numbers them |
| `mb_agree_life.py` | Agreement lifetime behind `mb-agree.sh`: when a plan / spec / commit scope is done, overlap of a new statement with standing rules, `review` candidates |
| `mb_overlap.py` | Token-set Jaccard overlap shared by `mb-conflicts.sh` and `mb_agree_life.py` |
| `mb_agree_pending.py` | Pending decisions of a multi-user bank behind `mb-agree.sh add\|question\|promote` |
| `mb-users.sh` | Multi-user bank: `whoami`, `build` (shared status/roadmap/checklist from `users/*/`), `enable`, `migrate [--user] [--dry-run]` |
| `mb_users_build.py` | Deterministic builder of the shared views behind `mb-users.sh build` |
| `mb-install-project.sh` | `install.sh --scope project`: skill, commands and AGENTS.md block inside one project (claude-code, pi, codex, hermes), nothing under `$HOME` |

### Team runs and resource locks

| Script | Purpose |
|--------|---------|
| `mb-team.sh` | `/mb team` dispatcher: `init`, `track add\|set`, `plan`, `prompt`, `next`, `status`, `collect`, `checkpoint`, `commit`, `verdict`, `known-red`, `close`, `review start\|gate\|external\|ingest`. Stateless `next` plus the single writer of `reports/<topic>/team.json`; refuses a cwd inside a bank; no push path |
| `mb-console.sh` | `line <track> <status> <note>` rewrites the track's line in `orchestrator-console.md` under the built-in `console` lock (called by `track set`); `check` exits 1 above 40 lines (`MB_CONSOLE_MAX_LINES`) with a move-history-to-progress.md hint; `open <name> [<track>]`, `list`, `archive <name>`: one console per track and their registry |
| `mb-team-review.sh` | Team review cycles: `start` (cycle brief), `gate` (exit 0 clean / 1 fixes by owner track / 2 broken input / 3 review off), `external` (outside-reviewer prompt), `ingest` (validate `findings.json` + `prior-closure.json`) |
| `mb-team-checkpoint.sh` | Checkpoint `create` (binary-safe diff from the baseline, untracked tarball under a size cap, manifest, sha256) and `verify`; restore commands are printed, never run |
| `mb-lock.sh` | Named resource locks with a fair FIFO ticket queue: `run`, `acquire`, `release`, `maint`, `status`, `watch`, `break`. Live holders are never removed; disk preconditions, maintenance under the lock, stop threshold; exit 75 / 76 / 77 |
| `mb_vcs.sh` | VCS seam (git, arc) for team operations: `kind`, `root`, `head`, `diff`, `changed`, `untracked`, `add`, `commit -m <msg> -- <path>...` (only the listed paths), `show` |

### Install and maintenance

| Script | Purpose |
|--------|---------|
| `mb-deps-check.sh [--install-hints]` | Preflight dependency checker (python3, jq, git + optional tree-sitter, networkx) |
| `mb-agent-render.py` | Installer helper: builds the installed form of an agent by placing the partials listed in its `compose:` frontmatter above its body (`--host` adapts the frontmatter for OpenCode, pi, or Codex; for Codex it writes a TOML role) |
| [OpenCode adapter I/O](../adapters/opencode_install_io.py) | Installer-internal `adapters/opencode_install_io.py`: pending-operation preimages, existing-manifest checkpoints and guarded rollback; retained recovery material never grants ownership or automatic replay. |
| `mb-migrate-v2.sh` | One-shot v1 → v2 migrator for `.memory-bank/` |
| `mb-migrate-structure.sh` | One-shot v3.0 → v3.1 structure migrator for `.memory-bank/` |
| `mb-import.py` | Claude Code JSONL → Memory Bank bootstrap importer |
| `mb-upgrade.sh [--check\|--force]` | Self-update the skill from GitHub |
| `mb-version-check.sh [--force]` | Is a newer release out? Compares local `VERSION` against the latest GitHub Release (PyPI JSON as fallback), cached with a TTL. Prints strict JSON (`current`/`latest`/`update_available`/`flavor`/`upgrade_command`/`checked_at`/`source`). Always fail-open — exit 0, silent, never blocks a session. Off: `MB_UPDATE_CHECK=off` |

### Internal libraries

Sourced helpers and Python modules behind the entry points above — not called by agents directly.

| Script | Purpose |
|--------|---------|
| `mb_rules_check_lib.sh` | Shared helper library for `mb-rules-check.sh` |
| `mb_rules_sync_lib.sh` | File writers behind `mb-rules.sh sync` (Key rules, RULES.md settings, AGENTS.md and per-host rule files; keeps adapter ownership of rewritten rule files) |
| `mb_rules_check_profile.sh` | Profile resolution and output emitters for `mb-rules-check.sh` |
| `mb_rules_check_baseline.sh` | Baseline SRP / Clean Architecture / TDD checks for `mb-rules-check.sh` |
| `mb_rules_check_stack.sh` | Stack-aware and FSD checks for `mb-rules-check.sh` |
| `mb_rules_check_arch.sh` | Architecture-preset import checks (preset `check` block: clean, modular-monolith, microservices, ddd, hexagonal, mobile-udf) for `mb-rules-check.sh` |
| `mb_work_models.py` | Per-role model resolver for `mb-work-plan.sh` (cost tiers × host `model_profiles`, AGR-074) and the `cost`/`cost_tiers`/`model_profiles`/`hosts` schema for `mb-pipeline-validate.sh` |
| `mb_agents_lib.py` | Plugin discovery and loader behind `mb-agents.sh` / `mb-inbox.sh`: one synthetic package over the installed agents-board plugin; missing or broken plugin → exit 3 |
| `mb_heartbeat.py` | Decision core behind `mb-heartbeat.sh`: read-only pending scan (the plugin's own `max(.pos, .qpos)` math through `mb_agents_lib.py`, no plugin `__init__` execution), 5-minute age filter with the null-oldest corrupt-tail escape hatch, canonical-row signature and atomic state publish. Not a standalone entry point |
| `_mb_automation.sh` | Sourced by `mb-auto-commit.sh` and `mb-freshness.sh`: reads the user-level automation opt-in; never evaluates shell code from project or user settings |
| `mb_bank_commit.py` | Commit behind `mb-auto-commit.sh`: commits a local bank through Git's partial commit with an isolated index, leaving unrelated staging untouched |
| `mb-history-rotate.py` | Rotates generated history only (handoffs, session logs) with the same windows as `mb-compact.sh`; never prunes plans or notes |
| `mb_config_hosts.py` | Host templates for `mb-pipeline.sh init --host` (`/mb config init`) and the role → model matrix of `mb-pipeline.sh matrix` (`/mb config show`), AGR-074 |
| `mb_agent_turns.py` | `adapt.max_turns` on Claude Code (`mb-pipeline.sh render-agents`): writes marked implementer agents into `<project>/.claude/agents/`, removes them at the shipped value; the note `mb_work_args.py` prints |
| `mb_work_adapt.py` | ADaPT-lite for `/mb work`: `adapt:` config + schema, `complexity_escalation` parsing (`parse`), sub-items in run state behind `mb-work-state.sh split`/`sub-done`/`adapt-check` and the `done` gate (`references/adapt.md`) |
| `mb_work_adapt_block.py` | ADaPT input parsing split out of `mb_work_adapt.py`: `complexity_escalation` block and scope-guard path matching |
| `mb_work_adapt_journal.py` | ADaPT escalation journal `<bank>/tmp/escalations.jsonl` under `mb_lock_acquire`: `esc-open|esc-resolve|esc-clean|esc-summary`, cascade stop |
| `mb_work_adapt_stub.py` | ADaPT staged-stub gate `verify-stub` and the `stub-backlog` sequencer over `mb-idea.sh`/`mb-backlog-state.sh` |
| `mb_work_waves.py` | Parallel `wave` per item for `mb-work-plan.sh` from `Files:` / spec `Scope:` sets and `Blocked-by` (AGR-073) |
| `mb_work_items.py` | Shared parser for plan stages (`<!-- mb-stage:N -->`) and spec tasks (`<!-- mb-task:N -->`); CLI emits JSON Lines |
| `mb_req_id.py` | Shared REQ-ID grammar (single source of truth) used by traceability / spec-validate / ears-validate. Supports prefixed schemes (`REQ-RS-008`), distinguishes a definition from a mid-line mention, expands `REQ-RS-002/003` slash-shorthand, and maps pytest identifiers (`req_rs_008`) onto canonical ids |
| `mb_work_claims.py` | Helper behind `mb-work-slots.sh`: reads and writes the source→run claim index so two parallel `/mb work` runs cannot own the same files (`MB_WORK_PARALLEL`). Not a standalone entry point |
| `mb-work-slots.sh` | Sourced helper: per-run state/budget slot paths and the source→run claim index (gated behind `MB_WORK_PARALLEL`); drive run file path |
| `mb_openspec_model.py` | Dataclasses shared by the OpenSpec adapter's parser/converter |
| `mb_openspec_parse.py` | Read-only OpenSpec change parser (`parse_change`, `compute_source_hash`) |
| `mb_openspec_convert.py` | Deterministic OpenSpec → MB spec-triple converter (anchors, EARS classify, re-import anchor reuse) |
| `mb_openspec_normalize.py` | Opt-in `--normalize` LLM slot layer + source-hash cache for the OpenSpec adapter (fail-open) |
| `mb_openspec_ids.py` | Requirement anchors, meta lines and REQ-ID allocation for the OpenSpec adapter |
| `mb_openspec_tasks.py` | OpenSpec task rendering and task check-state merge (`merge_task_state`) |
| `mb_openspec_sync.py` | Per-unit sync sidecar `specs/<topic>/openspec-sync.json`: unit hashes, read/build, synthetic baseline |
| `mb_openspec_spans.py` | Line spans of sync units in the bank triple (shared by hashing and splicing) |
| `mb_openspec_merge.py` | Per-unit three-way merge plan for OpenSpec sync (`plan_sync`, `bank_changes`) |
| `mb_openspec_splice.py` | Applies a sync plan to the bank triple unit by unit; bank-only lines keep their bytes |
| `mb_openspec_bank.py` | Bank-side persistence for the OpenSpec adapter: frontmatter, triple IO, discovery, backlog orphans (re-exports path guards) |
| `mb_openspec_paths.py` | Path guards for the OpenSpec adapter: topic slugs, bank containment, symlink escapes, source paths |
| `mb_openspec_listing.py` | OpenSpec `list`/`status`: read-only import status of changes and topics |
| `mb_openspec_publish.py` | Publishes planned OpenSpec bank writes: crash-safe single-topic order, all-or-nothing staged batch sync |
| `mb_openspec_ops.py` | OpenSpec `import`/`sync`/`list`/`status` (bank writes only, crash-safe write order) |
| `mb_openspec_osfmt.py` | OpenSpec-side text: renders bank units in OpenSpec syntax and splices them into change files |
| `mb_openspec_export.py` | OpenSpec `export <topic>`: dry-run diff, `--write`, drift refusal, write guard, `--allow-delete` |
| `mb_openspec_export_new.py` | OpenSpec `export <topic> --new`: a bank-authored spec becomes a new linked change |
| `mb_graph_query_core.py` | Core graph loading, matching and payload builders for `mb-graph-query.py` |
| `mb_graph_query_render.py` | Markdown summary renderers for graph-query output |
| `mb_code_context_core.py` | Core evidence-pack orchestration for `mb-code-context.py` |
| `mb_project_rag.py` | Publish a complete index and route queries to the project's selected model. |
| `mb_project_rag_corpus.py` | Select tracked source files, redact private spans and produce line-addressable excerpts. |
| `mb_rag_refresh.py` | Coalesce stale-index notifications and run bounded incremental updates outside the requesting process. |
| `mb_rag_storage.py` | Manage per-worktree index generations, publication and writer locks. |
| `mb_rag_qmd.py` | Verify the selected Qwen3 weights and invoke the QMD vector-search bridge (`mb_rag_qmd.mjs`). |
| `mb_rag_pplx.py` | Prepare the Perplexity ONNX Q4 runtime and run local vector indexing and search. |
| `mb_brief_candidate.py` | Candidate inspection for `mb-brief.sh` (contract C6 steps 4–5) |
| `mb-estimate-lib.sh` | Sourced parsers for `mb-estimate-check.sh` (context-file and spec/candidate estimates). Not a standalone entry point |
| `mb-sdd-self-check-eval.sh` | Sourced half of the C8a battery: how ONE `**Eval:**` declaration is classified in a given phase (`--phase generation` requires red, `--phase done` requires green) |
| `mb_sdd_judge_journal.py` | Judge / override / status half of the spec-review journal (append-only, symlink-safe) |
| `mb_quality_dod.py` | The `## Quality DoD` renderer core — one renderer, three receivers |
| `mb_rules_resolve.py` | Rule-source resolution core for `mb-rules-resolve.sh` |
| `mb_rubric_quality.py` | Drops the stock review-rubric bullets of a principle / Testing Trophy the project switched off (`mb-profile.sh quality`, AGR-076); imported by `mb_rules_resolve.py`. |
| `mb_contract_gate.py` | Runner for the Contract-checkers registry |
| `mb_contract_registry.py` | The Contract-checkers registry — one reader, one schema, two consumers |
| `mb-work-state-eval.sh` | Sourced eval-first layer for `mb-work-state.sh`: the red→green Eval gate. Not a standalone entry point |
| `mb-work-state-lib.sh` | Sourced helpers for `mb-work-state.sh` that shell out to external tooling (pipeline YAML, uuid). Not a standalone entry point |
| `mb_work_eval_proof.py` | Canonical eval-proof payload for the `mb-work-state` red→green gate |
| `mb_work_retention.py` | Internal bounded, opt-in state I/O for native work retention; no workflow policy |
| `mb_work_source.py` | Shared declaration-source resolution for work-state init and Eval; canonicalizes relative locators before they can change with cwd |
| `mb_work_plan_wrapper.py` | Wrapper-plan resolution for `mb-work-plan.sh` (`linked_spec` / `<!-- mb-stage:N -->`) |
| `mb_work_active.py` | Empty-target pick for `mb-work-resolve.sh`: skips paused/cancelled/done/blocked plans and open `depends_on` |
| `mb_backlog_state_engine.py` | Backlog parser + state engine behind the backlog scripts |
| `mb_backlog_validate.py` | Backlog metadata validation: the brief gate (REQ-007) + single-line safety |
| `mb_backlog_blocks.py` | Move whole backlog entry blocks into `## Out of scope` (shared by the engine and the migrator) |
| `mb_backlog_migrate.py` | Engine behind `mb-backlog-migrate.sh`: legacy status table, SPEC typing, backup + atomic write |
| `mb_backlog_similar.py` | Out-of-scope title similarity lookup used by `mb-idea.sh` |
| `mb_bank_lint.py` | CLI engine of `mb-bank-lint.sh`: finding format, ordering, exit code |
| `mb_coord_board.py` | Board parser behind `mb-coord.sh active` and `compact`: one rule for which entries are still open |
| `mb_consoles.py` | Track consoles and their registry behind `mb-console.sh open`, `list`, `archive`; tells `mb_coord_board.py` which tracks are active |
| `mb_coord_archive.py` | Month archives behind `mb-coord.sh compact`: checks every archive path, then appends and syncs before the board is replaced |
| `mb_rag_diagnosis.py` | Side-effect-free health check shared by RAG status, retrieval and background updates: symlink-safe private-store paths, provider probing and corpus inventory |
| `mb_python_placeholder_lines.py` | Placeholder lines of a Python file for `mb-rules-check.sh` and `mb-no-todo.sh`; an ellipsis in type hints, `Protocol` stubs and docstrings is not a placeholder |
| `mb_placeholder_mask.py` | Masks string literals, docstrings, doctests, comment ellipses and the `./...` path form before the placeholder scan of `mb_rules_check_lib.sh`, for any deny list. Not a standalone entry point |
| `mb_bank_lint_backlog.py` | Backlog checks for `mb-bank-lint.sh` (state alphabet, READY brief, WONTFIX reason, parents) |
| `mb_bank_lint_roadmap.py` | Roadmap checks for `mb-bank-lint.sh` (ice, pin, group, blocked_by, orphan groups, sync drift) |
| `mb_roadmap_group.py` | Group-section rendering + progress aggregation for `mb-roadmap-sync.sh` |
| `mb_roadmap_order.py` | Pure ICE-component parsing + priority ordering for `mb-roadmap-sync.sh` |
| `mb_roadmap_plans.py` | Plan-frontmatter parsing + collection for `mb-roadmap-sync.sh` |
| `mb_roadmap_render.py` | Fence handling, bootstrap transfer, and atomic publish for `mb-roadmap-sync.sh` |
| `mb_spec_validate_v2.py` | v2 / C8 battery gates for `mb-spec-validate.sh` |
| `mb_spec_validate_tasks.py` | Per-task structural checks 3–6 for `mb-spec-validate.sh` |
| `mb_spec_validate_structural.py` | Scope classification + structural Eval grammar (REQ-049) |
| `mb_spec_validate_scope_eval.py` | I-174 gate: a task's `**Eval:**` must actually run the test files its `**Scope:**` claims |
| `mb_spec_validate_layers.py` | Test-layer gates C3/C4 and the Contract-checkers schema |
| `mb_spec_validate_graph.py` | `blocked_by` dependency-graph gates (REQ-052 / C8.5) |
| `mb_pipeline_validate_core.py` | Pipeline config validation core for `mb-pipeline-validate.sh` |
| `mb_pipeline_validate_blocks.py` | Per-block pipeline validators (budget … named-pipeline metadata) |
| `mb_pipeline_minimal_yaml.py` | PyYAML-optional minimal loader for `pipeline.yaml` — the zero-dep base |
| `mb_fs_atomic.py` | One atomic file-publish primitive, shared by every writer |
| `mb_team_state.py` | `team.json` single writer (flock + atomic replace), track status machine, glob ownership and overlap |
| `mb_team_tracks.py` | `init`, `track add\|set`, `prompt`, `known-red`, `spec-check`, `plan` behind `mb-team.sh` |
| `mb_team_workflow.py` | `workflow-args --tracks A,B` behind `mb-team.sh`: the JSON args of the `workflows/mb-team-track.js` Workflow (paths, `max_parallel`, the `commit-check` gate, per track the size-driven `review_rounds` and the executor/verifier/fix/judge/wrapper roles, `team.external_review` command) |
| `mb_work_args.py` | Builds the `args` of `mb_work_workflow.py`: lanes, waves, files an earlier run left unchecked |
| `mb_work_stages.py` | The stages and roles of a native `/mb work` run from `pipeline.yaml`; exit 3 for a setting only the script loop honours |
| `mb_touched_tests.py` | The tests related to changed files, for `mb_work_workflow.py gate` and `mb-team.sh commit-check --tests`; a selected test that could not run is a refusal |
| `mb_work_workflow.py` | `args` (JSON of the `workflows/mb-work.js` Workflow: lanes, waves, reviewers, the stages `pipeline.yaml` sets), `begin`, `close` (under one lock), `gate` (protected paths, rules, tests of the files, `team.checks`), `settle` (gate, then the last close) and `confirm` (what the bank holds as closed) of a native `/mb work` run on Claude Code |
| `mb_team_tiers.py` | `team.tiers` model: merge, per-tier roles for `workflow-args` (single-pass command fill), the complexity suggestion |
| `mb_team_tier_cli.py` | `tier show\|suggest\|escalate` behind `mb-team.sh`; escalate is idempotent with `--from` and retries its board entry |
| `mb_team_adapt.py` | `adapt record\|split` behind `mb-team.sh` (AGR-226): stop a track for a split (complexity_escalation, not_converging, no_go) and turn a block into follow-up tracks |
| `mb_team_usage.py` | `track usage\|usage-collect` behind `mb-team.sh`: the one `usage` field of a track (tokens per stage, rounds, wall seconds, estimate), added by hand or collected from a Workflow run's journal and agent transcripts |
| `mb_team_ext_usage.py` | `text\|usage FILE`: the answer and the usage (input, output, cache_read, cache_creation, cost) of a Pi `--mode json` or codex `exec --json` output |
| `mb_team_sandbox.py` | the sandbox profile of an external (Pi) run: `/usr/bin/sandbox-exec` with `references/sandbox/pi-writer.sb` plus per-run writes (a writer: its track globs and report, never .git or the bank; a private TMPDIR) |
| `mb_team_pi_run.py` | trusted launcher of a tier's external role: reads it from the config, runs `pi_command` as one argv command in the sandbox, accepts a writer's run (books blocked otherwise), leaves `<out>.run.json` for `verdict --evidence` |
| `mb_team_pi_login.py` | Pi's login checked and refreshed outside the sandbox before a run (`pi auth check`, status only); a refresh Pi needed inside is named |
| `mb_team_pi_accept.py` | acceptance of an external writer's run (append-only report, last-line STATUS, new Fix section) and the sandbox refusals read from its output |
| `mb_team_console.py` | Console line writer and line-cap check behind `mb-console.sh` |
| `mb_team_console_guard.py` | the Stop reminder's check (hooks/mb-team-guard.py): is the orchestrator console behind the team's decisions (by content, a per-bank record under a lock; Workflow progress notes do not count) |
| `mb_team_plan.py` | `plan`: track table, waves, effort mismatches, readiness (brief, glob overlap, shared foundations; `--accept-shared`) |
| `mb_team_shared.py` | Shared-mechanisms registry (`<bank>/shared-mechanisms.md`), foundation detection across tracks, `extract` actions |
| `mb_team_spec.py` | Wave-end whole-spec verification: team specs, `spec_verify` / `spec-gaps` actions, staleness key |
| `mb_team_collect.py` | `collect`: progress entries, goal criteria, questions/follow-ups, cross-track duplicate candidates |
| `mb_team_gate.py` | Rules gate of `team commit`: `team.rules_gate` + `mb-rules-check.sh --base`; failing tracks → `fixing`; lines naming another track's or a not-committed file are a note |
| `mb_dup_scan.py` | Language-agnostic duplicate windows across tracks' added lines (stdlib) |
| `mb_contract.py` | Executable stage contracts: `run` (spec/rules/dod items with Eval anchors, `manual:`), `freeze` (red dry run + lock, `--amend`) |
| `mb_spec_coverage.py` | Per-REQ coverage of a spec: REQ text, covering tasks, naming tests; `task-only`/`uncovered` gaps exit 1 |
| `mb_team_status.py` | `next` (pure `decide()` over gathered facts) and `status` (team, board, reports, locks, goal, last review) |
| `mb_team_ops.py` | `collect`, `checkpoint`, `commit` (through `mb_vcs.sh`; needs a matching verdict), `commit-check` (its gate, read-only), `close`, `review-gate` (records `reviews[]`) |
| `mb_team_verdict.py` | `verdict --tracks A --begin\|--decision D [--paths csv]` (judged paths join the digest) behind `mb-team.sh`: stores the judge's decision with the digest (git mode, content, symlink target; `.memory-bank/**` excluded) of the diff it reviewed, which `commit` checks |
| `mb_team_script_sha.py` | digest of `workflows/mb-team-track.js` with its `SCRIPT_SHA` value blanked (`workflow-args` emits it as `script_sha`); `--refresh [script]` rewrites the constant after an edit (`workflows/mb-work.js` too) |
| `mb_team_guard_core.py` | Host-neutral MB Team orchestrator guard: `decide(event)` -> allow/deny/context (edit/write/shell in the project tree, raw `git commit`, rules once per session); JSON event on stdin, JSON decision on stdout for non-Python hosts; fail-open |
| `mb_team_guard_shell.py` | Shell-write heuristic of the guard core: does a command write into the project tree outside any `.memory-bank/` (follows `cd`/`pushd`); `hooks/mb_team_guard_shell.py` re-exports it |
| `mb_team_config.py` | Reads `team:` from the resolved pipeline: `show`, `resource <name>` (resource JSON; exit 2 invalid, 3 unknown; `console` is built in), `external-review` (cross-model reviewer model, effort, rounds, command) |
| `mb_team_pipeline.py` | Layered track pipeline resolver with per-field provenance (`resolve`) and prompt-phrase mapping (`parse-prompt`) |
| `mb_team_vocab.py` | Closed prompt vocabulary for `parse-prompt`: explicit phrases map, anything else becomes a question |
| `mb_team_render.py` | Renders the team brief, track prompts (one-stage plans) and the external-review prompt; lists unfilled hints |
| `mb_team_review.py` | `start` and `gate` CLI behind `mb-team-review.sh` |
| `mb_team_review_core.py` | Shared team-review state: config, cycle paths and masters, owner routing |
| `mb_team_review_external.py` | `external` prompt and `ingest` schema check + merge for outside reviewers |
| `mb_lock_queue.py` | Lock ticket queue, dead-holder reclaim, status JSON |
| `mb_lock_liveness.py` | Lock holder/waiter liveness: pid + process start time; an unknown start time counts as alive |
| `mb_lock_resource.py` | Resource config for `mb-lock.sh` (`--resource-json` or `mb_team_config.py`), disk and check conditions, status text |
| `mb_pipeline_validate_team.py` | Schema of the `team:` block, shared by the validator, the config reader and the resolver |
| `mb_pipeline_validate_tiers.py` | Schema of `team.tiers` (levels, roles, suggest, escalate), used by the `team:` validator |
