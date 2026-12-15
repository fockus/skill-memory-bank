<!-- mb-key-rules:start -->
<!-- mb-stamp: 5.7.2-2368bd93 -->
## Key rules — project overrides

Global Key rules apply with these differences:
- English for everything written to the repo: code comments, commit messages, PR titles and descriptions; replies to the user stay in Russian (your rule)

Details: `.memory-bank/RULES.md` — its lines win over the ones above.
<!-- mb-key-rules:end -->

# Memory Bank Skill

Long-term project memory through `.memory-bank/`, engineering rules, SDD specs, executable `/mb work` tasks, verification, review, and session persistence.

## Hard Rules

1. Resolve the active Memory Bank before project work and say its state in your first reply.
   - Existing bank → `[MEMORY BANK: ACTIVE]`.
   - No bank → `[MEMORY BANK: ABSENT]`; do not initialize unless explicitly requested.
2. Read the project rules and Memory Bank context before implementation:
   - global rules: `rules/RULES.md` from this skill bundle;
   - project overrides: `<repo>/AGENTS.md`, `<repo>/RULES.md` or `<bank>/RULES.md` when present;
   - core context: `<bank>/status.md`, `checklist.md`, `roadmap.md`, `research.md` when present (the resolver also detects legacy-cased layouts).
3. Size the task first (`references/effort-tiers.md`, SKILL.md § Task routing). New logic at standard+ follows TDD — failing test first, then implementation, then verification; a small task gets one test per stated behavior; a trivial edit needs no new test.
4. Do not bypass an existing plan/spec. If work comes from Memory Bank, execute through `/mb work` or the equivalent scripts.
5. If `.memory-bank/COORDINATION.md` exists, parallel sessions share the working tree: read the board with `scripts/mb-coord.sh active` (not the whole file) before stages, commits, and shared-file edits; scoped `git add` only (never `-A`); obey FREEZE entries. Protocol: `references/coordination.md`.

## `/mb work` Gate

The gate applies when the task refers to an existing plan or spec in the bank (the user says implement, fix, continue, resume, next step, go by the plan, execute the spec, or similar about it). Without a plan or spec, route by tier — `references/effort-tiers.md` (SKILL.md § Task routing): trivial and small tasks are done inline. When the gate applies:

1. Resolve workflow from `<bank>/pipeline.yaml` with `scripts/mb-workflow.sh`.
2. Resolve target/range with `scripts/mb-work-resolve.sh` and `scripts/mb-work-plan.sh`.
3. Treat `specs/<topic>/tasks.md` blocks marked `<!-- mb-task:N -->` as executable source of truth.
4. If using a wrapper plan, it must have `linked_spec` or `<!-- mb-stage:N -->` markers. If not, stop and fix the wrapper before coding.
5. Follow resolved steps exactly. For governed workflows this means: `implement → verify → review → judge → fix/backlog → done`.
6. Dispatch the resolved `agent` by name with the exact `model` from `pipeline.yaml`/JSON lines; do not use fuzzy model names. `thinking` maps to the agent's `effort:` frontmatter in Claude Code.
7. Do not claim completion until configured verification/review/judge gates are satisfied, or the user explicitly chooses a simpler workflow.

Inline implementation of planned work is fine when the user explicitly asks to skip `/mb work`; the tier's tests and verification still apply.

## Common Workflows

| Intent | Command |
| --- | --- |
| Load context | `/mb start` or `scripts/mb-context.sh` |
| Formalize a raw request | `/mb brief <topic> [--input <path>]…` — first stage of `brief → discuss → sdd → work` |
| Create requirements/spec | `/mb discuss <topic>` → `/mb sdd <topic>` |
| Execute existing spec/plan | `/mb work <target> [--range N] [--workflow NAME]` |
| Simple execution override | `/mb work <target> --workflow simple` |
| Verify plan/spec alignment | `/mb verify` |
| Save session | `/mb done` |
| Validate pipeline | `/mb config validate` or `scripts/mb-pipeline-validate.sh` |
| Validate spec | `scripts/mb-spec-validate.sh <topic>` |
| Drift check | `scripts/mb-drift.sh <repo>` |

## Session Discipline

- Start: restore context and summarize current focus in 1–3 sentences.
- In this checkout run `python3 scripts/mb-rag.py status --auto-refresh` once per user session. Use a ready index; if stale, continue with graph/text without waiting. Ask before initial setup, a reported full rebuild or repair. See `SKILL.md` § GraphRAG-lite retrieval routing.
- During work: update checklist/tasks immediately when a task is truly complete.
- Before completion: run the verification commands required by the current task/workflow.
- End: append progress, update status/checklist, and run `/mb done` when appropriate.

