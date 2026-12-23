<!-- mb-key-rules:start -->
<!-- mb-stamp: 5.8.3-02e38923 -->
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
- AGR-164: /mb drive on Claude Code starts one Workflow per ready plan; a returned plan is reported at once and next starts what it made ready while…
- AGR-165: This repository's pipeline.yaml: large work gets one external reviewer, Astra (gpt-6.3-astra, effort medium) on Codex CLI, extra work the…
- AGR-166: Memory Bank treats external content as evidence, requires consent for the scope and recipient of non-public data, and offers an opt-in…
- AGR-167: Make the new MB features independently switchable and benchmark the same MB version with them off and on.…
- AGR-169: Work with Memory Bank may cost at most about 20% more tokens than the same work without it, at the same result quality, data quality and…
- AGR-171: Economy improvements are proven on Claude Code first and only then carried to the other code agents (Pi, OpenCode, Cursor)…
- AGR-173: Plans and specs have a size budget that a script enforces on every host, in blocking mode: a plan over the budget is refused when written…
- AGR-174: Accepted economy levers for the agent-economy plan: a dispatched role gets only its own plan block and the orchestrator only verdict lines…
- AGR-176: Three quality improvements from ml-setup are added as their own plan: every rule names what enforces it, /mb correct turns a mistake…
- AGR-177: Test policy for agent work: the order of test and code is free by default…
- AGR-178: The new working rules (plan and spec budget, test policy) are ordinary configurable rules: shipped as defaults, stated in RULES.md and the…
- AGR-179: A started /mb work or /mb team run does not stop silently: a Stop hook reminds the agent once that the plan is not finished and names the…
- AGR-180: /mb work runs a plan to the end without asking between stages on every host, as it already does on Claude Code…
- AGR-181: The effect of Memory Bank is measured by one benchmark with arms none and bank on five combinations: Claude Code with Sonnet 5.5, Pi and…
- AGR-182: Big work is planned as an epic: one discussion gives one short document with the goal, decisions, acceptance criteria with check commands…
- AGR-183: Implementers run on Sonnet 5.5 at effort medium by default, in this repository and in field projects too…
- AGR-184: In /mb team, too, only extra work starts on Opus: large non-critical tracks get a Sonnet executor, with the same adapt.escalate_after…
- AGR-185: The judge is not a standing stage: it is called when two review models disagree about a serious finding (one reports it, the other or the…
- AGR-186: Review depth follows risk, in three levels set in one block of pipeline.yaml that /mb work and /mb team both read: normal (one reviewer of…
- AGR-189: In this repository the implementer ladder of /mb team is DeepSeek V4.1 Flash (Pi, opencode-go, thinking max), after two failures Sonnet 5.5…
- AGR-190: Guards depend on the model, one table for every code agent: light (Opus, Fable, Sonnet) keeps only irreversible-command and protected-file…
- AGR-191: /mb work and /mb team are started by the person; an agent may suggest them once for large work and does not start them itself.…
- AGR-192: Memory Bank search is plain full-text over the whole bank (decisions, lessons, backlog, notes, reports, specs, plans, of every user)…
- AGR-193: Notes and reports stay immutable sources with topic, track and state in the header and a generated index…
- AGR-194: The size budget of plans and specs (AGR-173) warns light and bounded models and blocks only strict ones, by the level table of AGR-190.
- AGR-195: The paused optimization plan is reordered by the measurements of 2026-12-21..23: next are the session-log hook time, review levels by risk…
- AGR-196: The wiki trial runs on one busy topic of a field project; the wiki mechanism should become automatic in Memory Bank if it proves useful.
- … 87 more → /mb agree list

История, superseded и правила ведения → .memory-bank/agreements.md (`/mb agree`)
<!-- mb-agreements:end -->
