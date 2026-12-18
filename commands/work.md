---
description: "Executes Memory Bank workflow modes from pipeline.yaml — existing plan/spec execution by default, optional full-cycle requirements→plan→implementation→review flows. Use when the user says «реализуй», «продолжай», «следующий шаг», go by the plan."
allowed-tools: [Bash, Read, Task]
---

# /mb work [target] [--workflow NAME] [--tier T] [--verify stage|plan|run|off] [--review] [--fix] [--loop N] [--range A-B] [--auto] [--dry-run] [--budget TOK] [--max-cycles N] [--qa] [--allow-protected]

**Claude Code: follow `references/claude/work.md`, unless it sent you here.** Others: run the workflow mode resolved from `pipeline.yaml`. By default (`medium`), `/mb work` is intentionally simple: **implement → verify → done** from an already-created plan/spec, with one verifier pass at the end of the plan. Presets run from **simple** (implementer self-check only) through **complex** (+ one reviewer) to **governed** (`implement → verify → review ensemble → judge → fix/backlog → done`); other modes: **full-cycle** (`discuss → sdd → plan → implement → verify → done`), **requirements-plan**, **implement-only**, **review-fix**, or **review-only**. Severity gates, judge gates, token budgets, protected-path checks, and the sprint context guard provide hard stops for `--auto` mode.

Resolve `SKILL_DIR` from the loaded skill first (Codex: `${CODEX_HOME:-$HOME/.codex}/skills/memory-bank`); helpers never use bare project-relative `scripts/…` paths. The fallback below preserves Claude Code:
`SKILL_DIR="${MB_SKILLS_ROOT:-${SKILL_DIR:-$HOME/.claude/skills/memory-bank}}"`; stop if `$SKILL_DIR/scripts/_lib.sh` is missing.

## Cost ladder

| Preset (effort tier) | Dispatches per item | Verifier (default cadence) | Tests | When to choose |
|--------|--------------------:|----------|----------|----------------|
| `simple` (small) — implement → done | 1 | none; implementer self-checks | targeted, by the implementer | A small change that still came as a plan. |
| `medium` (standard) — implement → verify → done | 1 (+1 verifier per plan) | `plan`: once, after the last item | targeted per item; full suite before push | **Default.** A plan or spec exists, tests are the evidence. |
| `complex` (large) — + review → fix | 2 clean, ≤6 with fix cycles (+1 verifier per plan) | `plan` | targeted per cycle; full suite before push | Cross-cutting work from a spec (`discuss → sdd` first). |
| `governed` (extra) — + review ensemble → judge → fix | 8 clean, up to ~25 with fix cycles (+1 verifier per plan) | `plan` | targeted per cycle; full suite before push | Security, reliability, accuracy; release gates. |

`--verify=stage|plan|run|off` overrides the cadence for one run. Aliases: `execution` → `medium`, `governed-execution`/`strict` → `governed`; a project workflow without `verify.cadence` gets `plan` (set `stage` explicitly for per-item).

## Reference material

`references/work-reference.md`: workflow modes, verifier cadence, JSON Lines schema, examples, scripts, artifact formats. `references/work-loop-reference.md`: target forms, flags, related commands and every step linked below (eval-first, quality DoD, contract, ADaPT, QA, review, judge, fix, `close`, parallel runs). `references/work-loop-v2.md`: sprint contracts. This file keeps the default path (`simple`, `medium`).

## How `/mb work` resolves your input

The first positional arg `<target>` resolves in this order: (1) Existing path, (2) Substring of a plan basename, (3) Topic name (`specs/<topic>/tasks.md`) or OpenSpec change (`<id>` / `openspec/changes/<id>`: the resolver imports or syncs it into the bank triple, and a conflict exits non-zero before any work), (4) Freeform (≥ 3 words, exit 3 + candidates), (5) Empty target → a plan from the `<!-- mb-active-plans -->` block of `roadmap.md`: plans with `status: paused|cancelled|done|blocked` or an open `depends_on` are skipped (stderr says why), then the only eligible one wins, else the only `in_progress` one, else exit 2 with the eligible list; the form table is in `references/work-loop-reference.md` § Target resolution forms.

