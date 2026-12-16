---
type: fix
topic: performance-simplification
status: in_progress
depends_on: []
parallel_safe: false
linked_specs: []
qa: off — no QA target
created: 2026-12-13
---
# Plan: fix — performance-simplification

**Baseline commit:** 4fae61d018f0064534d87e66eedf94158a40aaa4

## Context

**Problem:** Two reviews on 2026-12-13 looked at whether Memory Bank slows the agent down or makes
it worse. Feature work is frozen for this plan.

- The prompt audit (triggered by the post "The Superpowers plugin is probably making your AI coding
  agent worse": strong models 54.8% solved with the plugin vs 65.5% without, about 3x the cost)
  found method rules sent to strong models, a contradiction between rules, a mandatory code-search
  call on an unconfigured index and stale state injected at session start.
- The process review (Astra) listed defects in memory, gates and orchestration plus slow paths in
  `/mb discuss`, `/mb sdd` and `/mb work`. Two fact-checkers verified 24 of its claims against the
  code with reproductions: 18 confirmed, 6 partly, 0 refuted. Places of the fixes below are the
  verified ones, not the review's wording.

Nobody has measured the skill against an agent without it. Every speed target is therefore set from
the Stage 2 baseline, not in advance.

**Expected result:** no known path loses data or reports a false "done"; a strong model gets
outcome rules and current, relevant context only; common flows need fewer turns and dispatches; one
report shows solve rate, cost and time for no skill, skill before and skill after.

**Absorbs (one plan instead of four):**

| Earlier plan | What happens |
|---|---|
| `2026-12-13_fix_skill-harm-audit-fixes.md` | Removed; its stages 1–5 are Stages 3, 4, 4, 7 and 2/8 here |
| `2026-09-05_fix_mb-work-cost-diet-sprint2.md` | Stage 1 (one test evidence) and Stage 3 (context pack) → Stage 7. Stage 2 (size triage) is covered by effort tiers; Stage 4 (external review without polling) by `codex-reviewer` and `team.external_review` — both dropped |
| `2026-09-05_fix_mb-work-cost-diet-sprint3.md` | Stage 3 (`mb-work-next.sh`) → Stage 7; Stage 4 (reinstall keeps disabled hooks) → Stage 5. Stages 1 and 2 are already met (the Agreements block is capped, `commands/mb.md` is 12 268 bytes) |
| `2026-10-07_fix_proportional-effortsprint2-execution-economy.md` Stage 4 | Its open "After" measurement is filled by Stage 8 |

**Not in this plan:** rewriting Memory Bank, removing commands or full specs, an external state
machine dependency, forced bank migration, new modes or flags for the user to remember.

**Related files:** named per stage.

---

## Stages

Order: Stages 1 and 2 start at once and share no files. Stages 3 and 6 can run beside them. Stage 4
follows Stage 1 (same recall files); Stage 5 follows Stage 1 (same gate scripts). Stages 7, 9 and 10
were added on 2026-12-13 after the Stage 2 numbers and the owner's decisions AGR-124, AGR-125 and
AGR-126; they follow Stage 3 (shared rules, agents and `pipeline.default.yaml`) and run one after
another: 9, then 7, then 10 (the review record of Stage 10 is the evidence record Stage 7 builds). Stage 11 (Pi runner) was added from the Stage 5 escalation and shares
no files with them. Stage 8 is last whatever its number.

<!-- mb-stage:1 -->
### Stage 1: No data loss and no false "done"

**Role:** developer

**Files:** `scripts/mb-compact.sh`, `hooks/mb-recall.sh`, `hooks/lib/recall_index.py`, `scripts/mb-test-run.sh`, `scripts/mb-done-gates.sh`, `scripts/mb-work-severity-gate.sh`, `scripts/mb-work-review-parse.sh`, `scripts/mb_drive_qa.py`, `scripts/mb-qa-bug.sh`, `scripts/mb_rules_check_lib.sh`, `scripts/mb_rules_check_baseline.sh`, `hooks/mb-core-cap-guard.sh`, `commands/done.md`

**What to do:**
- `mb-compact.sh`: a plan is a candidate only when its own frontmatter says `done` or it sits in
  `plans/done/`; a "done" word near its name in `status.md`/`progress.md`/`checklist.md` no longer
  counts (`:90-99`). Archiving moves the file to `plans/archive/` instead of `rm -f` (`:242-244`).
- Recall: the lexical channel and `_file_text` (`recall_index.py:157-169`, expand `:334-341`, full
  `:321-330`) strip `<private>…</private>` with the helper the semantic path already uses.
- Tests gate: `not_applicable` and a custom command that ran zero tests are reported as `not_run`
  and fail the gate unless the project declares it has no tests (`mb-done-gates.sh:234-238`,
  `mb-test-run.sh:259-263, 308-311`). A stack is listed as checked only when its runner ran
  (`mb-test-run.sh:348-352`).
- Severity gate: counts are always recomputed from the issue list
  (`mb-work-review-parse.sh:250-261`, `mb-work-severity-gate.sh:273-277`).
- Final QA: `pass` needs `qa/runs/<id>/report.md` with at least one executed scenario and no
  BLOCKED/SKIP (`mb_drive_qa.py:108-109`, `mb-qa-bug.sh:242-245`).
- Placeholder gate: skip string literals, comments, doctests and the `./...` path form; a project
  deny list keeps the Python helper (`mb_rules_check_lib.sh:119-177`).
- Line limits: crossing 300 lines is a warning, not CRITICAL (`mb_rules_check_baseline.sh:43-47`);
  the Stop hook reports a core-file cap without blocking (`mb-core-cap-guard.sh:140-157`).
- `commands/done.md:36` stops promising a `scope=touched` run the code does not do.

**Testing (TDD — tests BEFORE implementation):** one failing regression test per bullet, taken
from the fact-checkers' reproductions: an old plan named next to "not done yet" survives compact; an
archived plan keeps its full text; `--expand` and `--full` print no private text; empty project,
missing `bats` and `--test-command true` each fail the tests gate; zero counts with a blocker in
the issues fail the severity gate; a never-run QA id is not `pass`; `go test ./...` and `"TODO"`
in a string pass the placeholder gate while a bare `TODO` comment in new code still fails; a file
going from 295 to 305 lines does not fail `/mb done`.

**DoD (Definition of Done):**
- [x] 10 regression tests exist, each failed on the baseline commit and passes now
- [x] `grep -n 'rm -f' scripts/mb-compact.sh` shows no deletion of a plan file
- [x] targeted pytest and bats for the changed scripts green; shellcheck and ruff clean

**Code rules:** fail closed on evidence, never delete user text

---

<!-- mb-stage:2 -->
### Stage 2: Measure where the time goes and what the skill costs

**Role:** developer

**Files:** `scripts/mb-effort-report.sh`, `tools/skill_benchmark/run.py`, `tools/skill_benchmark/README.md`, `.memory-bank/experiments/EXP-skill-effect.md`

**What to do:**
- Extend `mb-effort-report.sh` (it already reads Claude Code transcripts) to print per task: time
  per phase (research, discussion, planning, spec, implementation, tests, verification, review,
  memory update), dispatches, full test runs, repeated checks on unchanged code, user turns, and
  time waiting for the user apart from agent time. Add Pi and Codex transcripts where the fields exist.
- Run it on the 10 most recent real tasks across the owner's projects; this is the "before".
- `tools/skill_benchmark/run.py`: three arms on one strong model with an isolated
  `CLAUDE_CONFIG_DIR` each — no skill, skill at the baseline commit, skill at HEAD. Tasks: the
  public `rhiever/superpowers-benchmark` set if its licence allows, otherwise 30 issues from
  SWE-bench-Live; a task counts as solved only when every required check passes.
- Run the first two arms now. **Stop before the paid run:** show the owner the task count and the
  cost estimate from a 3-task pilot and wait for approval.

**Testing (TDD — tests BEFORE implementation):** fixture transcript → correct phase split and
counters; the benchmark scorer marks a fixture task solved only when all checks pass.

**DoD (Definition of Done):**
- [ ] `EXP-skill-effect.md` holds the phase table for 10 real tasks and the pilot table (3 tasks, arms `none` and `baseline`: solved, usage, time per run). Owner decisions 2026-12-13: the pilot only; it runs as Stage 16 on layout B (AGR-144, replaces AGR-132); the full run is not approved
- [ ] the file states the share of task time spent on dispatch hand-offs, repeated exploration and repeated test runs — the number Stage 7 is gated on
- [ ] the pilot estimate and the owner's approval of the pilot are recorded

**Code rules:** stdlib only, reads existing artifacts, no telemetry

---

<!-- mb-stage:3 -->
### Stage 3: Rules and prompts fit the model

**Role:** developer

**Files:** `rules/key-rules.json`, `rules/CLAUDE-GLOBAL.md`, `rules/RULES.md`, `agents/mb-engineering-core.md`, `agents/mb-discipline-strict.md`, `agents/mb-tooling-core.md`, `agents/mb-debugger.md`, `SKILL.md`, `references/pipeline.default.yaml`, `scripts/mb-reviewer-resolve.sh`, `scripts/mb-rules.sh`, `docs/pipeline-yaml.md`, `references/agents.md`

**What to do:**
- Three rule classes in `rules/key-rules.json`: `constraint` (data safety, permissions, secrets,
  destructive actions, honest results, foreign changes — always on, locked), `project` (architecture,
  TDD, coverage, folder layout — on when the project profile says so), `advice` (SOLID, DRY, KISS,
  YAGNI, size thresholds — never a defect on their own). The rendered default block holds
  constraints and the outcome rules; an existing user selection survives the upgrade.
- Move the method sections of `agents/mb-engineering-core.md` (§2–§5) to
  `agents/mb-discipline-strict.md`; strong models get read-the-item, scope, wiring, evidence,
  escalation, status. TDD stays as RED → GREEN for new non-trivial logic and bug fixes; an existing
  test that already proves the behavior is enough.
- One wording everywhere for Contract-First and DIP: they apply when a second implementation or an
  external boundary exists (rules, core, strict addendum, `review_rubric.tests`).
- `code_context`: "available, prefer it when the index is ready"; the rendered block omits the line
  while `mb-rag.py status` is `unconfigured`, and the RAG offer is made once per project, not per session.
- Add the working rules both reviews agree on and the text lacks: explore before asking; put
  independent questions in one message; do not reopen a decision without a new fact; do not delegate
  one simple lookup; reuse evidence while it is valid.
- `agents/mb-debugger.md:111,115`: the examples print whether a variable is set, never its value.
- Delete the unread `checks:` list under `stage_pipeline` and
  `roles.reviewer.override_if_skill_present` with its branch in `mb-reviewer-resolve.sh`.

**Testing (TDD — tests BEFORE implementation):** default render has no `project`/`advice` rule and
keeps one when the saved selection has it; a dispatch plan for `opus` has no TDD/Contract-First/Clean
Architecture section and one for `*haiku*` has all; the rendered block has no `code_context` line on
an unconfigured index; `mb-reviewer-resolve.sh` returns `mb-reviewer` with a `superpowers` directory
present; the debugger examples run with `IDENTITY=secret` print no `secret`.

**DoD (Definition of Done):**
- [x] rendered global block ≤ 3 KB (was 5.9 KB); `agents/mb-engineering-core.md` ≤ 6 KB (was 10.2 KB)
- [x] the Contract-First condition reads the same in all four places (one grep, one wording)
- [x] `grep -rn 'override_if_skill_present\|protocol_abc_defined' --exclude-dir=.memory-bank .` hits only `CHANGELOG.md`
- [x] the owner confirmed the change of AGR-112 and it is recorded (AGR-128, 2026-12-13); the hint for an uninitialized index is Stage 9
- [x] the five tests green; existing rules and pipeline tests green; ruff and shellcheck clean

**Code rules:** deletion over addition; a repeated mistake is prevented by a test, not by a paragraph

---

<!-- mb-stage:4 -->
### Stage 4: Context and memory hold only what is current and relevant

**Role:** developer

**Files:** `hooks/mb-session-start.sh`, `hooks/mb-semantic-recall.sh`, `hooks/mb-recall.sh`, `hooks/lib/recall_index.py`, `hooks/lib/indexer.py`, `scripts/mb-console.sh`, `scripts/mb-context.sh`, `scripts/mb-agree.sh`, `scripts/_lib.sh`, `scripts/mb-work-resolve.sh`, `scripts/mb-roadmap-sync.sh`, `references/agreements.md`, `references/session-memory.md`, `references/orchestrator-console.md`

**What to do:**
- Session start: inject `orchestrator-console.md` only while its plan is open and a track is
  running or a question is open; "Recent Sessions" is one line per session, at most three, and skips
  sessions that begin with a subagent brief.
- Per-prompt recall prints nothing when no hit passes a relevance floor and at most two hits
  otherwise; the floor comes from the score distribution of 20 real prompts and is recorded next to
  the constant.
- `mb-context.sh:270` and the lexical recall skip `notes/archive/`.
- Recall labels and ranks down superseded and rejected agreements in the form `mb-agree.sh` writes
  (`[superseded by AGR-N]`, `[rejected]`; `recall_index.py:46`).
- `mb-agree.sh add --scope <plan-or-stage>` marks a one-off permission; `sync` drops it from the
  managed block once that plan is in `plans/done/`. Mark AGR-108, 117, 120, 121, 122, 123.
- One function for "the active plan" in `scripts/_lib.sh` (frontmatter `status: in_progress`, then
  the roadmap block); `mb-context.sh:180`, `mb-work-resolve.sh:71-86`, `mb-roadmap-sync.sh:133` and
  `mb-compact.sh` call it.
- Memory files are not rewritten when their content is unchanged.
- Verify first, fix if confirmed: the reported drift between `CLAUDE.md`, `AGENTS.md` and the registry.

**Testing (TDD — tests BEFORE implementation):** closed plan → no console body; a reviewer-brief
session is not listed; an unrelated prompt yields empty recall; a note under `notes/archive/` is
never "Latest note"; a superseded agreement is labelled and ranks below an active one; a scoped
agreement leaves the block when its plan is done; the four callers return the same active plan on
one fixture bank.

**DoD (Definition of Done):**
- [x] `mb-session-start.sh` output in this repo ≤ 2 KB (was 6.1 KB)
- [x] recall for "add a retry to the http client and write a test" in this bank prints 0 bytes
- [x] AGR-108 left the managed block; AGR-117/120/121/122/123 are scoped to `pi-native-integration#Stage 5` and leave on the first `mb-agree.sh sync` after the owner closes that plan
- [x] the seven tests green; existing session-memory and agreements tests green; shellcheck and ruff clean

**Code rules:** single writer for `agreements.md`; fail open in hooks

---

<!-- mb-stage:5 -->
### Stage 5: Orchestration does what its contract says

**Role:** developer

**Files:** `scripts/mb-work-plan.sh`, `scripts/mb_work_waves.py`, `scripts/mb_work_claims.py`, `scripts/mb_drive_state.py`, `scripts/mb_drive_decide.py`, `scripts/mb_team_guard_core.py`, `adapters/pi_native_settle.mjs`, `adapters/pi_native_work.mjs`, `hooks/mb-drive-resume-gate.sh`, `scripts/mb-work-state.sh`, `adapters/git-hooks-fallback.sh`, `agents/mb-qa-runner.md`, `settings/merge-hooks.py`

**What to do:**
- Order by dependencies: topological sort of `Blocked-by` in `mb-work-plan.sh:315-327` and the wave
  builder; an item starts only when its prerequisites are done. A cycle is an error, not a guess.
- `/mb drive`: `--outcome stop_human:<why>` stops the run and keeps the reason
  (`mb_drive_state.py:172-185`, `mb_drive_decide.py:210-214`).
- Team guard: only `mb-team.sh` subcommands that start or drive a team register an orchestrator;
  `status` and other read-only ones do not (`mb_team_guard_core.py:42-45, 231-232`).
- Settle and resume: a run records its session id and only that session resumes it
  (`pi_native_settle.mjs:30-57`, `mb-drive-resume-gate.sh:102-104`, `mb-work-state.sh`).
- Pre-commit runs the flow check only for an `active` goal (`git-hooks-fallback.sh:258`).
- QA: a scenario step marked irreversible is not re-run in a fix cycle; the runner reports it as
  already done (`agents/mb-qa-runner.md`, the scenario format).
- Pi native runner: passes the workflow and host to the planner and flips the checkbox after `done`.
  The rest of the shared contract (verify cadence, fix cycles, QA, ADaPT) needs a loop rewrite and is
  Stage 11 (escalation 152c712b…:5:1:1 resolved as decompose, owner decision 2026-12-13).
- Reinstall keeps a hook the user disabled (`settings/merge-hooks.py`).
- Verify first, fix if confirmed: ambiguous REQ-ID tracing; checks that read a pipeline config other
  than the resolved one.

**Testing (TDD — tests BEFORE implementation):** `svp-roadmap-backlog-db` fixture → task 9 before
task 3; a dependency cycle exits non-zero; `stop_human:max-cycle` gives `stop_human` with the reason
and no pivot; `mb-team.sh status` then an edit is allowed; a run file from another session is not
resumed; a paused goal does not trigger the flow check; a disabled hook stays disabled after reinstall.

**DoD (Definition of Done):**
- [x] across `specs/*/tasks.md` the planner emits 0 items before one of their prerequisites (was 17 in six specs)
- [x] the seven tests green; existing work, drive, team and Pi suites green; shellcheck, ruff and the adapter lint clean
- [x] each "verify first" item is either fixed with a test or closed in the plan with the evidence that it does not reproduce

**Code rules:** scripts decide order and state; fail closed on ownership

---

<!-- mb-stage:6 -->
### Stage 6: Agreeing on requirements takes one to three rounds

**Role:** developer

**Files:** `commands/discuss.md`, `commands/sdd.md`, `commands/plan.md`, `references/mb/discuss.md`, `references/mb/sdd.md`, `references/templates.md`, `scripts/mb-spec-validate.sh`

**What to do:**
- `/mb discuss`: research first, then all independent questions in one message, each with a
  recommended answer; only sections the task needs; one final confirmation. Batch is the default;
  the one-question deep mode stays behind a flag for unclear tasks (`commands/discuss.md:78-99, 173-182`).
- A compact spec for an ordinary feature — goal, behavior, constraints, acceptance criteria,
  changes, checks — in one file the validator accepts; the full triple stays for a new subsystem or
  a critical system. Existing specs keep working without migration.
- No requirement repeated across spec files; no wrapper plan when the spec is already executable;
  metadata a script can compute is computed; the project's usual test layers are not asked again; a
  local change to one requirement edits that requirement only.
- `commands/plan.md` already plans proportionally; align `sdd.md` and `templates.md` with it.

**Testing (TDD — tests BEFORE implementation):** `mb-spec-validate.sh` accepts a compact spec and
still accepts every existing spec in the bank; doc tests pin the batch default and the single
confirmation.

**DoD (Definition of Done):**
- [x] a scripted `/mb discuss` run on a fixture feature reaches the confirmed draft in ≤ 3 user turns (count the current number on the same fixture first and record both)
- [x] `mb-spec-validate.sh` gives the same result as before for every spec under `.memory-bank/specs/` (35 specs: 25 pass; 10 failed before this stage for reasons in the specs themselves and are a follow-up) and passes on the compact fixture
- [x] doc tests green

**Code rules:** ask only what changes the result or the risk

---

<!-- mb-stage:7 -->
### Stage 7: Fast track and tool-recorded evidence

**Role:** developer

**Decision recorded 2026-12-13.** Stage 2 measured 8.4% of agent time in hand-offs, repeated
exploration and repeated tests (upper bound 18.0%), below the 30% gate. The state machine
(`mb-work-next.sh`) and the grouping of items into execution units are therefore dropped. What
stays is what the numbers and AGR-124 support: a fast track without hand-offs, evidence a tool
records, one full-suite run at the end, and a short command file for the default path.

**Files:** `scripts/mb-evidence.py`, `scripts/mb-done-gates.sh`, `scripts/mb-workflow.sh`, `references/pipeline.default.yaml`, `references/effort-tiers.md`, `commands/work.md`, `commands/done.md`, `references/work-reference.md`, `references/work-loop-reference.md`, `agents/plan-verifier.md`, `SKILL.md`

**What to do:**
- `mb-evidence.py test -- <command>`: the tool runs the command itself and stores the result keyed
  by the git tree hash (tracked diff + untracked files) and the command; `check test` answers
  whether a passing record exists for the current tree. A record carries a seal over its body, so an accidental hand edit is caught; it is not tamper-proof against an agent with a shell.
  `plan-verifier`, `mb-done-gates.sh` and the fast track read it, so an unchanged tree is not
  tested twice and `/mb done` after a verified plan starts the full suite 0 times.
- Proof that a test detects the change: `mb-evidence.py test --against <base-ref>` reruns the same
  command on the base code in a temporary worktree and records whether at least one test fails
  there. A change without a behavior change declares it (`--no-behavior-change "<why>"`) and the
  reviewer sees the reason. This is the red→green proof; the order in which the model wrote test
  and code is not checked.
- Fast track — the path for the `small` tier (and the answer to "do it quickly"): no plan file, no
  implementer dispatch, the main session does the work; before it says "done": `mb-evidence.py
  test` on the final tree and one independent review of the diff in a fresh context (cross-model
  when one is configured, otherwise a reviewer subagent), recorded by the same tool and keyed by
  the diff digest. Blocking: findings confirmed by a run or by a quoted code path, severity blocker
  or major in ordinary use. Minor findings go to the report as follow-ups. A second round looks at
  the changes since the first; a third needs the owner. Selected by task size, no new flag.
- `commands/work.md` keeps what the default presets need (target resolution, the per-item loop for
  `simple` and `medium`, dispatch format, hard stops). Governed, ensemble, QA, ADaPT, contract-task
  and parallel sections move to the two reference files, each linked from the step that uses it.
  Text is moved, not rewritten.
- One call closes an item: `mb-work-state.sh close <item>` runs the protected-path check, `done`, the
  checkbox flip and the graph catch-up, takes the run id and source from the run state, and prints
  nothing about a missing Eval declaration when the source declares none.

**Testing (TDD — tests BEFORE implementation):** `close` on a fixture run leaves the same state
and checkboxes as the four separate calls; a record exists only after the tool ran the
command; an edited tree invalidates it and an unchanged one reuses it; `--against` reports "no
failing test on base" for a test that passes on both; the fast-track gate refuses "done" without a
test record and a review record for the current tree; every section moved out of
`commands/work.md` is linked from it.

**DoD (Definition of Done):**
- [x] `/mb done` after a verified plan on an unchanged tree starts the full suite 0 times (was 2)
- [x] a fixture small task completes on the fast track with 0 implementer dispatches, 1 test record and 1 review record
- [x] `wc -c commands/work.md` ≤ 25 KB (was 54.6 KB); every heading of the baseline file exists in it or in the two reference files
- [x] the tests above green on the changed files (the plan Gate covers the affected tests of the whole plan)

**Code rules:** evidence comes from a tool, not from a claim; no new flag for the user

---

<!-- mb-stage:8 -->
### Stage 8: Compare and switch the defaults

**Role:** analyst

**Files:** `.memory-bank/experiments/EXP-skill-effect.md`, `.memory-bank/reports/2026-10-07_proportional-effort-baseline.md`, `CHANGELOG.md`

**What to do:**
- Runs after Stage 16: take the pilot arms from it and the phase report on 10 new real tasks
  done with the installed skill.
- Fill the "After" section of the proportional-effort report.
- Decide per stage: keep, cut further, or revert. New defaults ship only for stages that did not
  lower the solve rate; user pipeline settings are kept; the changelog and the update notice name
  every changed default and the command that restores the old one.
- Check the other adapters (OpenCode, Codex, Pi) on one task each.

**Testing (TDD — tests BEFORE implementation):** none new; the full suites and the benchmark are the evidence.

**DoD (Definition of Done):**
- [ ] the pilot's third arm (`head`, the same 3 tasks) and the before/after phase tables are in `EXP-skill-effect.md`, with the note that 3 tasks show cost and gross failures, not a solve-rate difference
- [ ] a task solved without the skill or at the baseline and failed at `head` is investigated and the cause written down; the decision per stage (keep, cut further, revert) is recorded
- [ ] each stage's own tests were green when it closed; Python 3.11 and the full suite are covered by CI and the release run (AGR-134, AGR-142, AGR-145)

**Code rules:** a shortcut that lowers the result is not accepted

---

<!-- mb-stage:9 -->
### Stage 9: A strong model decides how; rules arrive when their phase starts

**Role:** developer

**Files:** `rules/key-rules.json`, `memory_bank_skill/key_rules.py`, `adapters/_lib_agents_md.sh`, `commands/mb.md`, `scripts/mb-plan.sh`, `scripts/mb-plan-sync.sh`, `scripts/mb-work-plan.sh`, `scripts/mb_rules_check_lib.sh`, `references/pipeline.default.yaml`, `hooks/mb-phase-context.sh`, `settings/hooks.json`, `rules/phases/plan.md`, `rules/phases/build.md`, `rules/phases/review.md`, `rules/phases/publish.md`, `rules/CLAUDE-GLOBAL.md`, `rules/RULES.md`, `agents/mb-engineering-core.md`, `agents/plan-verifier.md`, `agents/mb-reviewer.md`, `agents/mb-reviewer-quality.md`, `commands/work.md`, `commands/plan.md`, `references/templates.md`, `hooks/mb-graph-nudge.sh`, `tests/pytest/test_hook_budgets.py`, `tests/pytest/test_no_unbounded_commands.py`, `tests/pytest/test_rule_references.py`

**What to do (AGR-126):**
- Autonomy contract in the dispatch prompt and the always-on block for models outside
  `discipline.strict_models`: binding are the constraints (data safety, permissions, secrets,
  scope, honest evidence) and the outcome (DoD, `Files:` ownership). The method is the model's own:
  order of work, decomposition, test first or after, which search tool, and leaving a plan's
  "What to do" steps when another route meets the DoD — it reports the deviation in one line and
  goes on. It stops to ask only before an irreversible or outward-facing action, or when two
  readings of the task lead to materially different results.
- Plans state outcomes: `commands/plan.md` and the plan template describe "What to do" as a
  suggested route; DoD, `Files:` and constraints are the contract.
- Gates check outcomes, not process: `plan-verifier` verifies DoD lines, evidence records and
  behavior; it does not fail an item for the order of test and code, for a missing
  Protocol/ABC, or for a changed route. Reviewer findings that cite only an advice-class rule
  (SOLID, DRY, size thresholds) are minor unless they show a concrete defect.
- Advisory hooks stay quiet for a strong model: `mb-graph-nudge.sh` and similar reminders print
  nothing unless the project enabled them; blocking hooks remain only for constraints (protected
  paths, dangerous commands, team guard).
- Phase rules: `rules/phases/{plan,build,review,publish}.md` (each ≤ 2 KB) are added to the context
  by `hooks/mb-phase-context.sh` once per session when the phase starts — plan mode or `/mb plan`,
  first file edit, review command, first commit or push — and forgotten on compaction. What moves
  there leaves the always-on block. Hosts without the hook keep the rules inline.
- Wording that helps a strong model, kept short: a repeated mistake is closed by a check in code
  or a test, not by stronger wording; "can you / I want X" is an order, "why / what do you think"
  is a question; when a rule makes the agent stop, it names the rule and quotes it; a decision is
  reopened only on a new fact.
- Base rules stay (AGR-133, replaces AGR-129): `rules/phases/build.md` and a short section of the
  engineering core state SOLID, DRY, KISS, YAGNI, DDD grouping by bounded context, Clean
  Architecture dependency direction, modular monolith for the backend, modular FSD for the frontend
  and the Testing Trophy as what the resulting code looks like — on by default for every model and every project, in
  `rules/key-rules.json` as default-on entries of the build phase. Reviewers apply them: a
  violation with a concrete consequence is a finding. What is not a gate: the order of test and
  code, interface-first, and a numeric threshold with no other symptom. The full text stays in
  `rules/RULES.md`.
- Index hint (AGR-128): with a code or memory index ready, the rules say `code_context` is preferred
  for implementation lookups; with none initialized, one line tells the model to offer or run the
  setup (`memory-bank rag init`) once per project. Remove the remaining mandatory wording from
  `adapters/_lib_agents_md.sh` and `commands/mb.md`.
- Advice is not a defect in code either: the rules checker and the `review_rubric.code_rules`
  bullets treat SOLID/DRY/KISS/YAGNI findings as minor unless a concrete consequence is shown
  (`memory_bank_skill/key_rules.py` `DEFAULT_QUALITY`, `scripts/mb_rules_check_*.sh`).
- Simple plans (AGR-131): the plan template requires Context, stages with `Files:` and DoD, and one
  Gate. "Testing", "Code rules" and "Risks" are optional and omitted when they would only restate
  the defaults; the boilerplate line "Code rules: SOLID, DRY, KISS, YAGNI, Clean Architecture" is
  gone. `/plan` starts by listing open plans that touch the same files or topic. A stage's role
  defaults to developer unless it says otherwise. `mb-plan-sync.sh` removes checklist, roadmap and
  status entries of a plan file that no longer exists.
- Three tests on the skill itself: every registered hook finishes inside its registered timeout;
  every external command a hook or script starts has a time limit; every rule reference
  (`AGR-N`, `§`, rule ids) in rules and agent prompts points at something that exists.

**Testing (TDD — tests BEFORE implementation):** the phase hook emits `build.md` on the first Edit
and nothing on the second; emits again after a compaction event; a dispatch prompt for `opus`
contains the autonomy contract and one for `*haiku*` does not; `plan-verifier` on a fixture where
the test was written after the code and the DoD holds returns PASS; the nudge hook is silent by
default; the three self-tests pass.

**DoD (Definition of Done):**
- [x] always-on global block ≤ 2.5 KB with the phase rules out of it; each phase file ≤ 2 KB; a default install delivers SOLID, DRY, KISS, YAGNI, DDD, Clean Architecture, modular monolith (backend), modular FSD (frontend) and Testing Trophy lines at the first file edit
- [x] a new plan scaffold has no Testing, Code rules or Risks section; `mb-plan-sync.sh` after deleting a plan file leaves no entry of it in checklist, roadmap or status
- [x] `agents/plan-verifier.md` and the reviewer prompts contain no check of test/code order or of a required Protocol/ABC
- [x] the six tests above green; existing hook, rules and verifier tests green; shellcheck and ruff clean

**Code rules:** constraints are few and enforced in code; everything else is advice

---

<!-- mb-stage:10 -->
### Stage 10: Review is strong on the full track and never slow for nothing

**Role:** developer

**Files:** `agents/mb-reviewer.md`, `agents/mb-reviewer-lead.md`, `agents/mb-reviewer-logic.md`, `agents/mb-reviewer-tests.md`, `agents/mb-reviewer-security.md`, `agents/mb-reviewer-scalability.md`, `agents/mb-judge.md`, `agents/codex-reviewer.md`, `scripts/mb-review.sh`, `scripts/mb-work-review-parse.sh`, `references/review-checklist.md`, `references/pipeline.default.yaml`, `commands/review.md`, `commands/team.md`

**What to do (AGR-124, AGR-125):**
- Full track keeps its strength: lenses or a cross-model reviewer, blocker and major findings
  block, the reviewer is a different model from the author where the host offers one. No limit on
  diff size and no forced split.
- A finding carries its proof: the affected code quoted, the conditions under which the defect
  shows, and — for blocker and major — a failing run or a traced code path. A finding without proof
  is returned to the reviewer, not to the implementer.
- Severity by reach: blocker and major are for ordinary use; a state that needs a contrived setup is
  minor at most and goes to the backlog. This is the rule that ends hardening rounds on advisory
  mechanisms.
- Rounds: the first sees the full diff and the requirements; the next sees the changes since the
  previous one, the earlier findings and the code they touch. An unchanged diff under unchanged
  requirements is not reviewed again (the review record is keyed by diff digest, Stage 7). Further
  rounds follow the pipeline limit; the judge still ends the loop.
- Dispute: the implementer may answer a finding with a reason instead of a fix; the lead or judge
  decides, and the owner sees the reason in the report.
- `references/review-checklist.md`: a short list where every line names a defect class a past review
  of this project or its users missed (start from the 24 verified on 2026-12-13: forward
  dependencies, evidence taken on trust, a gate passing on "nothing ran", session ownership, private
  text in a second channel, deletion instead of move). It replaces generic rubric bullets in the
  reviewer payload; projects extend it.
- No judge where a deterministic check already decides (tests red, a gate exit code).

**Testing (TDD — tests BEFORE implementation):** a blocker without proof is rejected by the parser;
a second round's payload holds only the changes since the first plus the earlier findings; an
unchanged diff reuses its review record; a 3 000-line diff is accepted; a disputed finding reaches
the judge with its reason; the payload contains the checklist and no dropped rubric bullet.

**DoD (Definition of Done):**
- [x] the six tests above green; existing review, severity-gate and judge tests green
- [x] `grep -rn '800' agents commands references/pipeline.default.yaml` shows no diff-size limit, and no reviewer prompt refuses a diff by size
- [x] `references/review-checklist.md` exists with ≥ 10 lines, each tied to a recorded defect

**Code rules:** a review finding is a claim with evidence; strength comes from proof, not from rounds

---

<!-- mb-stage:11 -->
### Stage 11: The Pi runner follows the shared work contract

**Role:** developer

**Files:** `adapters/pi_native_work.mjs`, `adapters/pi_native_commands.mjs`, `tests/pytest/test_pi_native_work.py`, `references/pi-native-integration.md`

**What to do:**
- Verify cadence and waves: honour each item's `verify` / `final_verify` and the wave order from the
  planner; an item without a verifier self-checks.
- Fix cycles: a verify FAIL and a review CHANGES_REQUESTED go back to the implementer within
  `max_cycles` instead of throwing; today only a judge NO_GO loops.
- QA step, ADaPT escalation and ensemble review — or delegate the per-item loop to the shared
  contract the other hosts use, whichever is smaller.
- Check in a live Pi session that a bash tool call inherits `MB_SESSION_ID`, so a run started from
  Pi resumes in its own session; record the result.

**DoD (Definition of Done):**
- [x] on the Pi fixture host a `medium` run verifies once at plan end, and a verify FAIL re-dispatches the implementer
- [x] `test_pi_native_work.py` green on the local Pi SDK; `node --check` clean
- [x] the `MB_SESSION_ID` inheritance result is written into `references/pi-native-integration.md`

---

<!-- mb-stage:12 -->
### Stage 12: Tests run once

**Role:** developer

**Files:** `agents/plan-verifier.md`, `scripts/mb-done-gates.sh`, `scripts/mb-evidence.py`, `scripts/mb-work-plan.sh`, `hooks/mb-phase-context.sh`, `rules/phases/publish.md`, `commands/work.md`, `commands/done.md`, `references/work-loop-reference.md`, `references/effort-tiers.md`, `references/pipeline.default.yaml`, `agents/mb-engineering-core.md`

**What to do (AGR-134, replaces AGR-071):**
- During work the implementer runs the affected tests — new ones and existing ones that cover the
  changed files (`mb-test-run.sh --changed-since`) — through `mb-evidence.py test`, so the result is
  recorded.
- The plan-end verifier checks DoD and requirements against the code and reads the recorded results;
  it reruns only what has no valid record for the current tree. The final `/mb work` item and
  `/mb verify` no longer start the full suite. `final_verify` keeps its meaning "the one verifier
  pass", without the full-suite flag.
- The full suite runs once, before the first push or PR: the publish phase asks for
  `mb-evidence.py test --full` and accepts an existing record for the unchanged tree. `/mb done`
  checks the record; it starts the full suite itself only when the repository has no remote.
- A stage marked as a risky checkpoint in the plan keeps its own verifier pass; nothing else gets one.
- Publish gate (AGR-142): a push or PR checks for a passing full-suite record; the mode is a
  per-project setting (`publish_gate` in `<bank>/.mb-config`: block | warn | block-without-ci,
  default block, asked once). This repository: block-without-ci.

**DoD (Definition of Done):**
- [x] on a fixture plan with three stages the full suite starts 0 times during `/mb work`, `/mb verify` and `/mb done`, and once at the first push; a second push on the unchanged tree starts it 0 times
- [x] the verifier on a tree with valid records starts 0 test commands; after an edit it reruns the affected tests only
- [x] in a repository without a remote `/mb done` starts the full suite once
- [x] the tests for the three lines above green; existing verifier, done-gates and evidence tests green

---

<!-- mb-stage:13 -->
### Stage 13: Base rules apply where they belong

**Role:** developer

**Files:** `rules/phases/build.md`, `rules/key-rules.json`, `memory_bank_skill/key_rules.py`, `hooks/mb-phase-context.sh`, `scripts/mb-init-bank.sh`, `references/mb/init.md`, `rules/RULES.md`, `agents/mb-engineering-core.md`, `agents/mb-reviewer-quality.md`, `references/effort-tiers.md`, `commands/plan.md`, `references/templates.md`, `scripts/mb-plan.sh`, `references/pipeline.default.yaml`, `commands/qa.md`, `references/work-loop-reference.md`

**What to do (AGR-138):**
- One rule in the build phase text does most of the work without any detection: new code and new
  modules follow the base rules; an edit inside existing code follows the conventions of that code
  (naming, layering, test style), and SOLID, DRY, KISS and YAGNI apply everywhere.
- `/mb init` sets the starting profile from what it finds: a repository with no source files yet
  gets the full base set (modular monolith, Clean Architecture, FSD, DDD, Testing Trophy); a
  repository with existing code gets architecture `existing` — "match the conventions already in
  the code" — plus the four principles, and says so in one line with the command that changes it.
- Precedence, stated in `rules/RULES.md` and applied by the renderer: project rule files
  (`RULES.md`, the rules profile) over existing code conventions over the skill defaults.
- No bank, no architecture: in a project without a Memory Bank the build phase delivers only the
  four principles and "match the existing code". The fast track reviews correctness, not
  architecture.
- Reviewers: in a project with architecture `existing`, a finding about structure cites the
  convention of the surrounding code, not the skill default.
- Short `/plan` command (AGR-140): it teaches one shape — a plan with a single stage; a second
  stage is added only at a real boundary. Phase and sprint are not mentioned in the command except
  for one trigger line: "the work spans several specs, or one spec must be cut into parts delivered
  one after another → read `references/templates.md` § Plan decomposition". That section keeps the
  Phase → Sprint → Stage rules unchanged. "Plan as execution wrapper" moves to the reference too.
  The scaffold's DoD no longer pre-fills "tests pass" and "lint clean". Target: `commands/plan.md`
  ≤ 5.5 KB.
- QA mode (AGR-139): when QA is on, the test cases are written with the plan or right after it —
  the plan command keeps that step as one line linking to `commands/qa.md` — and the QA run comes
  after the review step: the bundled default becomes `qa.position: after_review`; a project that
  set `before_review` keeps it.

**DoD (Definition of Done):**
- [x] `/mb init` in an empty fixture repository writes the full base set; in a fixture repository with source files it writes architecture `existing`
- [x] the build-phase output in a project without a bank contains SOLID/DRY/KISS/YAGNI and no modular monolith, FSD, DDD or Clean Architecture line
- [x] a project `RULES.md` line that contradicts a default wins in the rendered block
- [x] `wc -c commands/plan.md` ≤ 5.5 KB (was 8.7 KB); a new scaffold's DoD has one empty criterion line
- [x] `commands/plan.md` contains the words phase and sprint only in the one trigger line; with QA on and no project override the resolved workflow runs QA after review
- [x] tests for the three lines above green; existing rules and init tests green

---

<!-- mb-stage:14 -->
### Stage 14: Agreements have a lifetime

**Role:** developer

**Files:** `scripts/mb-agree.sh`, `references/agreements.md`, `commands/agree.md`, `commands/done.md`, `hooks/lib/recall_index.py`, `scripts/mb-plan-sync.sh`, `scripts/mb-checklist-v2.py`, `.memory-bank/agreements.md` (through `mb-agree.sh` only)

**What to do (AGR-143):**
- Every new agreement is recorded either as a standing rule (`--standing`) or scoped to a piece of
  work (`--scope <plan|spec>[#<stage>]`, or a commit). Without either, `add` proposes the active
  plan as scope and asks. `scope` accepts spec topics as well as plan files.
- A scoped agreement expires when its plan or spec is done: it leaves the managed block, `list` and
  recall (today only the block drops it). `done N` closes a one-off with no plan; `supersede N --by M`
  links an old entry to an existing newer one. The registry stays append-only; statuses change,
  entries are never deleted; `list --all` shows everything.
- `add` compares the new statement with active standing rules (reuse the `/mb conflicts` overlap)
  and prints the close ones: "close to AGR-030 — supersede?". It never supersedes by itself.
- `/mb agree review` lists candidates: entries of finished plans, old standing rules nobody cited,
  overlapping pairs. `/mb done` prints one line when there are candidates. Nothing retires without
  the owner's confirmation.
- Apply the owner-confirmed triage (`notes/2026-12-14_agreements-triage.md`, all rows accepted
  2026-12-14) with the new commands. Owner answers: AGR-001/003/004/008 rejected and Track 2 leaves
  the roadmap; AGR-018 kept as an opt-in layer, off by default; AGR-027 kept as a constraint (honest
  evidence); AGR-115 scoped to this plan; AGR-030 + AGR-035 merged into one entry.
- Test selection guard (AGR-145): when the targeted selection of `mb-test-run.sh` /
  `mb-evidence.py test` covers more than half of the suite's test files, it does not start; it says
  this is effectively the full suite, which runs before a release, and runs only with an explicit flag.
- `mb-plan-sync.sh` prune: a plan in `plans/archive/` counts as present; every removed entry is
  printed; only entries of plans found nowhere are removed.

**DoD (Definition of Done):**
- [x] `add` without `--standing`/`--scope` proposes the active plan; `scope N <spec-topic>` works
- [x] after the plan of a scoped entry moves to `plans/done/`, the entry is absent from the block, `list` and recall, and present in `list --all`
- [x] `add` of a statement overlapping an active rule prints that rule's id; `agree review` on this bank lists 0 candidates after the triage is applied
- [x] `list` of this bank shows only the kept and still-open entries (78 on 2026-12-14; `review` finds 0 candidates); a sync after `/mb compact` keeps the checklist blocks of archived plans and prints each pruned entry
- [x] a targeted selection over half of a fixture suite runs no test and prints the release-run message; with the explicit flag it runs
- [x] tests for the lines above green; existing agreements and plan-sync tests green

---

<!-- mb-stage:15 -->
### Stage 15: Recall finds the agreement that answers the question

**Role:** developer

**Files:** `hooks/lib/recall_index.py`, `hooks/lib/recall_floor.py`, `hooks/mb-recall.sh`, `hooks/mb-semantic-recall.sh`, `tests/pytest/` (new eval fixture)

**What to do:**
- Build a fixed set of at least 12 real questions (Russian and English, from this and earlier
  sessions) with the agreement or note that answers each; run it on the cleaned registry.
- Find why the answer is missed (indexing, Russian tokenization/stemming, ranking, floor, superseded
  entries ranking high) and fix the cause; superseded, rejected and expired entries never outrank an
  active one.

- Backend (AGR-148): recall uses the embeddings backend when its model is already on the machine,
  BM25 otherwise (`hooks/lib/searcher.py` `resolve_backend`); a backend switch never re-encodes the
  corpus inside the prompt hook — it answers with BM25 and re-encodes later, outside the hook
  (`hooks/mb-semantic.py`).
- Result 2026-12-14, real bank, default resolution (embeddings present): `/mb recall` top-3 14/14
  (ru 8/8, en 6/6, pilot question found), prompt hook 10/14; BM25 only: 6/14 and 5/14 — the misses
  are all cross-language (Russian question, English entry), which BM25 cannot match; CI pins the
  BM25 same-language subset (`tests/pytest/test_recall_eval.py`).

**DoD (Definition of Done):**
- [x] the right entry is in the top 3 for ≥ 10 of 12 questions, Russian and English alike; the 4 questions that failed on 2026-12-13 pass
- [x] no superseded, rejected or expired entry appears above an active one on the set
- [x] the eval runs as a test; recall latency stays within its hook budget

---

<!-- mb-stage:16 -->
### Stage 16: A pilot that measures the skill's effect

**Role:** developer

**Files:** `tools/skill_benchmark/pilot/` (Dockerfile, pilot.sh, grade.py, proxy), `tools/skill_benchmark/README.md`, `.memory-bank/experiments/EXP-skill-effect.md`

**What to do (AGR-144, replaces AGR-132):**
- Layout B: the agent runs with a real shell inside the container; model calls go through a proxy
  on the host, so the Pi login never enters the container. Arms on the same tasks: without the
  skill, with the current skill (optionally with the skill at the plan baseline). Model (AGR-149):
  DeepSeek V4.1 Flash on the OpenCode Go subscription by default; Sol via ChatGPT stays selectable.
- Build and dry-run without model calls; then show the cost estimate and wait for the owner's
  approval before the paid run. Runs after Stages 14–15 and the verifier, so it measures the final
  skill.

**DoD (Definition of Done):**
- [ ] a dry run with a stub model completes all arms end to end; the container holds no credential (checked by a test)
- [ ] the owner approved the cost estimate before the paid run
- [ ] `EXP-skill-effect.md` holds solved tasks, cost and time per arm with the spread

---

## Risks and mitigation

| Risk | Probability | Mitigation |
|------|-------------|------------|
| Uncommitted foreign changes in files this plan edits (`SKILL.md`, `commands/work.md`, `commands/plan.md`, `commands/done.md`, `scripts/mb_work_waves.py`) | H | Commit or hand them over before Stages 3, 5, 6 and 7 start; read `mb-coord.sh active` first |
| Users relying on TDD or Clean Architecture lose them on upgrade | M | Saved selections are kept; the update notice names the changed defaults and `/mb rules` restores them |
| Stricter gates block projects that passed before (no tests, zero counts) | M | A project can declare "no tests"; the failure message says which evidence is missing and how to provide it |
| Topological order changes the sequence of plans already in progress | M | Applies to items not yet started; a run in progress keeps its recorded order |
| Tests pin strings in prompts, `work.md` and rules | H | Each stage updates its own pinned tests; full suites run at plan end |
| The benchmark is costly or too noisy | M | 3-task pilot and owner approval; the spread is reported and decides nothing below it |
| The plan itself grows into new machinery | M | Stage 7 is gated on data; no stage adds a command, a mode or a flag the user must remember |

## Gate (plan success criterion)

Stages 1–16 have every DoD item checked; each stage's affected tests were green when it closed and
the plan-end verifier finds no DoD item unmet (the full suite belongs to the release run and CI —
AGR-134, AGR-142); `EXP-skill-effect.md` holds the layout-B pilot (AGR-144) and the before/after
phase tables, total time per task is below the Stage 2 baseline, and no pilot task that passed
without the skill fails with it — or the owner's decision on what to cut next is recorded.
