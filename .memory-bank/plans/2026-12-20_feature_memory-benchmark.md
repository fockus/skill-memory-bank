---
type: feature
topic: memory-benchmark
status: queued
depends_on: []
parallel_safe: false
linked_specs: []
qa: off — no QA target
created: 2026-12-20
---
# Plan: feature — memory-benchmark

**Baseline commit:** 8c3de0816ff7b49fbbe70ab5a889c1c52fefcf88

## Context

**Question:** does a coding agent solve tasks better with Memory Bank than without it, and what does that cost? One model on one client cannot answer it, so the same tasks run on five combinations with two arms, `none` and `bank`:

| Client | Model |
|---|---|
| Claude Code | Sonnet 5.5 |
| Codex | Sol |
| Pi | Sol |
| Pi | DeepSeek V4.1 Flash |
| OpenCode | DeepSeek V4.1 Flash |

Two pairs share a model (Codex and Pi on Sol, Pi and OpenCode on DeepSeek), so the effect of the client can be told from the effect of the model.

**Model study:** [rhiever/superpowers-benchmark](https://github.com/rhiever/superpowers-benchmark) (Randal Olson; Codex with GPT models, 432 runs): Superpowers solved 49.1% against 51.4% without it, at about 2.9 times the median cost. Our harness already ports 30 of its 42 tasks, of which 18 run on this host ([EXP-skill-effect](../experiments/EXP-skill-effect.md)).

**What the earlier runs do and do not show:**
- The graded pilot (3 tasks, DeepSeek through Pi): `none` 0/3, the skill 3/3. Suggestive, not conclusive.
- The stopped `full2` run (AGR-155) was never graded: all 26 rows have `exit: null`, no graded file exists and the patches are gone. "0 solved" there is the default value of an ungraded row, so it says nothing about DeepSeek.
- The agent ran without the project's toolchain and could not run a test, which hides what a bank with test evidence could add.
- Single issues in a fresh checkout never need memory, so they measure only the overhead and the rules.

**Order:** Stages 1 and 2 can start at any time. Stage 3 waits for Stages 1 to 4 of [agent-economy](2026-12-20_feature_agent-economy.md), so that the measured bank is the cheaper one; its Stage 5 then takes the numbers from here.

**Boundaries:** extra tier (spend, credentials). Credentials stay on the host behind the proxy (AGR-144). Nothing paid runs before the owner approves the estimate of Stage 3. `tools/skill_benchmark/` holds uncommitted edits of another session: settle them before Stage 1.

## Stages

<!-- mb-stage:1 -->
### Stage 1: The harness runs all five combinations

**Files:** `tools/skill_benchmark/run.py`, `tools/skill_benchmark/pilot/pilot.sh`, `tools/skill_benchmark/pilot/Dockerfile`, `tools/skill_benchmark/pilot/model_proxy.py`, `tools/skill_benchmark/pilot/grade.py`, `tests/pytest/test_skill_benchmark.py`

**DoD:**
- [ ] `run.py --backend` accepts `claude`, `pi`, `codex` and `opencode`; each passes a full stub run offline, with tokens, requests and time read from that client's own output.
- [ ] The agent works inside the task's own image and can run its tests; a probe proves it for every admitted task.
- [ ] Before a run, a probe shows that the `bank` arm loaded Memory Bank in that client and that the `none` arm holds no trace of it.
- [ ] `score` refuses ungraded rows and prints how many are missing; a test feeds it the `full2` shape (`exit: null`).
- [ ] No credential is visible in an agent container on any of the four clients (`isolation-check`).
<!-- /mb-stage:1 -->

<!-- mb-stage:2 -->
### Stage 2: Two task sets: single issues and chains that need memory

**Blocked-by:** 1
**Files:** `tools/skill_benchmark/tasks.json`, `tools/skill_benchmark/port_tasks.py`, `tools/skill_benchmark/chains/`, `tools/skill_benchmark/statements/`, `tests/pytest/test_benchmark_chains.py`

**DoD:**
- [ ] The 12 SWE-bench-Live tasks (Python, TypeScript, Go) are ported, and the issue set has at least 24 tasks whose empty patch scores 0 and reference patch scores 1.
- [ ] At least six chains of three fresh sessions in one repository exist; the third session needs a decision or finding of the first that the code does not show.
- [ ] Every chain has a hidden grader that accepts a known good result and rejects a result that ignores the early decision.
- [ ] Each chain states the fact it tests, and both arms get the same prompts; client-side memory features are off in both arms.
- [ ] The six cost scenarios of agent-economy (question, typo, small bugfix, small feature, close a task, dispatched stage) run in the same harness.
<!-- /mb-stage:2 -->

<!-- mb-stage:3 -->
### Stage 3: Pilot and an approved estimate

**Blocked-by:** 2
**Files:** `tools/skill_benchmark/run.py`, `.memory-bank/experiments/EXP-memory-benchmark.md`

**DoD:**
- [ ] `EXP-memory-benchmark.md` fixes the metrics, the pairing, the number of draws and the decision rule before the first paid call.
- [ ] With the owner's approval, the pilot runs three issues and one chain in both arms on all five combinations, and every row is graded.
- [ ] The report gives solve rate, tokens, time and failures per combination, and an estimate of the full run in money, plan limits and hours.
- [ ] A set that both arms solve completely or not at all on a combination is replaced before the full run.
<!-- /mb-stage:3 -->

<!-- mb-stage:4 -->
### Stage 4: Full run and the decision

**Blocked-by:** 3
**Files:** `tools/skill_benchmark/run.py`, `.memory-bank/experiments/EXP-memory-benchmark.md`, `README.md`

**DoD:**
- [ ] With the owner's approval of the estimate, both arms run on all five combinations; an interrupted run resumes without repeating graded rows.
- [ ] The report compares the arms task by task, per combination and pooled, with intervals: solve rate, weighted tokens, wall time, cost per solved task.
- [ ] Issues and chains are reported apart, and so is the AGR-169 ratio of `bank` to `none` per combination.
- [ ] One decision per combination is recorded: recommend, recommend for long work only, or what must change first.
- [ ] Raw rows and the commands that rebuild every table are kept; the README states the result with its limits, also when it is unfavourable.
<!-- /mb-stage:4 -->

## Gate

`/mb verify` passes when every reported number is rebuilt from graded rows, each combination has both arms on the same tasks, and no ungraded row counts as a failure.
