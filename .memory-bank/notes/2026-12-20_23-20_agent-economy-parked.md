---
type: note
tags: [agent-economy, parked, resume]
created: 2026-12-20
---
# Agent economy: parked on 2026-12-20, how to resume

The owner paused this work: the full test run slowed down other work on the machine and cost tokens. Do not start tests, agents or tracks until the owner says to continue.

## State

- Plans: `agent-economy` 1/5 (Stage 2 closed), `rule-enforcement` 1/5 (Stage 5 closed), `review-policy` 0/4, `epics` 0/3, `memory-benchmark` 0/4 (paid, needs approval), `agent-economy-hosts` 0/8 (parked earlier).
- AGR-183 and AGR-184 code is written, reviewed on Opus and accepted. **Nothing is committed**: it lives only in the working tree on `main`, mixed with foreign edits.
- The last fixes (AGR-184) were accepted on the diff and targeted tests, without another review round.
- `pipeline.yaml` has the implementer ladder of AGR-189 (DeepSeek via Pi `opencode-go` x2, Sonnet high x2, Opus medium). The config validates; no live `/mb team` or `/mb work` Workflow run was made. Climbing is manual: `mb-team.sh tier escalate <ID> --reason R`, then `workflow-args --tracks <ID> --start fix`.
- The saving in tokens and money is not measured.

## Full suite: stopped before the end, not a green run

- node: rc=0.
- bats: 3583 of 4378 ok when stopped; 1 failed: `test_mb_rules_cli.bats` "list: numbered by group", caused by the foreign edit of `rules/key-rules.json`.
- pytest: stopped at 95%, about 40 failures in one block near 94-95%. Their names were not printed, the cause is unknown. Files were edited during the run, so some may be false.
- perf, hooks and e2e bats: not started.
- Known before: `test_doc_counts` fails on the foreign `scripts/mb_evidence_merge.py` (no doc row).

## Next steps, in this order

1. Find the pytest failures cheaply: run pytest with `-rf -v` and few workers (2, under `nice`) when the machine is free, so that names are printed at once. Set `MB_PI_SDK_ROOT`, `PI_SDK_ROOT`, `PI_PACKAGE_ROOT` (script below). Fix the real ones, then the rest of bats, perf, hooks, e2e.
2. Commit only our files (list below), check the commit in a clean scratch worktree. No push without the owner's word.
3. Update `~/.claude` with `install.sh` and a backup. `~/.claude/skills/skill-memory-bank` is a symlink to this tree, so foreign uncommitted edits would be copied too. I-319: the installer may refuse because of a separately installed OpenCode.
   The nine installed implementer agents still carry `maxTurns: 150`; the repository default is 100.
4. `agent-economy` Stage 1 (size budget for plans and specs) as `/mb team` track(s) with `--tier deepseek`; final review on Opus. Compare tokens, cost and time with the Sonnet and Opus implementers.
5. Then epics, review-policy (Stage 4 makes the ladder a setting), the other stages.

## Commit list

Regenerate before the commit: `git status --porcelain=v1 -uall | cut -c4- | grep -v -F -f <foreign patterns>`.

Two files need a partial commit: `docs/pipeline-yaml.md` (everything except the merge_gate hunk near line 32) and `CLAUDE.md` (only the agreements block; the `mb-stamp` hunk is foreign).

Foreign patterns, stay uncommitted:

```text
.memory-bank/COORDINATION.md
.memory-bank/RULES.md
.memory-bank/codebase/
.memory-bank/experiments/EXP-skill-effect.md
.memory-bank/index.json
.memory-bank/.last-compact
.memory-bank/.locks/
.memory-bank/archive/
.memory-bank/notes/2026-12-16_
.pi/
CLAUDE.md
docs/pipeline-yaml.md
commands/pr.md
hooks/lib/git_commands.py
hooks/mb-publish-gate.sh
rules/
scripts/mb-config.sh
scripts/mb-evidence.py
scripts/mb_evidence_store.py
scripts/mb_evidence_merge.py
tests/pytest/test_hook_git_commands.py
tests/pytest/test_key_rules_catalog.py
tests/pytest/test_mb_merge_gate.py
tests/pytest/test_skill_benchmark
tools/skill_benchmark/
```

Ours, plus this note:

