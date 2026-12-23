---
type: feature
topic: agent-economy
status: in_progress
depends_on: []
parallel_safe: false
linked_specs: []
qa: off — no QA target
created: 2026-12-20
---
# Plan: feature — agent-economy

**Baseline commit:** 8c3de0816ff7b49fbbe70ab5a889c1c52fefcf88

## Context

**Goal (AGR-169):** Work with Memory Bank costs at most about 20% more tokens than the same work without it, at the same result quality and control, with comparable speed. Proven on Claude Code first (AGR-171).

**Why it costs more today (session logs, 2026-12-20):** spend is requests times context per request. In this repository subagents are 51% of spend, and 93% of that is the implementer on Opus. In a field project subagents are 72%, with 472 implementer, 363 reviewer and 157 judge dispatches in 30 days, and the 11% of subagent runs longer than 60 requests take half of the subagent spend, and 19% of it is caches rebuilt whole after a shell command ran past the 5-minute cache lifetime; its `pipeline.yaml` still pins the heavy route that AGR-160 replaced. The main session carries a median of 237k to 337k tokens per request, and a quarter to a third of its spend goes to requests that touch bank data. That project's largest plans are 162 KB and 269 KB with 148 and 207 DoD items. The earlier rule "one plan, one stage" (AGR-140) is prose in `commands/plan.md`: no script checks it, and it says nothing about the number of DoD items or the volume of tests. Specs have a gate (`mb-estimate-check.sh`), but it limits planned effort (120k tokens a task, 1M a spec), not the text: specs here hold 4 to 10 tasks in 100 to 150 KB.

