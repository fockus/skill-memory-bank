<!-- mb-key-rules:start -->
<!-- mb-stamp: 5.8.0-698066a1 -->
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
5. Claude Code runs the gate as `references/claude/work.md` says (the main session for standard, a native Workflow for large and extra, AGR-158…160); steps 1, 5 and 6 are for the script-driven loop of the other hosts. Follow resolved steps exactly. For governed workflows this means: `implement → verify → review → judge → fix/backlog → done`.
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
- AGR-152: The full skill-effect run uses the 42 tasks of rhiever/superpowers-benchmark (30 Longtail-SWE + 12 SWE-bench-Live) ported into…
- AGR-153: Rosetta is enabled in the owner's Colima VM (rosetta: true, vmType vz) so the benchmark's amd64 task images run under Apple's translation…
- AGR-155: The paid three-arm skill-effect run is stopped before completion (arm none 18/18 tasks, 0 solved; arm baseline 8/18, 0 solved…
- AGR-156: The skill at HEAD is live in the owner's ~/.claude for the "after" measurement of Stage 8: skills/skill-memory-bank is a symlink to the…
- AGR-157: A /mb drive goal enters execution only when every acceptance criterion carries a check: command that proves it…
- AGR-158: Subagents are optional for standard work: the main session implements trivial to standard tasks itself and dispatches only when a separate…
- AGR-159: /mb work is split by host: on Claude Code large and extra plans run through the native Workflow script (control flow, retries, GO/NO_GO in…
- AGR-160: Delivery tracks by task size, no flag to remember: small and standard work is done by the main session with tool-recorded tests and one…
- AGR-161: Trivial /mb team tracks run without a verifier or judge by default; a project that wants more quality turns the stages and gates on for…
- AGR-162: SKILL.md and rules/RULES.md are not shortened further for now: both were cut before, and cutting shared prompts has lost needed checks…
- AGR-163: /mb team on Claude Code starts one Workflow per track, all ready tracks in one turn…
- AGR-164: /mb drive on Claude Code starts one Workflow per ready plan; a returned plan is reported at once and next starts what it made ready while…
- AGR-165: This repository's pipeline.yaml: large work gets one external reviewer, Astra (gpt-6.3-astra, effort medium) on Codex CLI, extra work the…
- … 62 more → /mb agree list

История, superseded и правила ведения → .memory-bank/agreements.md (`/mb agree`)
<!-- mb-agreements:end -->
