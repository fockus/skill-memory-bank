---
description: "Creates a detailed work plan with DoD and saves it in memory-bank. Use when multi-stage work needs planning — «составь план», «распланируй задачу»."
allowed-tools: [Read, Glob, Grep, Bash, Edit, Write, Task]
argument-hint: "[type] <topic>"
---

# Plan: $ARGUMENTS

Canonical planning command. `/mb plan` is an alias that dispatches here.

> **Storage note.** Resolve the active bank path through `mb_resolve_path` (in `scripts/_lib.sh`). The plan file ends up at `<resolved-bank>/plans/<YYYY-MM-DD>_<type>_<topic>.md` regardless of whether the bank is local, registered global storage, or legacy `.claude-workspace`. If `[MEMORY BANK: ABSENT]` (rules-only mode), refuse to plan and tell the user to run `/mb init` first — but do **not** auto-initialize.

## Skill bundle root

Every bundled helper below runs through the skill bundle root, never a bare `scripts/…` path (the
working directory is the user's project, where `scripts/` is absent or belongs to someone else):

```bash
SKILL_DIR="${MB_SKILLS_ROOT:-${SKILL_DIR:-$HOME/.claude/skills/memory-bank}}"
[ -f "$SKILL_DIR/scripts/_lib.sh" ] || { echo "mb: skill bundle not found at $SKILL_DIR — set MB_SKILLS_ROOT" >&2; exit 2; }
```

## 0. Validate arguments

Honor explicit arguments. Otherwise infer the type and a short topic slug from the requested outcome
and the conversation: `fix` restores intended behavior, `refactor` keeps behavior while changing
structure, `experiment` tests a hypothesis, `feature` adds capability; for mixed work use the primary
outcome. Ask only if the goal is unknown or plausible readings materially change scope, risk or
acceptance. Always pass a supported type to the script.

**Phase → Sprint → Stage** only when the work spans several specs, or one spec must be cut into parts delivered one after another → read `references/templates.md` § Plan decomposition.

## 1. Prepare and size

- List the open plans that touch the same files or topic first, e.g.
  `grep -l -e '<topic>' -e '<path you will edit>' <bank>/plans/*.md` (`plans/done/` is closed work).
  Extend or close a matching plan instead of starting a duplicate, and say which one you chose.
- Reuse loaded context; read the relevant code, tests and contracts. When revising a plan, keep
  completed work, evidence and stable stage numbers.
- Size with `references/effort-tiers.md`. A planning request authorizes planning only.

## 1.5. One plan, one stage

A plan is one file with a single stage. Group work by observable outcome: a UI, API and test change
that deliver one behavior stay together. Add a stage only if you can name its boundary:

- a dependency needs a deliverable before another part can start,
- a layer or owner change requires an actual handoff,
- a risky checkpoint needs independent acceptance, such as a migration or public contract,
- parallel work has disjoint `Files:` and no ordering dependency.

A single-stage plan is the default, not a shortcut. If an item later proves too large, `/mb work`
splits just that item (ADaPT, `references/adapt.md`). Track sizing for `/mb team`:
`references/team-tiers.md`. A plan that wraps a spec (`linked_spec:` and `tasks:` frontmatter):
`references/templates.md` § Plan as execution wrapper.

## 2. Scaffold the plan file

For a new plan, pass `--tier <tier>` and `--no-qa` when the user asks to skip QA; otherwise the
scaffold resolves `qa:` from the tier and project settings.

```bash
bash "$SKILL_DIR"/scripts/mb-plan.sh "$type" "$topic" --tier "$tier"
```

Use the printed path. Keep the baseline, frontmatter, QA declaration and any QA DoD item. The helper
auto-links an existing topic context; `--context <path>` names another file, `--sdd` requires EARS.

## 3. Fill in the plan

Follow the compact example in `references/templates.md`; drop unused scaffold hints. A plan states
outcomes (AGR-131): Context, the stage with `Files:` and a DoD, one Gate. The DoD, `Files:` and the
constraints are the contract; **What to do** is a suggested route (AGR-126).

- **Context** — goal, current gap, scope limits, in a few lines.
- **Stage** — keep the `<!-- mb-stage:N -->` / `<!-- /mb-stage:N -->` markers around `### Stage N: Title`,
  a `**Files:**` line with the real edit targets, and the observable result as unchecked `- [ ]` lines
  under `**DoD:**`. Real prerequisites go on a `**Blocked-by:** 1, 2` line. Add `**Role:** <role>` only
  when a role other than developer clearly fits.
- **Testing, Code rules, Risks** — optional; only what is specific to this plan. For money, security,
  data loss and migrations keep the safeguards, negative tests and recovery steps.
- **Gate** — one measurable completion condition.

## 3.5. QA test cases

Runs only when the plan says `qa: on`: dispatch `mb-qa` exactly once in test-case authoring mode with the plan path, topic, tier and requirements source — host table and case rules in `commands/qa.md` § run (AGR-139); the QA run itself comes after review.

## 4. Sync and check once

```bash
bash "$SKILL_DIR"/scripts/mb-plan-sync.sh "$plan_path"   # skip when the write hook already synced it
```

Check one checklist row per stage and accurate links in `roadmap.md` and `status.md`. A plan alone
earns no completion marks.

## 5. Next step

Report the path, stage count, first actionable stage, real blockers and the QA declaration (with the
case count when on). After implementation, run `/mb verify` before `/mb done`.