Underlying script: `bash "$SKILL_DIR"/scripts/mb-work-resolve.sh [target] [--mb path]`.

Parallel resolve under `MB_WORK_PARALLEL` (`--skip-claimed`): `references/work-loop-reference.md` § Parallel runs from one session.

## Per-item workflow for every host

Run this loop for an explicit `/mb work` request or when Task routing selects it for implementation. Read the selected plan/spec first; an explicit whole-plan request authorizes continuation without repeating per-item approval.

**Dispatch adapters:** Claude Code uses the `Task(...)` examples below unchanged. Codex uses `spawn_agent(agent_type=<resolved name>, message=<same prompt>)` and waits for its result before dependent steps; its final response is delivered to the parent automatically. Codex has no native `/mb` slash command or Claude `Task` tool. Set `MB_AGENT=codex` on Codex; use `--host codex` consistently in workflow and work-plan resolution.

1. **Resolve workflow mode.** Resolve the effective pipeline and selected workflow:

   ```bash
   bash "$SKILL_DIR"/scripts/mb-workflow.sh --mb <bank> --workflow <name-or-empty> [--review|--no-review] [--judge|--no-judge] [--fix|--no-fix] [--brainstorm] [--sdd] [--plan] [--stages a,b,c] [--tier T] [--verify=C] [--host H] [--no-adapt] [--qa] --json
   ```

   **Select once per run.** Check `bash "$SKILL_DIR"/scripts/mb-pipeline.sh path <bank>` with the same host and pipeline environment. For any project, named, agent or global pipeline, preserve its defaults, steps, roles, models, cadence, gates and loop limits. Never inject a tier or rewrite YAML. Stop on resolution errors. Only with the bundled `references/pipeline.default.yaml` and no explicit workflow, tier or stage selection, use the existing `--tier` mapping for the highest risk in scope. Small isolated low-risk edits use `small`, ordinary work `standard`, broad integration `large`, money, auth, security or potential data loss `extra`. If scope is unknown keep the default. Explicit flags win throughout. Re-resolve on a scope or configuration change.

   Thread every composition flag the user typed (`--review --fix --loop 4`, `--judge`, `--qa`, …) into this call verbatim and follow the returned `steps`; `--tier trivial` exits 2 — `references/work-loop-reference.md` § Step 1 — composition flags.

2. **Run planning steps only when selected.**

   `discuss`, `sdd` and `plan` steps (`full-cycle`, `requirements-plan`) run their own command contracts; a planning-only workflow stops after its artifacts — `references/work-loop-reference.md` § Step 2 — planning steps.

3. **Resolve execution target when execution/review steps are present.** If the workflow contains any of `implement`, `verify`, `review`, `fix`, or `done`, resolve the target and range:

   ```bash
   bash "$SKILL_DIR"/scripts/mb-work-plan.sh [--target ...] [--range ...] --verify=<json.verify_cadence> [--cost C] [--host H] [--qa] --mb <bank>
   ```

   The script outputs JSON Lines as described above, including resolved `agent`, `model` (+ `model_source`, `cost`, `host`, `step_models` for verifier/reviewer/judge — cost tiers, `references/work-reference.md` § JSON Lines schema), and `thinking`, plus `verify` / `final_verify` (and `qa` when on) per item (a multi-plan run repeats `--target`).

   Parallel waves (`wave`, AGR-073) and the `MB_WORK_PARALLEL` claim rules: `references/work-loop-reference.md` § Parallel runs from one session.

   On `--dry-run`, print the selected workflow + `## Execution Plan` summary and **stop**; do not dispatch.

