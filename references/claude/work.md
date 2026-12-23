---
description: "Executes Memory Bank workflow modes from pipeline.yaml — existing plan/spec execution by default, optional full-cycle requirements→plan→implementation→review flows. Use when the user says «реализуй», «продолжай», «следующий шаг», go by the plan."
allowed-tools: [Bash, Read, Edit, Write, Agent, Workflow]
---

# /mb work on Claude Code

`/mb work [target] [--tier T] [--workflow NAME] [--range A-B] [--resume] [--step] [--auto] [--budget TOK] [--qa] [--allow-protected] [--dry-run]`

Finish the pending items of a plan or spec. You resolve the target, pick the track, start it and report the result.
Other hosts use the loop in `commands/work.md`; so do you in the cases listed at the end.

```bash
SKILL_DIR="${MB_SKILLS_ROOT:-${SKILL_DIR:-$HOME/.claude/skills/memory-bank}}"
W="$SKILL_DIR/scripts/mb_work_workflow.py"
```

## Contents

- [1. Resolve](#1-resolve)
- [2. Run the `route` of the args](#2-run-the-route-of-the-args)
- [3. Report](#3-report)
- [When to use `commands/work.md` instead](#when-to-use-commandsworkmd-instead-follow-it-there-as-the-other-hosts-do)

## 1. Resolve

`bash "$SKILL_DIR"/scripts/mb-work-resolve.sh [target] --mb <bank>` prints the plan or spec. Exit 3 lists candidates for a
freeform target, exit 2 lists several active plans: pick the one the user meant, ask when it is unclear. Read the source,
and `bash "$SKILL_DIR"/scripts/mb-coord.sh active --mb <bank>` when the bank has a `COORDINATION.md`: a FREEZE over these
files stops the run.

Estimate the size (`references/effort-tiers.md`) and state it in one line; money, security, user data or reliability is
`extra` at any size. Then get the items and the stages:

```bash
python3 "$W" args --mb <bank> --target <path> --size <your estimate> [--tier T] [--workflow NAME] [--range A-B] [--resume] [--step | --auto] [--budget TOK] [--notes "…"] > <bank>/tmp/work-args.json
```

`--tier` and `--workflow` only when the user typed them. The stages come from the project's `pipeline.yaml`: a size it maps
in `effort_tiers`, or a default it chose itself, which your estimate does not replace. When the estimate is `extra` and the
chosen pipeline has no review, say so and offer `--tier extra`.

The plan runs to its end without asking between stages. `--step` (pass it to `args`; `--auto` cancels a `work_pause stage`
profile) gives `pause: stage`: the args hold one item; report it, wait for the user, and the next `/mb work` takes the next.
While `remaining` is above 0 that item is only closed with `close --unchecked`: no verifier, review, judge or QA. The run of
the last item (`remaining: 0`) does them once over the whole plan: `prior` holds the earlier items and their files.

Exit 4: an item is open in another run. `--resume` continues it, but only when that run is yours or was interrupted.
On `--dry-run` show the stages, lanes and waves and stop.

## 2. Run the `route` of the args

### `route: main` — you do it (small and standard work without a configured review)

For each item in wave order claim it, make the change, run the tests and the linter for what you changed, then close it
(`kind`, `source`, `topic`, `n` and `run_id` are in the args):

```bash
python3 "$W" begin --mb <bank> --kind <kind> --source <source> --topic <topic> --item <n> --run-id <run_id>
python3 "$W" close --mb <bank> --item <n> --run-id <run_id> --files a,b
```

`remaining` above 0: record the tests (`mb-evidence.py test` below), close with `--unchecked`, report and stop. With `prior` in
the lane, run the checks below over the files of `prior` too (`git diff <baseline>`, name them to the reviewer), then close
the last item with `settle` in place of `close`, `--files` = all of them: it repeats the gate and clears the record.

Dispatch a role agent only when a separate context pays off: a long search, or independent items that can run side by side.
After the last item record the tests, because the next reader has only your word otherwise, and get one independent look:

```bash
python3 "$SKILL_DIR"/scripts/mb-evidence.py test --changed-since <baseline of the args>
python3 "$SKILL_DIR"/scripts/mb-evidence.py review      # exit 4 = dispatch mb-reviewer with the printed prompt path
```

`configured: true` in the args: the project chose its stages, so run exactly those instead of the review: dispatch
`verifier.agent` when `verify` is true, nobody when it is false. Give the reviewer or
verifier the plan path and ask for every DoD line. Fix confirmed blockers and majors once and check that fix; what is still
open after that goes to the user.

### `route: workflow` — a Workflow does it (large, extra, or any size with a configured review or judge)

This command is the user's opt-in to the Workflow tool. Call it with `scriptPath: "$SKILL_DIR/workflows/mb-work.js"` and
`args` = the JSON from step 1, as a JSON value. It implements the waves (an item that returns BLOCKED or hits its turn limit (`adapt.max_turns`, default 100) is retried on its own model until
`adapt.escalate_after` (default 2) attempts failed, then once on the premium model, never on a weaker one, then split by `mb-architect`; an `extra` run starts every item there unless `roles.<role>.model` is stronger), runs the configured verifier and reviewers side by
side, fixes and re-checks up to `adapt.escalate_after` times, the last fix on the
premium model (`loop.max_cycles` is a ceiling: after NO_GO you decide), asks the judge when the pipeline has one, and takes the decision from the gate (protected
paths, rules, tests of the changed files, `team.checks`). Items close in the bank as they finish; the last one only after a green gate. You do not edit the same files while it runs.

Each plan comes back as `{decision, closed, open, blocking, backlog, files, runs}`:

A GO counts only when `python3 "$W" confirm --mb <bank> --run-id <each of runs>` exits 0: the bank, not an agent, says what is
closed; put the `note:` lines it prints into the report. Anything else is `BLOCKED`.

| Decision | What you do |
|---|---|
| `GO` | Report. With `qa: on` in the plan or `--qa`, run `/mb qa run` first (`commands/qa.md`) |
| `GO_WITH_BACKLOG` | The same, and show the minor points; record the ones worth keeping with `scripts/mb-idea.sh` |
| `NO_GO` | Read `blocking`. Clear and in scope: run step 1 again with `--resume --notes "<blocking>" --files <files>`, once. Otherwise ask the user |
| `BLOCKED` | Remove the cause it names or ask the user, then step 1 with `--resume --files <files>`, plus the files a stopped fix left out (the backlog names the gap). Open findings in `blocking` go into `--notes` |
| `CLOSED` | Step mode, `remaining` above 0: the item is closed, nothing is checked yet. Report it and wait; no QA |
| `BUDGET` | Tell the user what is closed and what is open |
| `STALE_SCRIPT` | The running copy is old: relaunch with `scriptPath` |

`--budget` counts output tokens of this turn. An `item N: an attempt stopped before it reported its files` line in
the backlog: compare `git status` with `files` and have a missed file checked. `note: no test ran` in the backlog means the change has no test evidence: say so.

**Interrupted run.** In the same session relaunch with `resumeFromRunId`. In a new one run `/mb work` again with `--resume`:
it starts at the first open item and checks the ones closed before it too.

## 3. Report

What is closed, what is open, the decision with its evidence (tests, gate output), the backlog, and what nobody checked.
Nothing is committed or pushed here; commits wait for the user.

## When to use `commands/work.md` instead (follow it there as the other hosts do)

- `args` exits 3: a contract task, no git tree, or a configured pipeline the Workflow cannot honour (the message names it);
- `--stages`, `--review`, `--judge`, `--fix`, `--verify`;
- Workflow is not available (disabled in settings, or an old version) and the route is `workflow`.