## Backlog Invariants

- Backlog state machine: `NEW → NEEDS-INFO ⇄ TRIAGED → READY → IN-PROGRESS → DONE | WONTFIX`, written only through `scripts/mb-backlog-state.sh`. It replaces `NEW/TRIAGED/PLANNED/DONE/DECLINED/DEFERRED`; `PLANNED` is never written (`mb-backlog-migrate.sh` converts old tokens).
- `I-NNN` IDs are allocated globally across the bank by one helper, `mb_next_backlog_id` in `scripts/_lib.sh`, under `.memory-bank/.locks/backlog.lock` — never by scanning one file.

## Compatibility Notes

- `AGENTS.md` is shared across Pi, OpenCode, Codex, and other agents; project `AGENTS.md` can override global defaults.
- Claude Code reads only `CLAUDE.md` when it exists (it skips `AGENTS.md` by default); other agents (Codex, Pi, OpenCode, Cursor) read `AGENTS.md`. Keep shared project rules in both via the managed blocks; project-specific detail lives in `RULES.md`.
- Global skill installation does not imply project Memory Bank activation; only an existing/resolved bank does.

<!-- mb-agreements:start -->
## Active Agreements
- AGR-114: Once a project code index is configured, refresh it automatically when tracked source changes, without blocking the user or triggering…
- AGR-115: Нативную интеграцию обычного Pi доводим в skill-memory-bank: глобально должны работать и расширение, и скилл.…
- AGR-116: Для нативного Memory Bank в обычном Pi и в глобальной установке используем ровно @tintinweb/pi-subagents 0.26.3: версия должна совпадать в…
- AGR-119: Codex retains globally registered native lifecycle hooks, model-free cross-chat capture and named agent roles…
- AGR-124: Two delivery tracks: a fast track for a small feature (the main session does the work, tests and one independent review are recorded by a…
- AGR-125: Review has no diff-size limit: a large diff is reviewed as it is, never refused or forced into a split by line count
- AGR-126: A strong model is bound by constraints (data safety, permissions, secrets, scope, honest evidence) and by the outcome (DoD); the method…
- AGR-127: Subagents by task size: a simple task is done by the main agent without subagents…
- AGR-128: code_context is used when a code or memory index is initialized (prefer it for implementation lookups)…
- AGR-130: Traceability is strict: a bare REQ-ID in a test is credited only to the spec the test names; an unnamed reference is a warning, not coverage
- AGR-131: Plans stay simple: required are context, stages with files and DoD, and one gate…
- AGR-133: Base rules, on by default for every model and project, as criteria of the resulting code: SOLID, DRY, KISS, YAGNI, DDD (grouping by bounded…
- AGR-134: Tests run once: during work the implementer runs the affected tests (new ones and existing ones that cover the changed files)…
- AGR-135: Documentation: new documents are not created without a request; existing ones (README, CHANGELOG) get 1–2 lines (carried over unchanged…
- AGR-136: Pi runner: a workflow without a verify step runs with the implementer's self-check…
- AGR-137: When the phase hook is not registered or was disabled by the user, the base build rules are rendered inline in the Key rules block so they…
- AGR-138: Where the base rules apply: a project started from scratch with Memory Bank gets the full base set…
- AGR-139: QA mode, when switched on: the QA checklists (test cases) are written together with the plan or right after it, and the QA run comes after…
- AGR-140: Plan shape follows the amount of work: by default one plan with a single stage and no phase or sprint vocabulary…
- AGR-142: The publish gate is a per-project setting with three modes — block (a push or PR needs a passing full-suite record), warn (report and let…
- AGR-143: Agreements have a lifetime: each one is recorded as a standing rule or scoped to a piece of work (plan, spec, stage or commit)…
- AGR-144: The skill-effect pilot uses layout B: the agent has a real shell inside a container, model calls go through a host proxy so the Pi login…
- AGR-145: A targeted test selection that covers more than half of the suite does not start silently: the runner reports that it is effectively the…
- AGR-146: The 400-line file limit is a mechanical contract only for the svp-sdd-core zone files checked by tests/pytest/test_s2_file_size_contract.py…
- AGR-147: Contract-first is opt-in: off by default for every spec, including the full spec triple…
- AGR-148: Memory recall uses the embeddings backend automatically when its model is already present on the machine and falls back to BM25 otherwise…
- AGR-150: The skill-effect pilot runs on DeepSeek V4.1 Flash 1017 through the owner's OpenCode Go subscription (Pi provider opencode-go, model…
- … 52 more → /mb agree list

История, superseded и правила ведения → .memory-bank/agreements.md (`/mb agree`)
<!-- mb-agreements:end -->