4. **Establish durable run-state, then initialise budget (if `--budget TOK` given).** Mint the session's `run_id` once, using the first pending item's `source`/`item_no` from step 3's JSON Lines, and reuse it for every item and every budget call for the rest of this run (this is what survives a compaction/abort — see *Resume after interruption* below):

   ```bash
   RUN_ID=$(bash "$SKILL_DIR"/scripts/mb-work-state.sh init <source> <first_item_no> \
     --source-path <source_path> --source-topic <source_topic> --max-cycles <resolved_max_cycles> --mb <bank>)
   ```

   **Thread `--source-path`/`--source-topic` verbatim from the item's JSON Lines fields of the same name — never omit them.** `<source>` is only the *category* (`plan`/`spec`); the eval gate resolves a task's declared `**Eval:**` through the locator fields. Passing the category alone makes every lookup target the non-existent `<bank>/specs/spec/tasks.md`, at which point `eval-red`/`eval-green` refuse with `no Eval declaration resolvable` and the whole red→green gate silently stops applying to real runs.

   Resolve `<resolved_max_cycles>` once: CLI `--max-cycles N` / `--loop N` wins, else step 1's `loop.max_cycles`, else 2. Pass it to every `init`; the helper's fallback reads only the governed preset and cannot infer this run's selected workflow. If `--budget TOK` was given, run `bash "$SKILL_DIR"/scripts/mb-work-budget.sh init <TOK> --run-id "$RUN_ID" --mb <bank>`. Subsequent steps call `bash "$SKILL_DIR"/scripts/mb-work-budget.sh check --run-id "$RUN_ID" --mb <bank>` after each Task dispatch; exit 1 = warn (log and continue), exit 2 = stop (halt the loop). Add tokens after each Task with `bash "$SKILL_DIR"/scripts/mb-work-budget.sh add <delta> --run-id "$RUN_ID" --mb <bank>`. Threading `--run-id` means an orphaned `.work-budget.json` left over from a different, aborted run is recognised as stale (warn, exit 1) instead of silently throttling this run.

   Several concurrent runs from one session (`MB_WORK_PARALLEL=1`, per-run slots, `new-run-id`, exit 4): `references/work-loop-reference.md` § Parallel runs from one session.