```text
.memory-bank/.mb-config
.memory-bank/agreements.md
.memory-bank/backlog.md
.memory-bank/checklist.md
.memory-bank/pipeline.yaml
.memory-bank/progress.md
.memory-bank/roadmap.md
.memory-bank/status.md
adapters/opencode_work.py
adapters/pi_native_work.mjs
agents/mb-analyst.md
agents/mb-android.md
agents/mb-backend.md
agents/mb-debugger.md
agents/mb-developer.md
agents/mb-devops.md
agents/mb-frontend.md
agents/mb-ios.md
agents/mb-qa.md
commands/config.md
commands/drive.md
commands/mb.md
commands/rules.md
commands/team.md
commands/work.md
docs/mb-team.md
docs/mb-work.md
install.sh
memory_bank_skill/key_rules_edit.py
memory_bank_skill/quality.py
memory_bank_skill/rules_profile.py
references/adapt.md
references/claude/work.md
references/effort-tiers.md
references/mb/doctor.md
references/mb/work.md
references/pipeline.default.yaml
references/rules-profile.schema.md
references/scripts.md
references/work-loop-reference.md
references/work-reference.md
scripts/mb-agent-render.py
scripts/mb-pipeline.sh
scripts/mb-rules.sh
scripts/mb-work-state-eval.sh
scripts/mb-workflow.sh
scripts/mb_team_pipeline.py
scripts/mb_team_tracks.py
scripts/mb_team_workflow.py
scripts/mb_work_adapt.py
scripts/mb_work_args.py
scripts/mb_work_models.py
scripts/mb_work_stages.py
scripts/mb_work_workflow.py
tests/bats/fixtures/qa-golden/workflow.json
tests/bats/test_install_upgrade_safe.bats
tests/bats/test_mb_config_hosts.bats
tests/bats/test_mb_work_adapt_lite.bats
tests/bats/test_mb_workflow_lenses.bats
tests/bats/test_work_eval_first.bats
tests/pytest/test_adapt_lite_rules.py
tests/pytest/test_mb_team_orchestration.py
tests/pytest/test_mb_team_pipeline.py
tests/pytest/test_mb_team_track_tiers.py
tests/pytest/test_mb_team_workflow_script.py
tests/pytest/test_mb_work_adapt.py
tests/pytest/test_mb_work_workflow.py
tests/pytest/test_pi_native_work.py
tests/pytest/test_work_cost_tiers.py
tests/pytest/test_work_md_default_path.py
workflows/mb-team-track.js
workflows/mb-work.js
.memory-bank/plans/2026-12-20_feature_agent-economy-hosts.md
.memory-bank/plans/2026-12-20_feature_agent-economy.md
.memory-bank/plans/2026-12-20_feature_epics.md
.memory-bank/plans/2026-12-20_feature_memory-benchmark.md
.memory-bank/plans/2026-12-20_feature_review-policy.md
.memory-bank/plans/2026-12-20_feature_rule-enforcement.md
scripts/mb_agent_turns.py
scripts/mb_pipeline_adopt.py
tests/pytest/test_agent_turns.py
tests/pytest/test_config_adopt_defaults.py
tests/pytest/test_role_models.py
tests/pytest/test_work_step_mode.py
```

## Full-suite script used

```bash
#!/usr/bin/env bash
# Full suite as CI runs it (.github/ci-run.sh), in two streams of 5 workers each.
set -u
cd ~/Apps/skill-memory-bank || exit 2
S=/private/tmp/claude-502/s/210182647276/scratchpad/full
P=$HOME/.nvm/versions/node/v22.20.0/lib/node_modules/@earendil-works/pi-coding-agent
export MB_PI_SDK_ROOT=$P PI_SDK_ROOT=$P PI_PACKAGE_ROOT=$P PYTEST_XDIST_AUTO_NUM_WORKERS=5
( .github/ci-run.sh pytest 1 1 > $S/pytest.log 2>&1; echo "rc=$?" >> $S/pytest.log ) &
( .github/ci-run.sh node > $S/node.log 2>&1; echo "rc=$?" >> $S/node.log
  bats --timing --jobs 5 --filter-tags '!perf' tests/bats/*.bats > $S/bats.log 2>&1; echo "rc=$?" >> $S/bats.log
  bats --timing --filter-tags perf tests/bats/ > $S/perf.log 2>&1; echo "rc=$?" >> $S/perf.log
  bats --timing --jobs 5 hooks/tests/*.bats > $S/hooks.log 2>&1; echo "rc=$?" >> $S/hooks.log
  bats --timing --jobs 5 tests/e2e/*.bats > $S/e2e.log 2>&1; echo "rc=$?" >> $S/e2e.log ) &
wait
for f in pytest node bats perf hooks e2e; do echo "== $f: $(tail -1 $S/$f.log)"; grep -E "^(FAILED|ERROR) |^not ok " $S/$f.log | head -40; grep -E "passed|failed" $S/$f.log | tail -1; done
```
