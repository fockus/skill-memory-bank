# /mb work — loop reference

Reference material moved out of `commands/work.md` to keep that file under the 400-line zone limit (`references/work-reference.md` is full too). The normative default loop stays in `commands/work.md`; this file holds the lookup tables and the loop steps it links (§ Per-item loop sections moved from `commands/work.md`).

## Contents

- [Target resolution forms](#target-resolution-forms)
- [Worktree rule](#worktree-rule)
- [Hard-stop epilogue](#hard-stop-epilogue)
- [Durable vs. ephemeral progress](#durable-vs-ephemeral-progress)
- [Arguments](#arguments)
- [Related commands](#related-commands)
- [Per-item loop sections moved from `commands/work.md`](#per-item-loop-sections-moved-from-commandsworkmd)
  - [Step 1 — composition flags](#step-1--composition-flags)
  - [Step 2 — planning steps](#step-2--planning-steps)
  - [5a0. Eval-first gate (red MANDATORY — before implement)](#5a0-eval-first-gate-red-mandatory--before-implement)
  - [5a0b. Quality DoD — render once, give it to all three (C6)](#5a0b-quality-dod--render-once-give-it-to-all-three-c6)
  - [5a1. Contract task: two dispatches, then the red gate](#5a1-contract-task-two-dispatches-then-the-red-gate)
  - [5b1. Eval and contract evidence (independent of verifier cadence)](#5b1-eval-and-contract-evidence-independent-of-verifier-cadence)
  - [5c. Verifier diff scope](#5c-verifier-diff-scope)
  - [5c1. ADaPT fork (only when step 1's `adapt.enabled`; `--no-adapt` = today's halt)](#5c1-adapt-fork-only-when-step-1s-adaptenabled---no-adapt--todays-halt)
  - [5c2. QA (only when step 1 JSON has `qa` and the item has `qa: true`)](#5c2-qa-only-when-step-1-json-has-qa-and-the-item-has-qa-true)
  - [5d. Review step (only if workflow includes `review`)](#5d-review-step-only-if-workflow-includes-review)
  - [5e. Judge step (only if workflow includes `judge`)](#5e-judge-step-only-if-workflow-includes-judge)
  - [5f. Fix-cycle (only if workflow includes `fix`)](#5f-fix-cycle-only-if-workflow-includes-fix)
  - [5g. Item done — the sequence `close` runs](#5g-item-done--the-sequence-close-runs)
- [Parallel runs from one session](#parallel-runs-from-one-session)
  - [Concurrent core-file writes](#concurrent-core-file-writes)

## Target resolution forms

The first positional arg `<target>` resolves in this order:

| Form | Input | Resolution |
|------|-------|------------|
| 1 | Existing path (plan `.md` or spec `tasks.md`) | Used as-is, no search performed |
| 2 | Substring of a plan basename | Searches `<bank>/plans/*.md` (excluding `done/`); single hit wins, multiple = ambiguity exit |
| 3 | Topic name | Checks `<bank>/specs/<topic>/tasks.md`; if present with `mb-task` markers, resolves to that file |
| 3b | OpenSpec change (`<id>` or path to `openspec/changes/<id>`) | Runs `mb-openspec.sh import` (new) or `sync <topic>` (already imported), then resolves to `specs/<topic>/tasks.md`. A conflict or error exits 1 before any work; resolve with `mb-openspec.sh sync <topic> --take openspec|bank`. An explicit OpenSpec target never falls to a native topic: a native or differently-linked topic of the same name, a symlink/archive/foreign path exits 1; a bare id that also matches a plan name exits 2 (use `openspec/changes/<id>` or the full plan file name) |
| 4 | Freeform (≥ 3 words) | Exits 3; the driver presents candidates from both `plans/` and `specs/` and asks the user to confirm |
| 5 | Empty target | A plan link inside the `<!-- mb-active-plans -->` block of `roadmap.md` (`scripts/mb_work_active.py`): skips `status: paused\|cancelled\|done\|blocked` and open `depends_on`; the only eligible link, else the only `in_progress` one, else exit 2 |

**Form 3** is the direct spec-task path: if you have `specs/inventory-sync/tasks.md` containing `<!-- mb-task:N -->` markers, `/mb work inventory-sync` will execute those tasks directly — no plan file required.

**Form 3b** end of run: print `mb-openspec.sh export <topic> --mb <bank>` (dry-run) and ask the user before the same command with `--write`; never write OpenSpec unasked.

**Form 4** candidates include both `plans/*.md` and `specs/*/tasks.md`, so the user can pick either artifact type when input is ambiguous.

## Worktree rule

**Worktree rule (inter-plan vs. intra-plan parallelism).** **Inter-plan parallel runs are supported ONLY from separate git worktrees — one worktree per plan.** A worktree gives each plan its own working tree, index, and `progress.md`/`checklist.md`, so two unrelated plans' file writes and `git add`/commit operations never contend for the same `.git/index` or core files. **Intra-plan parallel** (several stages of the *same* plan running concurrently, in one worktree) is supported directly: each concurrent stage must be independently-scoped work with **a single owner per shared file** — this plan's own dispatch discipline (see *Parallel runs* below) is what prevents two runs from writing the same file at once, not the worktree boundary.

## Hard-stop epilogue

When any hard stop fires, the loop halts, whatever the flags. The orchestrator surfaces the trigger, the item state, and the next reasonable action (rerun with adjusted flags, edit pipeline.yaml, compact, etc.).

## Durable vs. ephemeral progress

During a run, the **durable** record of what is actually done is the DoD checkboxes in the source file (flipped only via `mb-work-checkbox.sh`) plus each run's `.work-state` slot (`phase`, `item_no`, `steps[]`) — that is what a resumed session, or another concurrent run, must trust. `TaskUpdate` (or any other UI-facing status ping) is **ephemeral** — a live-progress signal for the human/orchestrator's benefit only, never the source of truth for whether an item completed, and never something another run or a resumed session should rely on.

## Arguments

| Flag | Meaning | Sprint |
|------|---------|--------|
| `<target>` | Plan / spec topic / freeform / empty | 2 |
| `--workflow NAME` / `--tier T` | Select a named workflow from `pipeline.yaml:workflows`, or the one `effort_tiers.T` maps to | 4 |
| `--verify stage\|plan\|run\|off` / `--cost premium\|optimal\|economy` / `--host H` / `--qa` | Verifier cadence; cost tier (models per role class); host override; QA on for this run (5c2) | presets |
| `--range A-B` | Range over stages (plan) or tasks (spec) or sprints (phase) | 2 |
| `--dry-run` | Print selected workflow + execution plan, don't dispatch | 2 |
| `--step` | Stop after each closed item and wait for the owner (`work_pause stage`); hard stops apply as always | 3 |
| `--auto` | No pause for this run when the profile says `work_pause stage`; otherwise a no-op | 3 |
| `--review` / `--judge` / `--fix` (+ `--no-*`) | Compose stages for this run; `--fix` adds the review→fix loop (requires `--review`) | 4 |
| `--max-cycles N` / `--loop N` | Override `pipeline.yaml` review `max_cycles` — the fix-cycle ceiling | 3 |
| `--budget TOK` | Initialise token budget; halt at `stop_at_percent` | 3 |
| `--no-adapt` | No ADaPT fork (5c1): an escalation or failed verify halts the item as before | adapt-lite |
| `--allow-protected` | Permit Write/Edit on `protected_paths` globs | 3 |
| `--slim` / `--full` | Context strategy for sub-agents — exports `MB_WORK_MODE=slim` (or `full`) for the loop subshell | Phase 4 (Sprint 2) |
| `--contract` | Opt in to the sprint-contract phase for this run only (persist per-project via `pipeline.yaml:review.require_contract: true`) | work-loop-v2 (Phase 2) |

## Related commands

- `/mb plan <type> <topic>` — produces the plan file `/mb work` consumes.
- `/mb sdd <topic>` — creates `specs/<topic>/{requirements,design,tasks}.md`; `tasks.md` is directly executable by `/mb work`.
- `/mb config` — manage `pipeline.yaml` (roles → agent mapping, review_rubric, severity_gate, max_cycles, on_max_cycles, budget thresholds, protected_paths).
- `/mb verify` — explicit plan/spec verification (also runs as the verify step inside the loop).
- `/mb done` — close the session after a successful `/mb work` run.

## Per-item loop sections moved from `commands/work.md`

Moved verbatim (Stage 7 of the performance-simplification plan); `commands/work.md` keeps the default path (`simple`, `medium`) and links each step here.

### Step 1 — composition flags

**Thread every supported composition flag the user typed into this call verbatim** — that is what turns `/mb work <target> --review --fix --loop 4` into `implement → verify → review → fix → done` with a bounded fix-cycle. `--fix` and `--judge` each require `review` (exit 2 otherwise); a flag-added `fix` on a preset with no loop block gets loop defaults (`returns_to: verify`, `max_cycles` from `pipeline.yaml:review`). The returned JSON contains `steps`, `entrypoint`, `interactive`, `loop`, `verify_cadence`, `self_verify`, `adapt` (step 5c1), and `qa` only when QA is on (step 5c2). `--tier trivial` exits 2: no `/mb work` needed, unless the project maps it in `effort_tiers`. The orchestrator MUST follow this workflow instead of hard-coding one order. `--auto`, `--budget`, `--range`, `--loop N` and `--max-cycles N` are driver flags, not arguments to this resolver (`--loop` and `--max-cycles` here only select output). `--max-cycles N` — and its alias **`--loop N`** — overrides `workflow.loop.max_cycles` for this run only: it is the ceiling on review→fix cycles before `on_max_cycles` handling fires (step 5f), not a count of review dispatches to run unconditionally. A plan's `qa: on` declaration counts as `--qa` for both this call and step 3's `mb-work-plan.sh` (a spec target: the wrapper linking it, `grep -l '^linked_spec: *specs/<topic>' <bank>/plans/*.md`); without it, no flag.

### Step 2 — planning steps

2. **Run planning steps only when selected.** If the selected workflow contains:

- `discuss` — run the `/mb discuss <topic>` contract: one-question-at-a-time interview, write `context/<topic>.md`, EARS-validate it. This is interactive; do not pretend it happened without user answers.
- `sdd` — run the `/mb sdd <topic>` contract: create/update `specs/<topic>/{requirements.md,design.md,tasks.md}` and validate with `mb-spec-validate.sh`.
- `plan` — run the `/mb plan <type> <topic>` contract or create a plan-as-wrapper linked to the spec.

If the selected workflow has only planning steps (for example `requirements-plan`), stop after these artifacts are created and summarize paths. Do not dispatch implementers.

### 5a0. Eval-first gate (red MANDATORY — before implement)

For **any task carrying an Eval declaration** — gated or not — **materialise the eval code before implement**; writing the failing test is D-05's first step of the task, not an afterthought. REQ-008 keys this gate on the declaration, not on gatedness: a non-gated docs/config task whose structural Eval is a real file/section/linter check runs the same red→green cycle. Only a validated non-gated **waiver** (`**Eval:** none — waiver: <reason>`) skips it. Then record the observed red through the authoritative writer (never by editing the state JSON directly — direct JSON editing is forbidden):

```bash
# write the exact Eval command to a file, then:
bash "$SKILL_DIR"/scripts/mb-work-state.sh eval-red --cmd-file <path> --output-re '<ERE>' [--expected-exit <n>] --run-id "$RUN_ID" --mb <bank>
```

The **helper itself** runs the byte-identical `--cmd-file` from the repo root and matches the C1 anchors (`--output-re`, plus `--expected-exit` when declared) against the *actual* observed output and exit — you do not pass a verdict, exit, or match flag; a green/red cannot be spoofed through the CLI. `eval-red` exits:

- **0** — the declared red was actually observed → proceed to implement.
- **1** — a **foreign failure** (actual output does not match `--output-re`, or actual exit ≠ `--expected-exit`) or an already-green command. This is a **FAIL that blocks implement** — a fake or absent red is not a contract. **No flag reopens it:** `eval-red` has no `--force`/`--override` and rejects any unknown argument with exit 2, and an item whose declared, non-waived Eval has no proven red→green is refused by `mb-work-state.sh done` with **exit 5** — so the item cannot be closed through the sanctioned sequence either. The two real ways forward are to make the declared red actually appear (fix the anchor, or the command, or the code) or — for a non-gated task only — to waive the Eval in the spec. A user instruction to press on regardless grants no mechanical exemption; record it in `progress.md` through `mb-work-progress-append.sh` and expect the item to stay open.
- **2** — usage / broken state / uncompilable ERE.

**Waiver only for non-gated.** A task with no runtime surface may waive the behavioural red (`**Eval:** none — waiver: <reason>`) **only when it is non-gated**; a gated task must carry a real red. The verify step (5c) later runs `eval-green`, which reruns the byte-identical command and demands an actual green.

### 5a0b. Quality DoD — render once, give it to all three (C6)

Render the criterion the work will be judged by ONCE, before dispatching anyone, and keep the path: implementer, reviewer and judge must hold the same bytes, and a second render is how that stops being true.

```bash
QUALITY_DOD=<bank>/tmp/quality-dod-<item_no>.md
bash "$SKILL_DIR"/scripts/mb-quality-dod.sh --spec <bank>/specs/<topic> --mb <bank> > "$QUALITY_DOD"
```

Exit 1 = a rule source the spec declares does not exist — **halt the item**; a review judged against rules nobody selected is worse than one that never ran (REQ-017). Spec-less (plan) runs set `QUALITY_DOD=""` and skip this step. Inline the file's contents verbatim into the implementer prompt below, into `§5d` via `--quality-dod "$QUALITY_DOD"`, and into the judge prompt in `§5e`. Never edit or reflow it.

### 5a1. Contract task: two dispatches, then the red gate

A task carrying `**Layer:** contract` is ONE checkbox but TWO implementer dispatches: the registry it declares has to be frozen before the checkers that satisfy it exist, and the current loop dispatches an implementer once per item.

1. **Dispatch A (declare).** Prompt composed exactly as 5a, plus: write NO product or checker files; print `MB_CONTRACT_CHECKERS_JSON={"checkers":[…]}` as its own block **before** the final `MB_WORK_RESULT_JSON=` line, then stop. The envelope stays the last non-empty block, so S5's report contract is untouched.
2. **Orchestrator.** Validate that JSON, write the fenced ```json Contract-checkers``` block into the task body — the bank is written by the orchestrator, never by the agent — and record `bash "$SKILL_DIR"/scripts/mb-work-state.sh step contract_declared --run-id "$RUN_ID" --mb <bank>`.
3. **Dispatch B (build).** Hand back the frozen registry; the implementer writes only the checkers and their unit tests.
4. **Red gate.** Once the checker unit tests are green: `bash "$SKILL_DIR"/scripts/mb-contract-gate.sh red --spec <spec-dir> --mb <bank>`. Exit 0 → proceed to business implementation. Exit 1 (`fake_red` — a checker green before the code exists; `foreign_failure` — it failed for some other reason) or exit 2 → **local hard stop**: item stays open, checkbox is not flipped, no business implement dispatch. Do **not** route this into the ADaPT fork (5c1): `complexity_escalation` describes a task's complexity, not a checker that proves nothing, and routing it would defer an immediate refusal until the cycles run out. A requirement no checker can observe is the same hard stop, class "spec defect".

**Resume.** A schema-valid registry in the task body **and** a `contract_declared` step → skip A, resume at B. Missing either → repeat A. Business implementation stays blocked until `red` exits 0.

### 5b1. Eval and contract evidence (independent of verifier cadence)

**Eval-green first (for any task that recorded an eval-red in 5a0, including `verify: false` and cadence `off`).** Rerun the byte-identical command through the authoritative writer and require an actual green before spending verifier/reviewer cycles:

```bash
bash "$SKILL_DIR"/scripts/mb-work-state.sh eval-green --cmd-file <path> --run-id "$RUN_ID" --mb <bank>
```

The helper reruns the saved (byte-identical) `--cmd-file` and exits 0 **only** on an actual exit 0; a still-red command or a drift of `--cmd-file` vs the recorded `cmd` → exit 1, which **halts** the item (the implementation did not turn its own declared red green).

**Contract checkers (any spec whose contract task is closed).** Then `bash "$SKILL_DIR"/scripts/mb-contract-gate.sh verify --spec <spec-dir> --mb <bank>`. Exit 1 = verification FAIL, a checker is still red. Exit 2 = the red-evidence gate refused and **no checker ran**: a checker whose red was never observed, or whose registry command changed since it was, cannot be verified against. Both halt the item.

### 5c. Verifier diff scope

The file list is the item's `Files:` line from its body **intersected with** files actually changed since baseline (get the changed-file set with `bash "$SKILL_DIR"/scripts/mb-work-diff.sh --run-id "$RUN_ID" --name-only --mb <bank>`). If the item declares no `Files:` line, fall back to the full baseline diff across every path — omit `--files` entirely: `bash "$SKILL_DIR"/scripts/mb-work-diff.sh --run-id "$RUN_ID" --mb <bank>`, which runs the **single-arg** `git diff <baseline>` form (baseline commit vs. working tree — never `<baseline>..HEAD`), so it sees both any commits made since baseline **and** this item's still-uncommitted edits, without requiring a commit; this loop does not authorize one. Hand the same list to the verifier as `Item files:` (comma-separated) — its targeted tests run on it, not on everything changed since a baseline that does not move between uncommitted items (I-246); omit the line when the item has no `Files:`. Scoping to `--run-id`'s own `baseline_ref` and `--files` is what keeps a co-running parallel run's edits from leaking into this item's judged diff.

Tests run once (AGR-134). Each implementer records the affected tests of the change with
`mb-evidence.py test --changed-since <Baseline ref>`; `Final item: yes` (`final_verify`) is the one
plan-end verifier pass: it checks DoD and requirements against the code and runs the same command,
which reuses the record of an unchanged tree and after an edit reruns the affected tests only. No
`/mb work` item and no `/mb verify` starts the full suite: affected tests day to day; the full suite before a push or PR, as the project's `publish_gate` decides (default `block`)
(`rules/phases/publish.md`). Under `plan`/`run` cadence a stage with a `**Checkpoint:**` line (a
risky checkpoint) also gets its own verifier pass.

### 5c1. ADaPT fork (only when step 1's `adapt.enabled`; `--no-adapt` = today's halt)

The fork opens when the implementer report carries a `complexity_escalation` block (`python3 "$SKILL_DIR"/scripts/mb_work_adapt.py parse --file <report>`: exit 0 = block, 1 = none, 3 = invalid → treat as `BLOCKED`) or when `mb-work-state.sh adapt-check [<sub-item>] [--item-tokens N] --declared "<item Files csv>" --changed <name-only file|-> --run-id "$RUN_ID" --mb <bank>` reports `trigger: true` (reasons `verify_fail_cycles`, `review_cycles`, `judge_cycles`, `eval_not_green`, `item_token_budget`, `scope_violation`; changed list from `mb-work-diff.sh --name-only`). After each phase event record `mb-work-state.sh step eval_fail|review_cycle|judge_cycle` (`@<sub-item>` suffix as for `verify_fail`) before adapt-check.
- **Default (`pause: off`):** `esc-open --bank <bank> --run-id "$RUN_ID" --item-id <item> --cycle <n> --mode autonomous --triggers <reasons csv> [--degraded <csv>]` → `decision` `auto_split`: dispatch `roles.planner` in decompose mode, then `mb-work-state.sh split <item> --subitems '<json>'` (sub-items run through the same steps, each closed with `sub-done <id>`), then `esc-resolve --bank <bank> --id <escalation_id> --resolution decompose`. `split` exit 6 (refused at `max_depth`): stop for the owner, the item stays open (AGR-180). Only when the owner chooses to go on with a stub: `esc-open` with the same flags plus `--split-refused` → `stub_continue` → `mb_work_adapt.py stub-backlog --bank <bank> --spec-topic <slug> --task-id <n> --reason <text> --flag <NAME> --capability <phrase>` before any code edit (exit 1 = halt: summary, no code), re-dispatch the implementer with the stub protocol (`MB-ADAPT-STUB backlog=<I-NNN> flag=<NAME> eval=<driver>` marker in the docstring, default-off flag, driver printing `MB-ADAPT-STUB-PATH: baseline|staged`), then `esc-resolve --bank <bank> --id <escalation_id> --resolution stub_continue --backlog-id <I-NNN>`.
- **HITL (`pause: stage`):** `esc-open --bank <bank> --run-id "$RUN_ID" --item-id <item> --cycle <n> --mode hitl --triggers <reasons csv>` → `fork_user`: offer continue / simplify / decompose / skip, then `esc-resolve --bank <bank> --id <escalation_id> --resolution <choice>` (`--backlog-id <I-NNN>` for skip). `decision: stop_run` (`adapt.cascade_stop` consecutive escalations) stops before the next dispatch with the recommendation to revise the whole spec. A clean `done` calls `esc-clean --bank <bank> --run-id "$RUN_ID" --item-id <item>`.
- **Mechanical gates:** the parent's `done` exits 6 while a sub-item is open, and a split past `adapt.max_depth` exits 6. When the diff carries `MB-ADAPT-STUB`, verify runs `mb_work_adapt.py verify-stub --repo . --diff-file <name-only file> --backlog <bank>/backlog.md`; exit 1 or 2 = FAIL. All esc-* / verify-stub / stub-backlog calls are `python3 "$SKILL_DIR"/scripts/mb_work_adapt.py <cmd>`.
- **Run summary:** `esc-summary --bank <bank> --run-id "$RUN_ID"` (escalations, corrections, open skips, stubs with backlog ids).

Procedure: `references/adapt.md` § "/mb work handling".

### 5c2. QA (only when step 1 JSON has `qa` and the item has `qa: true`)

Runs at `qa.position`: `after_review` (default, AGR-139) → after the review/judge gate passes, before 5g; `before_review` (a project that sets it) → right after a 5c PASS (after 5b1 when the item has `verify: false`). `QA_RUN="$RUN_ID-qa<n>"`, `<n>` = `qa_cycle` from `mb-work-state.sh status` (absent = 0). Medium/low bugs are listed in the item report and §6, never fixed here.
1. **Stand.** Run `qa.prepare` when non-empty; a non-zero exit **halts** with its output — an environment failure, not a bug, no cycle spent.
2. **Run.** Dispatch `mb-qa-runner` as `commands/qa.md` § run says, with `selection` = `@<topic>` (the plan's `topic:`) for QA from the declaration at cadence `stage` or `plan`, else `qa.selector`, `run_id = $QA_RUN`, `expected_build = $(git rev-parse HEAD)` (the loop does not commit, so `prepare` deploys the working tree). Any scenario BLOCKED or SKIP (report title) → **halt**: QA did not finish (dead or stale stand, missing precondition), an environment failure, never a fix cycle.
3. **Gate.** `bash "$SKILL_DIR"/scripts/mb-qa-bug.sh --mb <bank> gate --run "$QA_RUN" --gate '<qa.gate as JSON>'`. Exit 0 → continue the chain; exit 2 → halt (input error, or no QA evidence: `qa/runs/<run>/report.md` missing, nothing executed, or a BLOCKED/SKIP scenario); exit 1 → `bash "$SKILL_DIR"/scripts/mb-work-state.sh qa-cycle --max <qa.max_cycles> ${RUN_ID:+--run-id "$RUN_ID"} --mb <bank>`:
   - exit 0 → re-dispatch the implementer (5a prompt) with the full bodies of the blocking bugs (`mb-qa-bug.sh list --json --open --run "$QA_RUN"` names them; bodies in `<bank>/qa/bugs.md`), their evidence paths under `<bank>/qa/runs/$QA_RUN/`, and: "Regression test first when the defect is reachable from tests; never edit `<bank>/qa/`"; the regression test for a blocking bug carries `mb:case reg-<bug id lowercased>` in a comment. A fix diff touching `<bank>/qa/test_cases/` (other than `reg-*.md` written by `mb-qa-bug.sh`) → **halt**. Then 5b, 5b1, 5c, and back to 5c2.
   - exit 3 → `qa.on_max_cycles`: `stop_for_human` halts; `continue_with_warning` needs explicit human confirmation before the item continues as WARN.

### 5d. Review step (only if workflow includes `review`)

**Assemble the payload deterministically first — never a hand-rolled prompt.** Before dispatching any reviewer, build the review payload with the reviewer-2.0 orchestrator, which owns diff discovery, calibration examples, and touched-file test-cache resolution so the reviewer only has to judge one pre-assembled document (REQ-100):

```bash
bash "$SKILL_DIR"/scripts/mb-rules-check.sh --files <touched-csv> --base HEAD --out json > <bank>/tmp/rules-check-<N>.json
bash "$SKILL_DIR"/scripts/mb-review.sh --emit-payload --plan <plan path> --item <N> --run-id "$RUN_ID" --mb <bank> \
  ${QUALITY_DOD:+--quality-dod "$QUALITY_DOD"} --rules-check-json <bank>/tmp/rules-check-<N>.json
```

**Rounds and reuse (AGR-124).** `mb-review.sh` keys the review by the diff digest (`scripts/mb_review_rounds.py`, the evidence record of `mb-evidence.py`). **Exit 3** = this diff was already reviewed under the same plan context, Quality DoD and sources: stdout is the recorded normalized report — dispatch no reviewer, take it straight to the gate or judge. After every parsed review, record it so the next round can build on it:

```bash
python3 "$SKILL_DIR"/scripts/mb_review_rounds.py record --plan <plan path> --item <N> --mb <bank> --reviewer <agent> < <normalized-report>
```

Round 1 sees the whole diff and the requirements; a later payload holds only the changes since the recorded round, the earlier findings (with any dispute) and the code they touch. No diff is refused or split by size (AGR-125). Round limits stay the pipeline's (`loop.max_cycles`, the judge ends the loop).

Run the checker ONCE and reuse the same JSON for the reviewer and the judge (C6). `mb-review.sh` exits 1 without emitting a payload when that JSON carries a CRITICAL violation — code that already breaks the agreed rules does not get a review spent on it, and no reviewer is dispatched. Add `--source` for each present locator (`spec_path`, `plan_path`, the last QA report); it appends `## Sources`.

**Detecting touched-file test status — a single, unambiguous check:** the assembled payload contains a `## Auto-generated findings (MUST INCLUDE)` heading **if and only if** this item's touched-file tests were failing (`mb-review.sh` only emits that heading when its resolved `tests_pass` is exactly `false` — verified: its `## Prior evidence` section then also prints the literal line `tests_pass: False`). Concretely: `grep -q '^## Auto-generated findings' <payload>` (or, equivalently, `grep -q 'tests_pass: False' <payload>`) — record the result (e.g. `TESTS_FAILING=1` on a match) for the parsing step below. Absence of the heading means tests were passing, or no cached evidence existed for this run; treat both the same (do not pass `--require-tests-blocker`).

Give every reviewer the `## Graph` block from §5a0c (the same bytes the implementer got) next to the payload.

If the workflow has no `review_profile`, resolve the single reviewer agent with `mb-reviewer-resolve.sh` (it reads `roles.reviewer.agent` — e.g. this project's `codex-cli`, or the skill-default `mb-reviewer` fallback —). Dispatch **that resolved agent** (`model=<json.step_models.reviewer>`; ensemble aspect reviewers take the same unless `roles.<reviewer_x>.model` is set) with the assembled payload as its prompt — never a hard-coded `Task(mb-reviewer)` — and parse the verdict with `mb-work-review-parse.sh`.

If `review_profile: ensemble`, dispatch 3-5 aspect reviewers from `review_ensemble.reviewers` in parallel with fresh scoped context only: plan/spec, verifier report, diff, previous lead report. Reuse the **exact same** `mb-work-diff.sh --run-id "$RUN_ID" --files …` output built for 5c for every aspect reviewer — one diff computation, shared across the ensemble, so every reviewer judges the identical scoped changeset (consistency). Then dispatch `review_ensemble.lead_role` to synthesize one canonical report. The lead reviewer must verify previous-cycle issues first, deduplicate aspect findings, separate blocking issues from backlog candidates, and emit strict JSON. When step 1's JSON carries `review_lenses` (`mb-workflow.sh --lenses`, e.g. a `/mb team` track), dispatch only the reviewers whose `focus` it lists.

**Pre-wave codex health-check (only when a reviewer is external/cross-model):** before dispatching an external review wave — an aspect reviewer or the whole review step routed through the `codex` CLI — run `bash "$SKILL_DIR"/scripts/mb-work-codex-preflight.sh --json --mb <bank>` first. In-model-only review (no external reviewer configured for this run) never runs the preflight at all — it is skipped entirely, so no false SKIPPED note is ever written. If the preflight reports `available:false`, **or** the reviewer's own output later parses (via `--external`, below) as `verdict:"SKIPPED"` (the `codex-reviewer` subagent tripped its own preflight and returned `{"status":"SKIPPED"}`), do not let the judge close a governed item alone silently: write `cross-model review SKIPPED (<reason>)` into this item's stage report **and** append a `NOTE` entry to `<bank>/progress.md` — loud, never silent. Treat the gate as **degraded**, not failed — the in-model reviewer/judge (if any) may still complete the item on the remaining evidence, but the cross-model coverage that would have caught a cross-model-only class of issue simply did not run this cycle.

**Parsing mode — `--external` for cross-model reviewers:** when the resolved reviewer is external / cross-model (a reviewer dispatched through the `codex` CLI transport, e.g. the global `codex-reviewer` subagent), parse its output with `mb-work-review-parse.sh --external` instead of the strict default — it normalizes a real GPT reviewer's "APPROVED with issues" down to `CHANGES_REQUESTED` (recomputing counts from issues, never trusting self-reported ones), maps the codex-reviewer issue schema (`description`/`recommendation`/`info` severity/`line:null`), and passes a `{"status":"SKIPPED"}` payload straight through as `verdict:"SKIPPED"`. The in-model `mb-reviewer`, and the ensemble's `lead_role` (which always stays in-model even when its aspect reviewers are external), keep the strict parse — no `--external` there.

**`--require-tests-blocker` — the REQ-103 "cannot drop" safety net, BEFORE the severity gate:** append this flag to the `mb-work-review-parse.sh` call above whenever this item's touched-file tests were failing (the `## Auto-generated findings` fact captured above). If the normalized output still lacks a `category:"tests"` / `severity:"blocker"` issue — the reviewer dropped or downgraded it, or the cross-model review itself parsed as `SKIPPED` — the parser prepends the missing finding, forces `verdict:"CHANGES_REQUESTED"`, and logs a warning; a red test can never silently pass the gate through an omitted, softened, or skipped review. Idempotent (a tests/blocker already present is left untouched, never duplicated) and opt-in: omit the flag when touched-file tests were passing, and parsing stays byte-identical to today (REQ-105). This does not weaken the preflight-based SKIPPED handling above — the pre-wave health-check still fires its own loud stage-report/`progress.md` note regardless of this flag; `--require-tests-blocker` only changes what the *parsed* verdict becomes once tests are known to be failing.

**Proof.** The parser rejects (exit 1) a `blocker` or `major` without `evidence` (`run: <command> -> <output>` or `code: <file>:<line> <quoted line>`): an unproven finding goes back to the reviewer through the retry below, never to the implementer. `evidence` and `dispute` fields survive normalization for the lead and judge.

If the parse exits non-zero (genuinely unparseable reviewer output, or a blocker/major without proof — not a schema mismatch `--external` already tolerates), perform **exactly one** automatic retry before failing the step: re-dispatch the same reviewer once, appending the parser's stderr text to its prompt so the reviewer can self-correct its output, then re-parse. A second parse failure surfaces the raw reviewer output verbatim and halts the review step — never a second automatic retry.

- Reviewers report findings; the lead report feeds `judge` when configured, and judge blockers decide fixes.
- For workflows without `judge`, run `bash "$SKILL_DIR"/scripts/mb-work-severity-gate.sh --counts-stdin --workflow <selected-workflow> --mb <bank> < <normalized-report>`. Exit 0 proceeds to completion; exit 1 enters the bounded fix loop when selected, otherwise halts; exit 2 halts with an input error. Do not fix unrelated backlog findings.

### 5e. Judge step (only if workflow includes `judge`)

Include the `## Graph` block from §5a0c in the judge prompt.

Dispatch `roles.judge` with `model=<json.step_models.judge>` (omit when `inherit`). Give it: plan/spec/DoD, verifier report, lead-review report, previous judge decision, diff, verification evidence, and the **verbatim contents of `"$QUALITY_DOD"`** — the same bytes §5a and §5d received; plus the payload's `## Sources` section verbatim, the same bytes the reviewer saw.

The judge returns strict JSON with `decision`:

- `GO` — acceptance criteria met; proceed to done.
- `GO_WITH_BACKLOG` — acceptance criteria met; register non-blocking `backlog_items` before done.
- `NO_GO` — only `blocking_issues` return to implementation.

When judge is configured, only its blocking issues trigger another fix cycle. Non-blocking findings become backlog.

No judge where a deterministic check already decides: red touched-file tests (the auto tests blocker), a verifier FAIL or a refusing gate exit code is NO_GO by itself — go to 5f with that evidence. The judge rules on what needs judgment: review findings, their reach, disputes and backlog.

### 5f. Fix-cycle (only if workflow includes `fix`)

- Call `bash "$SKILL_DIR"/scripts/mb-work-state.sh cycle ${RUN_ID:+--run-id "$RUN_ID"} --mb <bank>` — this is the deterministic, crash-surviving cycle counter (it enforces `workflow.loop.max_cycles` / CLI `--max-cycles N`, resolved once at step 4, **not** the orchestrator's memory of how many fix-cycles have run):
  - **exit 0** — cycle is still within `max_cycles`; proceed with the fix.
  - **exit 3** — **cycle budget exhausted** ("cycle budget exhausted" on stderr). This is a hard stop **in every run**: do not silently re-dispatch another fix; fall through to the `on_max_cycles` handling below instead.
- Re-dispatch with judge `blocking_issues` when configured; otherwise use the normalized reviewer findings responsible for the failed severity/approval gate. Keep unrelated backlog findings out of the fix scope.
- **Dispute.** The implementer may answer a finding with a reason instead of a fix. Record it — `python3 "$SKILL_DIR"/scripts/mb_review_rounds.py dispute --plan <plan path> --item <N> --mb <bank> --file <f> [--line <n>] --reason "<why>"` — and it travels with the finding: the next round's payload, the lead (`agents/mb-reviewer-lead.md`) or the judge (`agents/mb-judge.md`) decides it. With neither a lead nor a judge, a disputed finding that still fails the gate stops for the owner with the finding and the reason in the item report — not another fix cycle.
- Batch related blockers into one fix dispatch with reproduction steps and affected checks. At re-review highlight the delta and unresolved findings while retaining the required payload and reviewers. Stop on a passing gate. Record allowed non-blockers in the backlog, never downgrade required findings to save a cycle.
- Run protected-path check after the fix.
- Rerun the §5b1 evidence checks, then return to `workflow.loop.returns_to` (normally `verify`), then review/judge again.
- If cycle-exhausted (exit 3) and `on_max_cycles=judge_decides`, run judge once more: `GO_WITH_BACKLOG` may close, `NO_GO` stops for human.
- If cycle-exhausted (exit 3) and `on_max_cycles=stop_for_human`, halt and ask the user.
- If `on_max_cycles=continue_with_warning`, require explicit human confirmation before marking WARN; do not silently mark done.

### 5g. Item done — the sequence `close` runs

```bash
bash "$SKILL_DIR"/scripts/mb-work-state.sh done ${RUN_ID:+--run-id "$RUN_ID"} --mb <bank>
bash "$SKILL_DIR"/scripts/mb-work-checkbox.sh flip <source_path> <item_no> ${RUN_ID:+--run-id "$RUN_ID"} --mb <bank>
```

The `${RUN_ID:+--run-id "$RUN_ID"}` form is required, not decorative. Under `MB_WORK_PARALLEL` the state lives in the per-run slot `<bank>/.work-state/<run_id>.json`, so a bare `done --mb <bank>` reads the singleton, finds nothing and exits 2 (`no active work-state`) — the run can be started but never completed through this sequence. With `RUN_ID` unset (the single-run default) the expansion is empty and the commands are byte-identical to the plain form.

`mb-work-state.sh done` **refuses with exit 5** when the item's declared, non-waived `**Eval:**` has no proven red→green transition in this run's state (no eval record, an unverifiable proof, no observed red, or `green_exit != 0`), and equally when the locator fields resolve to a real tasks.md that has no such item. That refusal is the gate working: re-run `eval-red`/`eval-green` for the item rather than routing around it. A task declaring `Eval: none` (an explicit waiver) and a source with no declaration surface at all stay ungated. On success it sets `phase: "done"` for the current `item_no` — the completion gate `mb-work-checkbox.sh flip` requires before it will touch the source file's DoD bullets. `flip` then converts that item's `⬜`/`[ ]` DoD bullets to `✅`/`[x]`, scoped to its `<!-- mb-stage:N -->` / `<!-- mb-task:N -->` marker block only. **A refused flip (exit 1) means the gate did not truly pass** — treat it as a bug in the loop (state/item mismatch), not as something to work around by editing the file directly.

Workflows without a `judge` step (e.g. `medium`) still route through this exact sequence: `mb-work-state.sh done` is called once `verify` reports PASS — or once implement returns, on an item with `verify: false` — so the flip stays fully deterministic even without a judge gate.

**Graph refresh (bounded, fail-open — I-133).** Immediately after `flip`, refresh the code graph through the single-consumer catch-up CLI so it does not silently drift when the opt-in git hook (`hooks/git/post-commit-codegraph.sh`) is not installed. Because this lives right after `flip`, both governed workflows and `judge`-less workflows like `medium` reach it — every path that flips a checkbox also refreshes the graph:

```bash
GRAPH="<bank>/codebase/graph.json"
[ -f "$GRAPH" ] && python3 "$SKILL_DIR"/scripts/mb-graph-query.py catchup \
  --graph "$GRAPH" --src-root <repo> --json >/dev/null 2>&1 || true
# fail-open: never block or fail the item loop on graph refresh
```

All guards live INSIDE the CLI — never reimplement them inline and **never spawn `mb-codegraph.py` in the background or take ad-hoc locks**: existing-graph-only (first build stays manual — Stage 1 `/mb map` / Stage 6 `/mb graph --apply`), one consumer via the non-blocking `codebase/.graph.lock` flock, hard budget `MB_GRAPH_CATCHUP_BUDGET` (default 30 s, process-group kill), cooldown after a failed attempt, opt-in layer preservation, kill-switch `MB_GRAPH_AUTOUPDATE=off`. The call is synchronous but bounded; a `locked`/`cooldown`/`timed_out` result is fine — the next query or SessionEnd catches up.

## Parallel runs from one session

**Parallel resolve (opt-in, `MB_WORK_PARALLEL`).** For an empty target with `MB_WORK_PARALLEL=1`, pass `--skip-claimed` to `mb-work-resolve.sh`. It conservatively skips sources with live claims, including located `plan`/`spec` items. Explicit targets can still select other stages. Always treat `mb-work-state.sh init` as authoritative: exit 4 refuses a live foreign claim. Never dispatch a refused item or steal a live claim; finish the owning item before retrying, or report the blocked run.

   **Parallel waves (`wave`, AGR-073).** Equal-wave items have disjoint `Files:` and no dependency. With opt-in `MB_WORK_PARALLEL=1` each item needs its own run_id/claim, one owner per shared file, and progress through `mb-work-progress-append.sh`. Dispatch independent items together only after their claims succeed. Defer a refused item (exit 4) and retry after its owner finishes. Keep the final plan/run verifier behind a barrier for all contributing items, even if its own implementation finishes first. Subsequent waves wait for the current one. `verify`/`final_verify` keep their cadence; final verification remains on the last item.

**Parallel opt-in (`MB_WORK_PARALLEL`, off by default).** Everything above is the single-run default — unchanged, byte-identical. Driving **several concurrent `/mb work` runs from one host session** (intra-plan waves, or one plan per git worktree — see *Parallel runs* below) requires exporting `MB_WORK_PARALLEL=1` first, which switches `mb-work-state.sh`/`mb-work-budget.sh` from the legacy singleton files (`.work-state.json` / `.work-budget.json`) to **per-run slots**: `<bank>/.work-state/<run_id>.json` and `<bank>/.work-budget/<run_id>.json`. With the env var set:

```bash
export MB_WORK_PARALLEL=1
RUN_ID=$(bash "$SKILL_DIR"/scripts/mb-work-state.sh new-run-id)
bash "$SKILL_DIR"/scripts/mb-work-state.sh init <source> <first_item_no> --run-id "$RUN_ID" \
  --source-path <source_path> --source-topic <source_topic> --max-cycles <resolved_max_cycles> --mb <bank>
```

`mb-work-state.sh new-run-id` mints a fresh run id up front (prints it, writes nothing) so it can be threaded into `init` from the start. `init` atomically checks and claims the located item and its declared paths. The same item, dependencies, overlapping files and unknown scope block concurrent admission (**exit 4**). Legacy claims keep source exclusivity. Use `--takeover` only for a confirmed abandoned claim with the same key. Reinitialising the same live item preserves its counters and evidence. Thread the same `--run-id "$RUN_ID"` to every subsequent `mb-work-state.sh`, `mb-work-budget.sh`, and `mb-work-checkbox.sh` call for this run — that is what keeps its state, budget, and checkbox-flip gate isolated from any other concurrently running run.

**Parallel runs.** Under `MB_WORK_PARALLEL=1`, `mb-work-state.sh status` (no `--run-id`) only ever sees the singleton path — to enumerate every **live parallel run** (each per-run slot under `<bank>/.work-state/*.json`, plus the singleton if present), use:

`bash "$SKILL_DIR"/scripts/mb-work-state.sh status --all` (alias: `list`). This prints a JSON array of every run's state (run_id, source, item_no, phase, …), so a resuming session can tell which sources are still claimed by a live (`phase != done`) run before minting its own `run_id` and calling `init`.

### Concurrent core-file writes

Two core files are written during a run — under concurrent (parallel) runs each has exactly one writer discipline, never a free-form prose edit:

- **`progress.md` appends** go through the locked, atomic, append-only helper — **required** under `MB_WORK_PARALLEL` (recommended always, even single-run, since it is safe with no contention):

  ```bash
  bash "$SKILL_DIR"/scripts/mb-work-progress-append.sh --text "<entry>" --mb <bank>
  ```

  It serializes concurrent writers behind an owner-token lock, builds the new content in a temp file, and atomically `mv`s it over `progress.md` — no writer ever sees, or produces, a partial/interleaved file. Fail-safe: a lock it cannot acquire in time (or any write error) degrades to a stderr warning and exit 0 — it never wedges the loop, and it never rewrites or removes existing content (append-only).
- **`checklist.md` / DoD bullets** are flipped **only** by `mb-work-checkbox.sh flip` (reaffirming I-093) — never a hand-edit, and never any other script. This is what keeps two concurrent runs from racing on the same checkbox: `flip` is gated on the run's own `.work-state` slot reporting `phase == "done"` for that exact item before it touches a byte of the source file.

**Durable vs. ephemeral progress signal:** see `references/work-loop-reference.md` § Durable vs. ephemeral progress.
