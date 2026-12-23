---
type: feature
topic: epics
status: queued
depends_on: [2026-12-20_feature_agent-economy.md, 2026-12-20_feature_rule-enforcement.md]
parallel_safe: false
linked_specs: []
qa: off — no QA target
created: 2026-12-20
---
# Plan: feature — epics

**Baseline commit:** 8c3de0816ff7b49fbbe70ab5a889c1c52fefcf88

## Context

**Problem:** to start a large piece of work the owner writes a brief, goes through an interview and then gets every spec and plan in full before the first line of code. These are long, cost tokens, and go stale as the code changes. `/mb drive` asks for the same: a finished plan under every criterion before it starts.

**Expected result:** one discussion gives one short epic. Only the next slice is detailed, from the code as it is by then. The run goes on without the owner, who is asked only by exception.

**The owner's path:** `/mb brief` → `/mb epic` (asks what the brief leaves open) → `/mb drive <epic>`. `/mb goal` stays for goals without an epic.

**What exists and is reused:** the "Umbrella + JIT" option of `/mb sdd` (offered only when a spec overflows), decisions inherited by slice interviews, roadmap groups, the drive loop with its stops, QA and evidence checks, and the plan and spec budget (agent-economy, Stage 1).

**Boundaries:** gates are not weakened: every slice passes the checks of its tier. No second orchestrator: an epic is an input of `/mb drive`. An epic is worth it from about three slices; below that `/mb plan` stays the way.

## Stages

<!-- mb-stage:1 -->
### Stage 1: One short document for the whole epic

**Files:** `commands/epic.md`, `commands/mb.md`, `scripts/mb_epic.py`, `templates/epic.md`, `scripts/mb_plan_budget.py`, `tests/pytest/test_epic.py`

**DoD:**
- [ ] `/mb epic <topic>` writes `epics/<topic>.md`: goal, non-goals, decisions, acceptance criteria and a slice table (name, intent, dependencies, critical or not).
- [ ] It starts from an existing brief or context and asks only what they leave open; it writes no spec and no plan.
- [ ] `mb_epic.py check` refuses a criterion without a check command, a dependency cycle, a slice that serves no criterion, and an epic over 10 slices or 10 KB.
- [ ] The roadmap shows the epic as one group with the state of each slice.
<!-- /mb-stage:1 -->

<!-- mb-stage:2 -->
### Stage 2: Only the next slice is detailed

**Blocked-by:** 1
**Files:** `commands/epic.md`, `scripts/mb_epic.py`, `commands/plan.md`, `commands/sdd.md`, `tests/pytest/test_epic.py`

**DoD:**
- [ ] `mb_epic.py next` prints every slice whose dependencies are closed and that has no plan yet; slices without shared dependencies can run in parallel.
- [ ] The slice becomes a plan, or a compact spec when it is large or critical, within the budget of AGR-173 and with the epic's decisions inherited.
- [ ] It is written from the current code, and names what earlier slices changed compared with the epic's draft.
- [ ] What the epic does not settle is recorded as an assumption with its reason; settled decisions are not asked again.
- [ ] A closed slice updates the epic; a slice that turns out too big is split there, without touching the criteria.
<!-- /mb-stage:2 -->

<!-- mb-stage:3 -->
### Stage 3: Drive runs the epic and stops only by exception

**Blocked-by:** 2
**Files:** `commands/drive.md`, `scripts/mb-drive.sh`, `scripts/mb_drive_decide.py`, `scripts/mb-goal-validate.sh`, `scripts/mb_epic.py`, `references/claude/work.md`, `tests/pytest/test_drive_epic.py`

**DoD:**
- [ ] `/mb drive <epic>` generates the goal file from the epic and starts after one approval; slices without a plan do not block the start.
- [ ] The loop gets an action for detailing the next slice, and `/mb work` or `/mb team` then runs it on every host that has `/mb drive`.
- [ ] It stops for the owner only on a conflict with an epic decision, a changed criterion, money, security or user data, or a failure after escalation.
- [ ] After each slice the criteria it serves are checked, and all of them at the end; a criterion that turns red again reopens the work.
- [ ] One short report comes after each slice: what was closed, assumptions made, what is next; `--step` waits there for the owner.
<!-- /mb-stage:3 -->

## Gate

`/mb verify` passes when a fixture epic of three slices goes from one approval to green criteria with each plan written after the previous slice closed, and a planted conflict with a decision stops the run.