5. **For each pending item** (iterate over the JSON Lines output):

   Keep prompts local to the item. Include its body, DoD, interfaces, file ownership, relevant decisions and the required role/gate inputs below. Link background files by path and pass concise dependency results. Do not replay the full history or load optional sections for inactive steps. For independent verification use a fresh context and the required diff and evidence.

   The stage body is read from the markers in the source file. For `kind=task` items, read between `<!-- mb-task:N -->` markers. For `kind=stage` items, read between `<!-- mb-stage:N -->` markers.

   For every item after the first, re-arm the per-item loop-state (this resets the item's `cycle` counter and `phase` back to `in-progress` while keeping the same session `run_id`):

   ```bash
   bash "$SKILL_DIR"/scripts/mb-work-state.sh init <source> <item_no> --run-id "$RUN_ID" \
     --source-path <source_path> --source-topic <source_topic> --max-cycles <resolved_max_cycles> --mb <bank>
   ```

   ### 5a0. Eval-first gate (red MANDATORY — before implement)

   An item with a declared `**Eval:**` records its red (`eval-red`) before implement — `references/work-loop-reference.md` § 5a0.

   ### 5a0b. Quality DoD — render once, give it to all three (C6)

   Spec runs only (plan runs: `QUALITY_DOD=""`) — `references/work-loop-reference.md` § 5a0b.

   ### 5a0c. Graph context — build once per item, push into 5a, 5d and 5e

   Agents rarely query the graph on their own, so hand them the answer. Run, for the item's `Files:` (≤40 lines in total, paste under a `## Graph` heading in the prompt):

   ```bash
   { bash "$SKILL_DIR"/scripts/mb-graph.sh status | head -1
     for f in <Files: paths>; do
       bash "$SKILL_DIR"/scripts/mb-graph.sh tests "$f" | jq -r '.test_files[]? | "test: " + .'
       bash "$SKILL_DIR"/scripts/mb-graph.sh impact "$f" | jq -r '.dependents[]? | "dependent: " + .src'
     done | sort -u; } 2>/dev/null | head -40
   ```

   Fail open: when the status line is not `fresh`, the graph is stale or absent, or a command fails, paste the single line `Graph: stale or absent — use Grep/Glob/Read` instead and go on. Reviewers and the judge get the same block the implementer got.

   ### 5a1. Contract task: two dispatches, then the red gate

   `**Layer:** contract` tasks — `references/work-loop-reference.md` § 5a1.

   ### 5a. Implement step (only if workflow includes `implement`)

   Dispatch the resolved role agent by name. The installer composes `agents/mb-engineering-core.md` and `agents/mb-tooling-core.md` (its `compose:` list) above the role text, so the prompt holds only the item data — never re-type agent files into it. Pass the JSON Line's `model` (unless `inherit`) and `thinking` only when the host allows those overrides for that role; Claude Code takes reasoning depth from `effort:` frontmatter.
   For static Codex roles, compare the loaded model/effort with the resolved values before dispatch. If they differ, render and reload through the supported host mechanism; if unavailable, report the mismatch and stop that dispatch.
   Never silently substitute model or reasoning level; this also applies to verifier, reviewer, judge and fix dispatches below.
   Other hosts dispatch by name with their own tool (SKILL.md § Invocation); without named dispatch, read the role file and its `compose:` partials.
   Append the `## Graph` block from §5a0c to the prompt.
   When the JSON Line has `discipline: "strict"` (model in `pipeline.yaml` `discipline.strict_models`), append the body of `"$SKILL_DIR"/agents/mb-discipline-strict.md` to the prompt; a `calm` item carries `autonomy` instead — append that text verbatim (AGR-126: constraints and the DoD bind, the method is the model's; the plan's "What to do" is a suggested route).
   When step 1 gave `self_verify: true` or the item has `verify: false`, append: `Self-check before you report: run the targeted tests for the files you changed and walk every DoD line; no verifier runs immediately after this item; final verification follows the selected cadence.`
   **Project TDD (`quality.tdd`, AGR-076):** read `bash "$SKILL_DIR"/scripts/mb-profile.sh quality --json --mb=<bank>` once per run and append the TDD line for `.quality.tdd` and the run's tier from `references/work-reference.md` § Project quality settings (`on`, and `small+` above the small tier, append nothing).

   **Do NOT edit DoD checkboxes** (`⬜`/`[ ]` → `✅`/`[x]`); the loop flips them deterministically via `mb-work-checkbox.sh` only after the selected completion gates — append this line verbatim to the dispatched prompt so the implementer never self-marks DoD items done.

   ```
   Task(
     description="mb-work item <N>: <heading>",
     subagent_type="<json.agent>",
      prompt="Skill path: <SKILL_DIR>\nPlan: <plan path>\nStage: <heading>\nBaseline ref: <state baseline_ref>\n\n<full item body>\n\nDo NOT edit DoD checkboxes (⬜/[ ] → ✅/[x]); the loop flips them deterministically via mb-work-checkbox.sh only after the selected completion gates.\n\nLinked context: <if any>",
      model="<json.model>",
   )
   ```

   ### 5b. Protected-path check (after every implement/fix dispatch)

   After an implement/fix Task returns, gather the list of files it touched. Run `bash "$SKILL_DIR"/scripts/mb-work-protected-check.sh <files...> --mb <bank>`:

   - Exit 0 → proceed.
   - Exit 1 → if `--allow-protected` was passed, log a warning and continue; otherwise **halt** the loop and report which file violated which glob.

   ### 5b1. Eval and contract evidence (independent of verifier cadence)

   After an eval-red: `eval-green` before any verifier; closed contract task: `mb-contract-gate.sh verify` — `references/work-loop-reference.md` § 5b1.

   ### 5c. Verify step (only if workflow includes `verify` and the item has `verify: true`)

   Share command, scope, revision plus working diff, environment and outcome from the implementer. Reuse an identical passing check only when its inputs are unchanged and the gate accepts prior evidence. Rerun affected checks after edits or uncertainty. Keep every required independent pass, project check, red/green, QA, review, judge and final suite. Do not add a full suite per item by default.

   Cadence `plan`/`run`: the one verify item omits `--files` (whole baseline diff) and drops `Verify only item <N>` (`run` lists every plan as a `Source file:` line). Cadence `off`: once per run, `mb-work-progress-append.sh --text "verification skipped (cadence=off)"`.

   Then dispatch the plan-verifier before code review when both are present. The verifier catches missing tests, incomplete DoD, broken traceability, and architecture drift before reviewer cycles are spent.

   **Build the diff first — not a bare `git diff`.** Scope it to this run's own baseline and the item's touched files with `mb-work-diff.sh --run-id … --files …`:

   ```bash
   bash "$SKILL_DIR"/scripts/mb-work-diff.sh --run-id "$RUN_ID" --files "<item's touched files>" --mb <bank>
   ```

   The file list is the item's `Files:` ∩ files changed since baseline (`mb-work-diff.sh --run-id "$RUN_ID" --name-only --mb <bank>`); hand it to the verifier as `Item files:`. No `Files:` line → omit `--files` (the whole baseline diff) and the `Item files:` line — `references/work-loop-reference.md` § 5c. Verifier diff scope.

   ```
   Task(
     description="mb-work verify item <N>",
     subagent_type="plan-verifier",
     model="<json.step_models.verifier>",
     prompt="Source file: <plan or spec path>\nSource kind: <plan|spec>\nBank path: <absolute bank>\nSkill path: <SKILL_DIR>\nVerify only item <N> — <heading>\nBaseline ref: <state baseline_ref>\nItem files: <the --files list, comma-separated>\nFinal item: <yes|no>\nSpec: <json.spec_path|none>\nPlan wrapper: <json.plan_path|none>\nQA cases: <bank>/qa/test_cases/<wrapper topic, else json.source_topic>/|none\nQA report: <newest <bank>/qa/runs/$RUN_ID-qa<n>/report.md|none>\nDiff:\n<output of mb-work-diff.sh above>"
   )
   ```

   `<state baseline_ref>` is `baseline_ref` from `mb-work-state.sh status ${RUN_ID:+--run-id "$RUN_ID"} --mb <bank>`. `Final item: yes` only when the item has `final_verify: true`: the one plan-end pass, reusing recorded test results (AGR-134).
   - **Verdict PASS** → continue.
   - **`NOTHING TO VERIFY`** (no REQ, DoD item or case in the source) halts the item.
   - **Verdict FAIL** → record `mb-work-state.sh step verify_fail` and run the ADaPT check (5c1). Below `adapt.verify_fail_cycles` re-dispatch the implementer with the findings and verify again; at the threshold the fork opens; with ADaPT off or no fork, **halt** the loop. Under `plan`/`run` cadence the fail counts on each item the findings name (`references/adapt.md`). Surface findings. Do not spend reviewer cycles on a verifier-failing item unless the selected workflow explicitly omits `verify`.

   ### 5c1. ADaPT fork (only when step 1's `adapt.enabled`; `--no-adapt` = today's halt)

   `references/work-loop-reference.md` § 5c1.

   ### 5c2. QA (only when step 1 JSON has `qa` and the item has `qa: true`)

   `references/work-loop-reference.md` § 5c2.

   ### 5d. Review step (only if workflow includes `review`)

   Payload, reviewer resolution, ensemble, cross-model preflight, parsing, severity gate — `references/work-loop-reference.md` § 5d.

   ### 5e. Judge step (only if workflow includes `judge`)

   `references/work-loop-reference.md` § 5e.

   ### 5f. Fix-cycle (only if workflow includes `fix`)

   Bounded by `mb-work-state.sh cycle` (exit 3 = a hard stop) — `references/work-loop-reference.md` § 5f.

   ### 5g. Item done

   Only after all steps in the selected workflow have passed for this item — for governed workflows, `GO` or `GO_WITH_BACKLOG` from judge is required, and backlog items must be registered before marking done — close it in one call (never hand-edit the checkboxes yourself):

   ```bash
   bash "$SKILL_DIR"/scripts/mb-work-state.sh close <item_no> --files "<the item's touched files>" [--allow-protected] --mb <bank>
   ```

   `close` reads the run id and source from the run state (`--run-id "$RUN_ID"` when several runs are open) and runs the protected-path check, `mb-work-state.sh done`, `mb-work-checkbox.sh flip` and the graph catch-up. Exit 1 (protected path, refused flip), 5 (declared Eval without red→green) or 6 (open ADaPT sub-items) leaves the item open — never route around it. Without a `judge` step (`medium`) close once `verify` passes, or after implement when `verify: false`. Details: `references/work-loop-reference.md` § 5g.

   - Without `--auto` or existing whole-plan authorization: confirm before moving to the next item.
   - With `--auto`: continue to the next item unless one of the hard stops (below) fired.

6. **End-of-run summary.** When all requested items are processed, summarise: workflow used, items attempted, items PASS / WARN / FAIL, files touched, total budget spent, verifier verdicts, review cycles used; with QA on: QA runs, QA cycles used, bugs opened/fixed/left open by severity, and the `qa/runs/<id>/report.md` paths. From available dispatch results include elapsed time, dispatch counts by role, repeated checks and the main bottleneck. Omit unobserved metrics. For an OpenSpec change target, also run `bash "$SKILL_DIR"/scripts/mb-openspec.sh export <topic> --mb <bank>` (dry-run diff only) and show it; ask the user before any `export <topic> --mb <bank> --write`. Run `bash "$SKILL_DIR"/scripts/mb-work-budget.sh clear ${RUN_ID:+--run-id "$RUN_ID"} --mb <bank>` and `bash "$SKILL_DIR"/scripts/mb-work-state.sh clear ${RUN_ID:+--run-id "$RUN_ID"} --mb <bank>` to remove the budget and loop-state — the same run-id threading as `done`/`flip`, so a parallel run clears its own slot rather than the singleton.

## Concurrent core-file writes

`progress.md` appends go through `mb-work-progress-append.sh`; DoD bullets are flipped only by `mb-work-checkbox.sh flip` (inside `close`) — `references/work-loop-reference.md` § Concurrent core-file writes.

## Resume after interruption

`.work-state.json` is the durable source of truth for "is this item actually done", surviving compaction and abort — checkbox appearance in the plan/spec is not. Before resolving items on a fresh invocation (a new session picking the same target back up):

```bash
bash "$SKILL_DIR"/scripts/mb-work-state.sh status --mb <bank>
```

- Empty `{}` (no state, or state cleared by a prior clean end-of-run) — start fresh from step 3.
- `phase: "in-progress"` for the item currently at `item_no` — this item is **mid-flight**: do **not** treat it as done even if its DoD checkboxes look flipped in the source file. The loop flips checkboxes deterministically only after judge-GO (`mb-work-state.sh done`, wired in a later stage) — `phase` in `.work-state.json`, not checkbox appearance, is the source of truth. Resume by re-entering the loop for that item at the next unresolved step (inspect `steps[]`), or, if in doubt, safely restart from `implement` for that item.
- `phase: "done"` — the item completed cleanly; proceed to the next pending item.

Live parallel runs: `mb-work-state.sh status --all` — `references/work-loop-reference.md` § Parallel runs from one session.

## Hard stops for `--auto`

The autopilot continues without per-item prompts **except** when:

| Trigger | Surfaced via | Halt? |
|---------|--------------|-------|
| `max_cycles` reached (cycle-exhausted) | `mb-work-state.sh cycle` exit 3 at step 5f + `on_max_cycles` handling | yes |
| QA environment failure or QA cycles spent | step 5c2 (`qa.prepare` non-zero, any scenario BLOCKED or SKIP, `qa-cycle` exit 3) | yes |
| `plan-verifier` returns FAIL | step 5c | yes |
| `Write` / `Edit` attempt at a `protected_paths` glob without `--allow-protected` | step 5b (`mb-work-protected-check.sh`) | yes |
| `--budget` exhausted | `mb-work-budget.sh check` exit 2 after Task | yes |
| `sprint_context_guard.hard_stop_tokens` reached (190k default) | manual observation; halt and ask user to compact | yes |
| `cross-model review SKIPPED` under `--auto` (`mb-work-codex-preflight.sh` reports `available:false`, or the reviewer parses as `verdict:"SKIPPED"`) | step 5d preamble | yes — a skipped cross-model gate requires explicit user confirmation before the loop proceeds, even under `--auto` |
| Claim refused (exit 4) — `mb-work-state.sh init --run-id` under `MB_WORK_PARALLEL` finds a conflicting live claim | step 4 (`mb-work-state.sh init`) | yes — stop this run and pick a different pending item/source, or use `--takeover` for the same abandoned item only |
| Active FREEZE on the cross-session board (`<bank>/COORDINATION.md` — the resolved bank, local **or** registered-global **or** legacy; never a hardcoded `.memory-bank/`) covers files of the current item, or an unACKed HANDOVER targets its scope | `mb-coord.sh active` at item start (board checkpoint; full protocol: `references/coordination.md`) | yes — wait for the lifting entry or escalate on the board |
