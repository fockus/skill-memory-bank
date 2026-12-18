---
type: refactor
topic: claude-native-workflow
status: in_progress
depends_on: []
parallel_safe: false
linked_specs: []
qa: off — no QA target
created: 2026-12-18
---
# Plan: refactor — claude-native-workflow

**Baseline commit:** 34d7e2e4eb10d0c3dac066ea4dd3ed72e8fe2550

## Context

**Goal:** fewer tokens and less wall time on Claude Code. Codex, Pi and OpenCode keep today's behaviour (AGR-159).

**Gap (296 `mb-team-track` runs, 2026-11-22 … 2026-12-07):** median 442k tokens, 42 min, 6 agents per run.
26% of tokens go to the executor, 43% to fixes and triage, 14% to the judge, 9% to review, 8% to the verifier.
28 of 60 judge NO_GO verdicts only repeat a red `commit-check`. A blocker or major is found in 97% / 90% / 85%
of review rounds 1 / 2 / 3: the loop does not converge.

**Decisions:** AGR-158 (subagents optional for standard work), AGR-159 (split by host), AGR-160 (delivery tracks).

**Limits:** tiers a project configures in `team.tiers` keep their behaviour. Other sessions have uncommitted edits
in this tree: never revert or stage them. No commit without the owner's word. `~/.claude/skills` links to this
repository, so every edit is live at once.

---

## Stages

<!-- mb-stage:1 -->
### Stage 1: Fewer gates in the team track Workflow

**Files:** workflows/mb-team-track.js, scripts/mb_team_workflow.py, references/pipeline.default.yaml, commands/team.md, tools/workflow_stats.py, tests/pytest/test_mb_team_workflow_script.py, tests/pytest/test_mb_team_workflow_args.py, tests/pytest/test_workflow_stats.py

**What to do (suggested route):**
- Tracks without a tier: verifier and first review run in parallel, then one combined fix and one re-check of the fix diff only.
- A red `commit-check` is NO_GO in code. The judge agent runs for `extra` and for tiers that name one.
- `tools/workflow_stats.py` prints the baseline table from the run records under `~/.claude/projects`.

**DoD (Definition of Done):**
- [x] scenario tests show for a `large` track: verifier and review overlap, at most one fix from them, one re-check on the fix diff, no judge agent
- [x] a red rules gate after the last fix gives NO_GO without a judge agent, and `team commit` still refuses a track without a recorded verdict
- [x] the existing tier tests pass unchanged
- [x] `tools/workflow_stats.py` reproduces the baseline numbers above and takes a start date for new runs
<!-- /mb-stage:1 -->

<!-- mb-stage:2 -->
### Stage 2: Evidence before a commit

**Files:** scripts/mb-evidence.py, hooks/mb-publish-gate.sh, references/hooks.md, tests/pytest/test_mb_evidence.py, tests/bats/test_proportional_full_suite_once.bats

**What to do (suggested route):**
- Reuse the `mb-evidence.py` records: `check commit` with `commit_gate=off|observe|block` in `<bank>/.mb-config`, default `observe`.

**DoD (Definition of Done):**
- [x] tests cover `off` (silent), `observe` (one line, commit allowed) and `block` (refused without a passing test record)
- [x] a failure of the hook itself never blocks a commit, and a project without a bank is not gated
<!-- /mb-stage:2 -->

<!-- mb-stage:3 -->
### Stage 3: `/mb work` through a Workflow on Claude Code

**Blocked-by:** 1, 2

**Files:** workflows/mb-work.js, scripts/mb_work_workflow.py, commands/work.md, references/work-hosts.md, references/effort-tiers.md, install.sh, uninstall.sh, tests/pytest/test_mb_work_workflow.py, tests/bats/test_mb_work_command_doc.bats

**What to do (suggested route):**
- Implement → verifier and review in parallel → one fix → re-check → decision in code; `extra` adds the review ensemble and the judge.
- Trivial to standard work stays in the main session.
- Today's `commands/work.md` loop moves to a reference the other hosts (and Claude with workflows disabled) follow.

**DoD (Definition of Done):**
- [x] the part of `commands/work.md` Claude Code follows is at most 8 KB; the other hosts' loop keeps its meaning and its tests pass
- [x] each finished item is recorded in the bank by `mb-work-state.sh close`, so a new session continues at the first open item
- [x] scenario tests cover large, extra, a blocked item, a red gate and an unresolved re-check
- [x] one real run reaches its end
<!-- /mb-stage:3 -->

<!-- mb-stage:4 -->
### Stage 4: Thin `/mb drive` loop and `/mb goal`

