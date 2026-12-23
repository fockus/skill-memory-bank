---
type: feature
topic: review-policy
status: queued
depends_on: []
parallel_safe: false
linked_specs: []
qa: off — no QA target
created: 2026-12-20
---
# Plan: feature — review-policy

**Baseline commit:** 8c3de0816ff7b49fbbe70ab5a889c1c52fefcf88

## Context

**Problem:** how much review a change gets is fixed by the workflow its size maps to: one reviewer for large work, five lenses and a judge for extra. The models, the lenses and the judge cannot follow the risk of the change, and review is configured in four places (`review_profile`, `review_ensemble`, `team.presets.*.review`, `team.tiers`).

**Decisions (AGR-185, AGR-186):**

| Level | When | Who reviews |
|---|---|---|
| normal | no risk marker | one model of another family than the author, one pass over logic, security, scalability and code quality |
| elevated | one risk marker, or over about 1500 changed code lines | Opus and the external model, one merged finding list |
| critical | `extra`, or several risk markers | three lenses split over two models; a code-quality lens by setting |

The judge is called on a dispute between models or when the fix rounds do not converge, and decides: done with a backlog, one more round, or an ADaPT split.

**Measured (a field project, 30 days):** judge 5.8%, review wrappers 3.5% and verifier 2.8% of subagent spend, implementers 76%; the external models spend Codex limits instead. So review costs mostly through the fix rounds it causes: merge findings before the fix, require proof, and keep the judge for disputes.

**Boundaries:** the fix rounds, `adapt.escalate_after` and the code-decided gate stay as shipped (AGR-183). The Claude Code Workflows come first (AGR-171); the script-driven loop of the other hosts gets the level and its reviewers from the shared resolver and keeps its judge step until the rest is carried over. Tiered `/mb team` tracks (`team.tiers`) keep their own roles.

## Stages

<!-- mb-stage:1 -->
### Stage 1: Review levels chosen by risk

**Files:** `references/pipeline.default.yaml`, `scripts/mb_review_level.py`, `scripts/mb_work_stages.py`, `scripts/mb_work_args.py`, `scripts/mb_team_pipeline.py`, `scripts/mb_team_workflow.py`, `scripts/mb_pipeline_validate_blocks.py`, `docs/pipeline-yaml.md`, `tests/pytest/test_review_level.py`

**DoD:**
- [ ] `review.levels` in `pipeline.yaml` defines `normal`, `elevated` and `critical` (reviewers, lenses); `/mb work` and `/mb team` both resolve their reviewers from it, and the validator checks it.
- [ ] A project that sets today's keys (`review_profile`, `review_ensemble`, `team.presets.*.review`, `roles.reviewer`) keeps exactly its present reviewers; a test pins each of them.
- [ ] `mb_review_level.py` picks the level from the changed files and the plan text: no risk marker = normal; one marker or over 1500 changed code lines = elevated; `extra` or two marker groups = critical.
- [ ] The markers are the existing `complex_markers` plus the project's path globs; the script prints the level with its reason after the code is written, and the run's report shows both.
- [ ] `--review-level L` sets the level of one run; the script may raise it when it finds risk and says so, and it never lowers a level.
<!-- /mb-stage:1 -->

<!-- mb-stage:2 -->
### Stage 2: Two models, one finding list, a judge only when needed

**Blocked-by:** 1
**Files:** `workflows/mb-work.js`, `workflows/mb-team-track.js`, `scripts/mb_work_stages.py`, `agents/mb-judge.md`, `references/claude/work.md`, `commands/team.md`, `references/adapt.md`, `tests/pytest/test_review_policy.py`

**DoD:**
- [ ] Normal: one reviewer of another model family than the implementer (the external reviewer when its CLI works, else a Claude one on the stronger model), one pass over the four themes.
- [ ] Elevated: Opus and the external model review the whole diff, and code merges duplicates into one list before the fix. Critical: logic by both models, security and scalability by one each.
- [ ] `review.judge: on_dispute` (default) calls the judge only when a serious finding of one model is called false by the other or by the fixer, or when findings stay open after the last fix round.
- [ ] The judge returns GO_WITH_BACKLOG, one more round (granted once per item or track) or an ADaPT split; an unmet DoD line of the verifier or a red gate stays NO_GO whatever it says.
- [ ] `judge: always` and `never` work, and critical work ships with `always`; a run without a dispute dispatches no judge, which a test counts.
<!-- /mb-stage:2 -->

<!-- mb-stage:3 -->
### Stage 3: Code quality without churn, and a record of what review finds

**Blocked-by:** 2
**Files:** `agents/mb-reviewer.md`, `agents/plan-verifier.md`, `workflows/mb-work.js`, `workflows/mb-team-track.js`, `scripts/mb_review_ledger.py`, `references/pipeline.default.yaml`, `docs/pipeline-yaml.md`, `tests/pytest/test_review_ledger.py`

**DoD:**
- [ ] The verifier reports rule violations only from the scripted check (`mb-rules-check.sh`); a test proves that no judgement about style reaches its unrejectable items.
- [ ] A reviewer's code-quality finding is minor unless it cites a rule of the project's `RULES.md` with file:line; the dedicated quality lens runs only with `quality_lens: true`.
- [ ] Every review appends one row per finding to a ledger in the bank: model, lens, severity, whether the fixer kept or rejected it, and whether the re-check confirmed it.
- [ ] `mb_review_ledger.py report` prints reviews, confirmed serious findings and rejected ones per model and lens; `/mb doctor` names a lens with no confirmed finding in its last 20 reviews.
- [ ] The ledger holds counts, labels and file paths only: no code and no prompt text.
<!-- /mb-stage:3 -->

<!-- mb-stage:4 -->
### Stage 4: The implementer ladder as a setting

**Notes:** asked for by the owner (AGR-189). This repository runs the ladder DeepSeek, Sonnet high, Opus medium through three `/mb team` tiers today, and the orchestrator climbs by hand; `/mb work` on Claude Code knows one step up and Claude models only.

**Files:** `references/pipeline.default.yaml`, `references/adapt.md`, `docs/pipeline-yaml.md`, `scripts/mb_pipeline_validate_blocks.py`, `scripts/mb_work_args.py`, `scripts/mb_work_pi_run.py`, `scripts/mb_team_workflow.py`, `workflows/mb-work.js`, `workflows/mb-team-track.js`, `tests/pytest/test_model_ladder.py`

**DoD:**
- [ ] `adapt.ladder` in `pipeline.yaml` lists the steps in order, each with a model, an effort, its number of attempts and an optional Pi provider; the validator checks it.
- [ ] Without `adapt.ladder` both commands behave as today (`escalate_after`, then the premium model); a test compares their arguments and prompts.
- [ ] `/mb work` and `/mb team` climb the ladder on their own after the configured number of failures, then split the item (ADaPT); the report names the step that finished it.
- [ ] A step with a provider runs through Pi in the existing sandbox; where it cannot run (no login, no sandbox) the next step takes over and the report says so.
- [ ] Critical (`extra`) work starts at the last step, and the usage of every step, external tokens included, is recorded per item.
<!-- /mb-stage:4 -->

## Gate

`/mb verify` passes when a fixture run without risk dispatches one reviewer and no judge, a run that touches a marked path dispatches two reviewers with one merged list, a planted dispute calls the judge once, and the ledger shows the fate of each finding.
