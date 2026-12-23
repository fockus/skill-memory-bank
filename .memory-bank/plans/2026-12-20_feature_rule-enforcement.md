---
type: feature
topic: rule-enforcement
status: in_progress
depends_on: []
parallel_safe: false
linked_specs: []
qa: off — disabled
created: 2026-12-20
---
# Plan: feature — rule-enforcement

**Baseline commit:** 8c3de0816ff7b49fbbe70ab5a889c1c52fefcf88

## Context

**Problem:** Rules, lessons and agreements grow as prose that every session loads, and nothing shows which of them a check enforces. One Stop hook judges a flow by the bank's goal file instead of by the session, so in a shared checkout another session's flow can hold a Stop.

**Expected result (AGR-176):** three quality improvements taken from [ml-setup](https://github.com/dsfox-idea/ml-setup): every rule names what enforces it, a repeated mistake becomes a check instead of one more lesson, and a Stop hook answers only for its own session. They improve predictability, not token cost, so they stay outside the [agent-economy](2026-12-20_feature_agent-economy.md) plan.

**Notes:** `/mb correct` follows the `correct` skill of the pstack layer (MIT); keep the licence note if its text is reused. It replaces the `lessons_audit` item of the parked [agent-economy-hosts](2026-12-20_feature_agent-economy-hosts.md) plan.

## Stages

<!-- mb-stage:1 -->
### Stage 1: Every rule names its enforcer, and the test policy is a rule

**Files:** `rules/key-rules.json`, `rules/RULES.md`, `memory_bank_skill/rules_profile.py`, `memory_bank_skill/key_rules_prompt.py`, `scripts/mb-rules.sh`, `commands/rules.md`, `tests/pytest/test_key_rules_catalog.py`

**DoD:**
- [ ] Every rule in `rules/key-rules.json` has `enforced_by`: the path of a hook, test or script, or the literal `prose`.
- [ ] `tests/pytest/test_key_rules_catalog.py` fails when an `enforced_by` path does not exist.
- [ ] `/mb rules` lists the rules marked `prose` under one heading.
- [ ] The AGR-177 test policy is a catalog rule, on by default, stated in `rules/RULES.md`, offered at install and switchable with `/mb rules` per user and per project (AGR-178).
<!-- /mb-stage:1 -->

<!-- mb-stage:2 -->
### Stage 2: `/mb correct` turns a repeated mistake into a check

**Files:** `commands/correct.md`, `commands/mb.md`, `scripts/mb_lessons_audit.py`, `tests/pytest/test_lessons_audit.py`

**DoD:**
- [ ] `/mb correct` lists mistake classes seen at least twice in lessons, notes, agreements and reverts, each with its evidence and one label: obsolete, restates code, enforceable, judgment.
- [ ] For an enforceable class it proposes the highest level that works: architecture, type or lint, tool-call hook, test; prose only for judgment.
- [ ] A proposed check is accepted only when it fails on the recorded past mistake and passes on the correct alternative.
- [ ] After the owner's confirmation the lesson's text is replaced by a row naming its enforcer; nothing changes without that confirmation.
- [ ] The command carries `disable-model-invocation: true`.
<!-- /mb-stage:2 -->

<!-- mb-stage:3 -->
### Stage 3: The closure Stop hook answers only for its own session

**Files:** `hooks/mb-flow-closure-guard.sh`, `tests/bats/test_mb_flow_closure_guard_session.bats`

**DoD:**
- [ ] `mb-flow-closure-guard.sh` blocks a Stop only for the session that started or resumed the active flow; another session in the same checkout stops freely.
- [ ] A flow with no recorded session keeps today's behaviour.
- [ ] The test runs two session ids against one bank and covers both cases.
<!-- /mb-stage:3 -->

<!-- mb-stage:4 -->
### Stage 4: A started plan does not stop silently

**Files:** `hooks/mb-work-resume-gate.sh`, `hooks/mb-codex.py`, `adapters/pi_native_settle.mjs`, `settings/hooks.json`, `scripts/mb-work-state.sh`, `scripts/mb_work_args.py`, `commands/work.md`, `references/claude/work.md`, `commands/team.md`, `tests/bats/test_mb_work_resume_gate.bats`

**Notes:** today only `/mb drive` has such a gate (`hooks/mb-drive-resume-gate.sh`); follow its file-only, fail-open design. The run must record its whole range: between two items no item is open, and that is where a stop goes unnoticed.

**DoD:**
- [ ] When the session's own `/mb work` or `/mb team` run has unfinished items, the Stop hook sends the agent back once, naming the plan and the next item.
- [ ] A stop passes without a reminder while the run's background agents or tests are still working, or when `mb-work-state.sh stop "<reason>"` recorded why it stopped (a question to the owner, a blocker).
- [ ] It is a reminder, not a loop: the same state is reminded once, the next reminder needs progress in between, and `work_resume=off` turns it off.
- [ ] The decision reads files only, with no model and no tests, and stays under 300 ms.
- [ ] Claude Code, Codex and Pi call the same script; `/mb doctor` names a host that has no such event.
<!-- /mb-stage:4 -->

<!-- mb-stage:5 -->
### Stage 5: A plan runs to its end by default

**Files:** `commands/work.md`, `references/claude/work.md`, `references/mb/work.md`, `references/work-loop-reference.md`, `commands/drive.md`, `adapters/opencode_work.py`, `adapters/opencode_plugin.mjs`, `adapters/pi_native_work.mjs`, `scripts/mb-workflow.sh`, `scripts/mb_work_args.py`, `memory_bank_skill/rules_profile.py`, `scripts/mb-rules.sh`, `tests/pytest/test_work_step_mode.py`

**DoD:**
- [x] `/mb work` continues to the next stage without a question on every host; `--auto` is accepted and changes nothing (AGR-180).
- [x] `--step` stops after each stage with its result and waits for the owner, on Claude Code too, whichever route the run takes.
- [x] `/mb rules set work_pause stage|off` makes the step mode the default per user or per project; a flag of the run wins.
- [x] The hard stops of `commands/work.md` work the same in both modes.
<!-- /mb-stage:5 -->

## Gate

`/mb verify` passes when every catalog rule names its enforcer or `prose`, `/mb correct` turns a fixture lesson into a check that fails on the old mistake, a second session stops while another session's flow is active, and a fixture run with an open item is sent back once.