**Blocked-by:** 3

**Files:** commands/drive.md, commands/mb-goal.md, scripts/mb_drive_decide.py, scripts/mb_work_workflow.py, tests/bats/test_drive_command_contract.bats, tests/pytest/test_drive_autopilot_scenarios.py

**What to do (suggested route):**
- On Claude Code one action runs one Workflow, with several plans as lanes of it and no team to create.
- `goal.md` with `check:` stays the criterion; `/mb goal` prints one line that offers the built-in `/goal`.

**DoD (Definition of Done):**
- [x] several ready plans run through one Workflow launch on Claude Code; the other hosts keep `/mb team`
- [x] the drive scenario, stop and resume tests pass
<!-- /mb-stage:4 -->

<!-- mb-stage:5 -->
### Stage 5: Shorter instructions

**Blocked-by:** 3

**Files:** agents/plan-verifier.md, agents/mb-reviewer.md, SKILL.md, rules/RULES.md

**What to do (suggested route):**
- Prompt audit, first `plan-verifier` and `mb-reviewer`, then `SKILL.md`, `rules/RULES.md` and the other roles.
- Roles are shared by all hosts: output contracts and safety rules stay.

**DoD (Definition of Done):**
- [x] `agents/plan-verifier.md` and `agents/mb-reviewer.md` are each at least 40% smaller (baseline 21 559 and 21 443 bytes)
- [x] the contract tests that name the changed files pass
<!-- /mb-stage:5 -->

<!-- mb-stage:6 -->
### Stage 6: Hook latency

**Blocked-by:** 2

**Files:** tools/hook_latency.py, settings/hooks.json, hooks/, references/hooks.md

**What to do (suggested route):**
- Measure median and p90 of every Bash and Stop hook; merge only above 150 ms per Bash call.

**DoD (Definition of Done):**
- [x] median and p90 of each of the 6 Bash hooks and 6 Stop hooks are recorded in this plan
- [x] hooks are merged with their tests green, or the plan states that the threshold was not reached
<!-- /mb-stage:6 -->

---

## Evidence

- **Real run (stage 3):** `wf_9f631a90-336`, 2026-12-18, a throwaway repository with a 3-item plan: 8 agents, 98 s,
  238k tokens, `GO_WITH_BACKLOG`, 3/3 items closed in its bank; the review found one real bug, fixed and re-checked.
  A large run on a real project, and the comparison with the 296-run baseline, are still open.
- **Reviews of the whole change:** Codex gpt-5.6-sol (1 blocker, 14 major) and Claude Fable (5 major). Confirmed
  findings are fixed with tests. Not changed: a commit gate that accepts targeted tests (by design, AGR-134);
  trivial team tracks without a check (AGR-161); `git -C` with a space in the path (backlog, older than this plan).
- **Added by the owner during the work:** stages are configurable per size, `trivial` included (AGR-161);
  `SKILL.md` and `rules/RULES.md` are not shortened (AGR-162).
- **Last review round:** Fable's re-check confirmed all earlier findings as fixed and found two new majors made by the
  fixes (a partial `effort_tiers` replaced the project default; `commit-check --tests` ignored known-red). Both are fixed
  with tests and pass Fable's own probes; an independent confirmation is missing (its weekly limit ran out).
- **Tests of the final code:** 1950 pytest passed, 91 skipped; 765 bats passed; none failed. OpenCode and wheel tests
  are not in these numbers: they also fail on clean HEAD (I-320, I-322).
- **Hook latency (stage 6)**, hooks of this tree, 15 runs, load average about 8 on 10 cores, median / p90 in ms:
  - Bash: block-dangerous 100 / 107, mb-protected-paths-guard 63 / 65, mb-team-guard 50 / 52, mb-graph-nudge 18 / 20,
    mb-phase-context 41 / 45, mb-publish-gate 26 / 45; **all six together 104 / 116**.
  - Stop: mb-flow-closure-guard 39 / 41, mb-drive-resume-gate 50 / 52, mb-core-cap-guard 326 / 342, mb-team-guard 48 / 51,
    mb-session-turn 204 / 233, mb-freshness 116 / 120; all six together 344 / 349.
  - The threshold of 150 ms per Bash call is not reached, so no hooks are merged. Claude Code starts them in parallel:
    the slowest one sets the wait, and a merge would not shorten it.
- Stage 1: three assertions of `test_mb_team_track_tiers.py` about tracks without a tier were rewritten; the
  assertions about tiers are unchanged.

## Gate (plan success criterion)

Affected tests and lint of the changed files pass, and one independent review of the whole change ends without a
blocker or major finding.