**What ml-setup saves on:** its native mode costs 4 to 10 times less than its runbook mode with the same rules and the same check outcomes, because it removes forced steps, not rules ([ml-setup](https://github.com/dsfox-idea/ml-setup), `native/README.md`). Carried here: the short route by default and one command to switch a project to it (Stage 2), no bank command for a question, and person-only commands out of the model's listing (Stage 3), a cost bench judged on repository facts (Stage 5), and its principle that a rule without a check is a wish (Stage 1). Its phase rules are already here, and the logs show no whole-file reads of `RULES.md` in 40 sessions, so no rules change is planned.

**Decisions:** a blocking plan budget (AGR-173); implementers on Sonnet at effort medium, escalation by signal up an ADaPT ladder, gates unchanged (AGR-175); lean context, one-command bookkeeping, a hook time budget and a required no-bank arm (AGR-174); free test order with one test run per stage and a tool-checked failure on the base code (AGR-177). Every lever keeps an off switch in the existing configuration (the rules profile, per user and per project; `pipeline.yaml`), which keeps it independently switchable (AGR-167) without a new flag framework.

**Boundaries:** Memory, recall, approval boundaries, verification, review and publication policies stay as they are (AGR-160/165/166). Shared instructions are not shortened (AGR-162). Other hosts, Hermes and the remaining experiments are parked in [agent-economy-hosts](2026-12-20_feature_agent-economy-hosts.md). Paid runs need a separate approval.

## Stages

<!-- mb-stage:1 -->
### Stage 1: A plan budget that a script enforces

**Files:** `scripts/mb_plan_budget.py`, `scripts/mb-plan-sync.sh`, `scripts/mb-work-plan.sh`, `scripts/mb-spec-validate.sh`, `commands/plan.md`, `commands/sdd.md`, `commands/rules.md`, `rules/RULES.md`, `rules/key-rules.json`, `memory_bank_skill/rules_profile.py`, `memory_bank_skill/key_rules_prompt.py`, `scripts/mb-rules.sh`, `tests/pytest/test_plan_budget.py`

**DoD:**
- [ ] `scripts/mb_plan_budget.py <plan|spec>` exits 1 and names each exceeded limit. Plan: 5 stages, 5 DoD items a stage, 200 characters an item, 12 KB. Spec: 12 tasks, 12 REQs, 30 KB.
- [ ] `mb-plan-sync.sh`, `mb-spec-validate.sh` and `mb-work-plan.sh` refuse an over-budget file; `/mb rules set plan_budget` (mode, numbers) works per user and per project, and install asks for it.
- [ ] A plan with `oversize: "<reason>"` in its frontmatter passes, and the plan report and `/mb work` print that reason.
- [ ] A plan or spec created before 2026-12-21 gets a warning instead of a refusal.
- [ ] `commands/plan.md`, `commands/sdd.md` and `rules/RULES.md` state the AGR-173 rules in at most ten lines each, and `/mb sdd` writes a compact spec unless the work is critical.
<!-- /mb-stage:1 -->

<!-- mb-stage:2 -->
### Stage 2: Cheaper implementers, escalation by signal and the short route

**Files:** `references/pipeline.default.yaml`, `references/adapt.md`, `references/claude/work.md`, `scripts/mb_work_models.py`, `scripts/mb_work_args.py`, `scripts/mb-pipeline.sh`, `scripts/mb_pipeline_adopt.py`, `workflows/mb-work.js`, `commands/work.md`, `commands/config.md`, `references/mb/doctor.md`, implementer `agents/mb-*.md`, `tests/pytest/test_role_models.py`, `tests/pytest/test_config_adopt_defaults.py`

**Notes:** the request limit is `maxTurns` in the implementer agent files, 100 by default and set by `adapt.max_turns` (the first value, 60, came from all subagents together; implementers have a median of 136 requests here and 30 in a field project; replaying 30 days of logs, 100 saves 20-28% here and 8-10% there and cuts 20% and 2% of the runs twice, 60 cuts 60% and 9% twice); at the limit `agent()` throws in the workflow script (probed on 2.1.353). Critical = an `extra` run. Amended by AGR-183 after the stage closed: `adapt.escalate_after` (default 2) sets how many failures come before Opus, so the first fix stays on Sonnet and a failed re-check gives one fix on Opus, then the owner decides.

**DoD:**
- [x] In the shipped `pipeline.default.yaml` implementers resolve to `sonnet` at effort `medium` and critical items start on `opus` at `medium`; reviewer, verifier and judge resolve as before.
- [x] The work workflow refuses to dispatch an implementer without a named model.
- [x] A failed recorded check, a BLOCKED status or the request limit escalates an item: Opus medium with the failure evidence, then Opus high splits it (ADaPT), then a stop for the owner.
- [x] A project `pipeline.yaml` that pins a model or a heavier route keeps it, and `/mb doctor` lists what is pinned above the tier defaults.
- [x] `/mb config adopt-defaults` shows that difference and applies it after confirmation, keeping a backup of the old file.
<!-- /mb-stage:2 -->

<!-- mb-stage:3 -->
### Stage 3: Leaner context

**Files:** `scripts/mb-context-slim.py`, `hooks/mb-context-slim-pre-agent.sh`, `hooks/mb-session-turn.sh`, `workflows/mb-work.js`, `commands/*.md`, `references/claude-md-template.md`, `tests/pytest/test_context_slim_default.py`, `tests/pytest/test_command_listing.py`

**DoD:**
- [ ] By default a dispatched role receives its own stage block, its DoD and the linked REQs; `work_mode=full` restores the whole-plan prompt.
- [ ] The orchestrator receives a role's verdict line and report path, not the report body.
- [ ] One notice names the handoff command when the main context passes 150k tokens or a prompt arrives after an hour's pause; usage is read from the transcript and nothing is cleared.
- [ ] Commands that only a person starts carry `disable-model-invocation: true`; a test lists them and checks that `/name` still resolves.
- [ ] For a question or a trivial edit the instructions call for no bank command at session start; the SessionStart console is the context.
<!-- /mb-stage:3 -->

<!-- mb-stage:4 -->
### Stage 4: One-command bookkeeping, fast hooks and no long waits

**Notes:** in Stage 2 a test list picked by file name took 35 minutes: 11 bats files, three of them whole installer suites. The selection must leave slow-tagged suites to the run before the PR.

**Files:** `scripts/mb_done.py`, `commands/done.md`, `workflows/mb-work.js`, `workflows/mb-team-track.js`, `agents/mb-engineering-core.md`, `rules/key-rules.json`, `rules/RULES.md`, `references/claude-md-template.md`, `CLAUDE.md`, `hooks/mb-session-turn.sh`, `hooks/mb-protected-paths-guard.sh`, `tests/pytest/test_scripted_upkeep.py`, `tests/pytest/test_hook_budgets.py`

**DoD:**
- [ ] `/mb done` writes checklist, progress, status, note and index through one command from one structured input; `done_mode=manager` restores the MB Manager path.
- [ ] On fixtures the files written by that command equal the MB Manager path except timestamps, and a failed step leaves the bank unchanged.
- [ ] `test_hook_budgets.py` holds `mb-protected-paths-guard.sh` under 300 ms and `mb-session-turn.sh` under 500 ms on fixture payloads.
- [ ] A subagent's shell command is limited to 4 minutes; the full suite runs once, before the PR, in a script step outside any model's context.
- [ ] `/mb work` and `/mb team` prompts ask for one selected test run per stage, in any order with the code, and a tool check that new tests fail on the base; test-first only if the project enables it.
<!-- /mb-stage:4 -->

<!-- mb-stage:5 -->
### Stage 5: Measure on Claude Code and decide

**Blocked-by:** 1, 2, 3, 4
**Files:** `scripts/mb_usage_split.py`, `tests/pytest/test_usage_split.py`, `tools/skill_benchmark/behavior/`, `tests/pytest/test_behavior_bench.py`, `.memory-bank/experiments/EXP-agent-economy.md`

**DoD:**
- [ ] `scripts/mb_usage_split.py <log dir> --since D --until D` reports spend by main session, role and model, requests, context per request, bank-data share and hook time; tests run on fixture logs.
- [ ] The six cost scenarios (question, typo, small bugfix, small feature, close a task, dispatched stage) have repository-fact checks and pass `--stub` offline.
- [ ] `EXP-agent-economy.md` takes the AGR-169 ratio from the approved runs of the [memory-benchmark](2026-12-20_feature_memory-benchmark.md) plan, all five client and model combinations.
- [ ] The usage split of this repository and one field project after the levers shipped is compared there with the 2026-12-20 baseline.
- [ ] One decision per lever is recorded: keep, revise or switch off.
<!-- /mb-stage:5 -->

## Gate

`/mb verify` passes when an over-budget fixture plan is refused on the shared path, implementers resolve to the cheaper default with the gates unchanged, and the ratio against `none` is reported. The target is 1.2 or lower; a higher ratio is a recorded result that keeps the goal open, not a pass.
