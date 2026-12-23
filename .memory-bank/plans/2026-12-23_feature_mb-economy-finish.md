---
type: feature
topic: mb-economy-finish
status: in_progress
depends_on: []
parallel_safe: false
linked_specs: []
qa: off — no QA target
created: 2026-12-23
---
# Plan: feature — mb-economy-finish

**Baseline commit:** 58ef1841620253f84838b65cf635a4504e0b9462

## Context

**Paused by the owner on 2026-12-23, right after this plan was written (AGR-199). Start with Stage 1 on the owner's word.**

**Problem:** the hooks, the guards and the search are faster and are on `main`, but nobody has shown yet that Memory Bank saves tokens, and the full suite has not been green on this `main`.

**Expected result:** a green `main`, a measured before/after, and the few changes that the measurement supports. Other plans (`agent-economy`, `rule-enforcement`, `review-policy`) stay the source for their stages; this plan only sets the order.

**How to work:** worktree `~/Apps/mb-waves/HOOKS`, branch `fix/hook-costs`, then `merge --ff-only`: the working tree of `main` is live in other projects at once. `~/.claude/hooks` are copies and need a sync after each hook change. The full suite runs on GitHub, locally only affected tests. This repository is public (AGR-198): scan `git log -p origin/main..main` before a push.

---

## Stages

<!-- mb-stage:1 -->
### Stage 1: Green CI and the home-removal gap

**Files:** `hooks/block-dangerous.sh`, `tests/bats/test_hooks.bats`, and what the red tests name

**What to do (suggested route):**
- Read the CI run of `58ef184` (`gh run list --branch main --workflow test`). The nightly run was already red on 2026-12-22 and 23 for `c72e9eb`, which was green on the 21st: look for the date, the runner image or a flaky test first.
- `test_upgrade.bats`: 6 tests were red locally before this work.
- I-337: the guard misses a removal of the home directory with a quoted variable, `-fr` or split flags. The probe: `.memory-bank/tmp/log-measure/probe.py` (local, not in git).
- Another way around the three excuses → remove them (AGR-200). Known and accepted: a disguised `source` or GraphQL merge in `git_commands.py`; branch protection on GitHub is the real barrier, and it is the owner's to switch on.

**DoD (Definition of Done):**
- [ ] The `test` workflow is green on `main`, or each red test has a named cause and a backlog item.
- [ ] Every form of I-337 is refused, a plain cleanup of a folder still passes; `test_hooks.bats` covers both.

<!-- mb-stage:2 -->
### Stage 2: Measure 48 hours of real work

**Files:** `scripts/mb-cost-report.py` or a new small script, `.memory-bank/reports/`

**What to do (suggested route):**
- Any 48 h of normal work after 2026-12-25 will do. The scripts and the baseline of 2026-12-21..23 are in `.memory-bank/tmp/log-measure/` (`an.py`, `an.pkl`, `replay2.py`; local, not in git).
- Compare hook time, false refusals, tokens per request and by role, cache reads, compactions, and whether agents open topic pages.

**DoD (Definition of Done):**
- [ ] A report compares both periods and says for each change: keep, change or remove. It names no private project.
- [ ] The owner has seen it and decided on Stages 3, 5 and 6.

<!-- mb-stage:3 -->
### Stage 3: Three small fixes

**Files:** `scripts/mb-topic.py`, `hooks/mb-session-end.sh`, `hooks/mb-flow-closure-guard.sh`, `references/claude/work.md`, `commands/team.md`

**DoD (Definition of Done):**
- [ ] A topic page refreshed automatically reaches a commit (I-334).
- [ ] The Stop hook reminds only about its own session's work (`rule-enforcement`, Stage 3).
- [ ] The instructions say to start a new subagent with the report file instead of waking one whose cache is gone.

<!-- mb-stage:4 -->
### Stage 4: Privacy check before a push

**Files:** `hooks/mb-publish-gate.sh` or a CI step, `tests/bats/`

**DoD (Definition of Done):**
- [ ] A push of this repository is refused when an outgoing commit has a home path, a private contact or a name from a local, untracked list (I-335); the refusal names the commit and the file, not the private name.

<!-- mb-stage:5 -->
### Stage 5: Review by risk

**Files:** those of `review-policy`, Stages 1 and 2, and of `agent-economy`, Stage 1

**DoD (Definition of Done):**
- [ ] `review-policy` Stages 1 and 2 are closed: one reviewer for normal work, more for risky, a judge only on a dispute (AGR-185, AGR-186).
- [ ] The size budget of plans warns light and bounded models and stops strict ones (AGR-194).

<!-- mb-stage:6 -->
### Stage 6: A smaller bank

**Files:** `.memory-bank/agreements.md`, `.memory-bank/roadmap.md`, `.memory-bank/plans/`

**DoD (Definition of Done):**
- [ ] The owner has a list of agreements and plans to close, merge or keep; nothing is closed without their yes.
- [ ] The start context of a session is smaller than before, with both numbers in `progress.md`.

---

## Gate (plan success criterion)

CI is green on `main`, the report of Stage 2 exists, and every later stage is either closed or dropped by the owner because of it.
