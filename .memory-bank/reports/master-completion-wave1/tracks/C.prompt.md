# Track C — mb-team review until clean

Brief (binding, read it first): ~/Apps/skill-memory-bank/.memory-bank/reports/master-completion-wave1/brief.md
Role: mb-developer · model opus · size large · Skill path: ~/Apps/skill-memory-bank
Working tree: ~/Apps/skill-memory-bank · Bank: ~/Apps/skill-memory-bank/.memory-bank

<!-- mb-stage:1 -->
## Task
Execute master-completion Stage 11 (plan plans/2026-11-18_feature_master-completion.md). Read .memory-bank/reports/mb-team/review.md and fix-verify.md. Fix the open findings m1, m2, m3, m4, m6, m7 that are real defects (blocker/major/medium) with a test each; for each you judge minor, put a one-line backlog text with the reason in your report (the orchestrator files it). The governed lens review of this track is the clean-review gate.

**Role:** developer
**Files:** `~/Apps/skill-memory-bank/scripts/mb_team_*.py`, `~/Apps/skill-memory-bank/scripts/mb-team.sh`, `~/Apps/skill-memory-bank/scripts/mb-team-checkpoint.sh`, `~/Apps/skill-memory-bank/scripts/mb-lock.sh`, `~/Apps/skill-memory-bank/scripts/mb_lock_*.py`, `~/Apps/skill-memory-bank/scripts/mb_vcs.sh`, `~/Apps/skill-memory-bank/commands/team.md`, `~/Apps/skill-memory-bank/.memory-bank/specs/mb-team/design.md`, `~/Apps/skill-memory-bank/tests/bats/lib/team_fixture.bash`, `~/Apps/skill-memory-bank/tests/bats/test_mb_team_checkpoint.bats`, `~/Apps/skill-memory-bank/tests/bats/test_mb_team_cli.bats`, `~/Apps/skill-memory-bank/tests/bats/test_mb_team_commit.bats`, `~/Apps/skill-memory-bank/tests/bats/test_mb_team_hardening.bats`, `~/Apps/skill-memory-bank/tests/bats/test_mb_team_review.bats`, `~/Apps/skill-memory-bank/tests/bats/test_mb_lock_corruption.bats`, `~/Apps/skill-memory-bank/tests/bats/test_mb_lock_helper.bats`, `~/Apps/skill-memory-bank/tests/bats/test_mb_lock_r4_safety.bats`, `~/Apps/skill-memory-bank/tests/bats/test_mb_lock_resource.bats`, `~/Apps/skill-memory-bank/tests/bats/test_mb_lock_ttl_reclaim.bats`, `~/Apps/skill-memory-bank/tests/pytest/test_mb_lock_queue.py`, `~/Apps/skill-memory-bank/tests/pytest/test_mb_team_command.py`, `~/Apps/skill-memory-bank/tests/pytest/test_mb_team_config.py`, `~/Apps/skill-memory-bank/tests/pytest/test_mb_team_gate.py`, `~/Apps/skill-memory-bank/tests/pytest/test_mb_team_next.py`, `~/Apps/skill-memory-bank/tests/pytest/test_mb_team_pipeline.py`, `~/Apps/skill-memory-bank/tests/pytest/test_mb_team_render.py`, `~/Apps/skill-memory-bank/tests/pytest/test_mb_team_scenarios.py`, `~/Apps/skill-memory-bank/tests/pytest/test_mb_team_shared.py`, `~/Apps/skill-memory-bank/tests/pytest/test_mb_team_state.py`, `~/Apps/skill-memory-bank/tests/pytest/test_mb_team_work_tracks.py`
**Depends on:** —

**DoD:**
- [ ] Every open finding from reports/mb-team/fix-verify.md:198-205 is either fixed with a test or listed in the report as minor with a reason
- [ ] Team bats (test_mb_team_*.bats, test_mb_lock_*.bats) and pytest (test_mb_team_*.py, test_mb_lock_queue.py) green
- [ ] Lens review of the track ends with 0 blocker, 0 major, 0 medium
<!-- /mb-stage:1 -->

## Pipeline (resolved — do not change it)
- This track runs through /mb work on ~/Apps/skill-memory-bank/.memory-bank/plans/2026-11-18_feature_master-completion.md, driven by the orchestrator: you are dispatched per stage, and the verifier and review gates run inside that loop.
- TDD is required: failing test first; paste the command and output before and after into the report.

## Report and reply
Write ~/Apps/skill-memory-bank/.memory-bank/reports/master-completion-wave1/C.md (format in the brief). Post STATUS on the board when you
start and finish. Reply with the STATUS line, five lines of summary and the report path. Do not commit; do not
message other tracks.
