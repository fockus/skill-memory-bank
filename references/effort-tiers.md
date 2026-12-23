# Effort tiers — size the task before you start

Match plan, tests, docs and checks to the size of the task. A one-sentence diff does not need a plan;
a payment flow does need a review. This file is the single source of the five tiers (AGR-067). The
tier → `/mb work` preset mapping lives in `pipeline.yaml` `effort_tiers:`
(default: `references/pipeline.default.yaml`). A project that maps a tier there, `trivial` included, gets that
workflow for it through `/mb work`; `/mb team` sizes are set in `team.presets`.

## Contents

- [How to pick a tier](#how-to-pick-a-tier)
- [Tiers](#tiers)
- [Fast track (small tier, AGR-124)](#fast-track-small-tier-agr-124)
- [QA declaration](#qa-declaration)
- [Parallel work (AGR-073)](#parallel-work-agr-073)

## How to pick a tier

1. Before the first edit, estimate the tier from the signals below and say it in one line
   (`Tier: small — one new client module, one test`).
2. **An explicit user request beats the tier estimate.** `/mb work`, "make a plan", "no tests",
   "write docs for it" — do what was asked, even if the tier says otherwise.
3. **When unsure between neighbours, pick the lower one** and raise it as soon as a risk shows up
   (unclear requirements, a second module pulled in, data or money touched).
4. A task that touches security, money, user data, reliability or numerical accuracy is `extra`,
   whatever its size.
5. Plan coarse; decompose as needed — ADaPT: the implementer takes an item whole and only a stuck
   item gets split (`references/adapt.md`).

## Tiers

### trivial

- **Signals:** a typo, a config value, a rename, a version bump; the diff fits in one sentence.
- **Plan:** none. **Tests:** no new tests. **Docs:** none.
- **Verification:** one command — the test or lint that covers the touched line.
- **Workflow:** none — edit directly, no `/mb work` (unless the project maps `trivial` in `effort_tiers`).
- **QA:** none — no plan.

### small

- **Signals:** one feature in 1–3 files with a clear contract, e.g. integrating an external API client.
- **Plan:** none, no `/mb work`. **Tests:** one test per stated behavior, no mock-tests of glue,
  config or external SDK calls. **Docs:** no new documents; README/CHANGELOG get 1–2 lines if relevant.
- **Verification:** targeted tests and lint of the changed files, recorded by the tool (§ Fast track).
- **QA:** off under `auto` (`--qa` or `qa.enabled: true` turns it on).
- **Workflow:** the fast track below — the main session does the work, no plan, no `/mb work`, no
  implementer dispatch. When the user does ask for `/mb work`, preset `simple` (implementer self-checks).

### standard

- **Signals:** a change across several modules, a new endpoint with storage, a refactor with callers.
- **Plan:** `/mb plan` with SMART DoD for the plan (per stage only at a real boundary). **Tests:** TDD on the new logic, behavior not lines.
  **Docs:** update the touched docs; new documents only on request.
- **Verification:** affected tests day to day; the full suite before a push or PR, as the project's `publish_gate` decides (default `block`) (AGR-134, AGR-142).
- **QA:** on under `auto` when `qa/README.md` exists.
- **Workflow:** Claude Code: the main session does it, with recorded tests and one fresh review; a subagent only when a
  separate context pays off (`references/claude/work.md`). Other hosts: `/mb work`, preset `medium` (implementer + one verifier pass at the end of the plan).

### large

- **Signals:** a new subsystem, unclear or conflicting requirements, several plausible designs.
- **Plan:** `/mb discuss` → `/mb sdd` → tasks; the spec is the source of truth. **Tests:** TDD,
  one test per spec scenario. **Docs:** what the spec requires.
- **Verification:** per the spec; the full suite before a push or PR, as the project's `publish_gate` decides (default `block`).
- **QA:** on under `auto` when `qa/README.md` exists.
- **Workflow:** `/mb work` on the spec. Claude Code: the native Workflow (one reviewer, then fix and re-check rounds up to `adapt.escalate_after`). Other hosts: preset `complex` (adds one reviewer and a bounded fix loop).

### extra

- **Signals:** security, money, user data, reliability or accuracy at stake, at any size.
- **Plan:** a plan or spec. **Tests:** full rules — TDD, contract tests, coverage on for the task.
  **Docs:** what the change needs to be operated safely.
- **Verification:** the full suite and every configured gate.
- **QA:** on under `auto` when `qa/README.md` exists.
- **Workflow:** `/mb work`. Claude Code: the native Workflow with the review ensemble and the judge. Other hosts: preset `governed` (verifier, review ensemble, independent judge, fix loop).

## Fast track (small tier, AGR-124)

The tier selects it — no flag. Also the answer to "do it quickly". The main session makes the change
and, before it says "done", leaves two records the tool writes itself (`scripts/mb-evidence.py`,
keyed by the working-tree digest; the bank is not part of it):

```bash
E="$SKILL_DIR/scripts/mb-evidence.py"
python3 "$E" test --against HEAD -- <targeted test command>   # or --no-behavior-change "<why>"
python3 "$E" review          # cross-model reviewer when configured; else exit 4 + a prompt path:
                             #   dispatch mb-reviewer with that prompt (fresh context), save its reply,
python3 "$E" review --report <reply file>
python3 "$E" check fast-track   # exit 0 = a passing test record and a non-blocking review of this diff
```

- **Red proof:** `--against HEAD` reruns the same command on the base code plus this change's test
  files in a temporary worktree; exit 3 "no failing test on base" means the tests do not detect the
  change. A change without a behavior change declares `--no-behavior-change "<why>"`; the reviewer
  sees the reason.
- **Correctness, not architecture** (AGR-138): the review judges whether the change works; a small
  change follows the conventions of the code around it, and no architecture default applies.
- **Blocking:** a blocker or major finding confirmed by a run or a quoted code path
  (`evidence: "run: …"` / `"code: file:line …"`). Unconfirmed and minor findings go to the report as
  follow-ups. Fix the blockers, `test` again, then `review` again: the second round sees only the
  changes since the first; a third round needs the owner (`--owner-ok "<their words>"`).
- Records live under `git rev-parse --git-path mb-evidence`. `test --changed-since <ref>` (the affected
  tests) is what implementers and `plan-verifier` run; `test --full` (the whole suite) runs before a push or
  PR (`mb-done-gates.sh` only without a remote); `check publish` is the push/PR gate, its mode is
  `publish_gate` in `<bank>/.mb-config`: block (default) | warn | block-without-ci (AGR-142).
  A passing record for an unchanged tree is reused, not rerun.

## QA declaration

`mb-plan.sh --tier <tier>` writes `qa: on` or `qa: off — <reason>` into the plan frontmatter; the first match wins:
`--no-qa` or `qa.enabled: false` → `off — disabled`; tier small without `--qa` under `auto` → `off — small tier`;
absent `qa/README.md` declares `off — no QA target` (the plan is still created); otherwise `on`, with a QA item in the plan DoD
and one test-case authoring dispatch (`commands/plan.md` § 3.5). `qa.enabled: true` makes every tier `on`; `auto` is the bundled default.

## Parallel work (AGR-073)

Independent tasks — no shared files and no ordering dependency — go out as one wave of parallel
subagents. Every shared file has exactly one owner; the others read it, they do not edit it. This
makes the work faster, not cheaper: each subagent loads its own context. The user can decline and
keep it sequential.
