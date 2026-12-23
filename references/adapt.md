# ADaPT — decompose as needed

## Contents

- [Principle](#principle)
- [Triggers](#triggers)
- [`complexity_escalation` block](#complexity_escalation-block)
- [Fork — auto vs HITL](#fork--auto-vs-hitl)
- [/mb work handling (implemented in Stage 2)](#mb-work-handling-implemented-in-stage-2)
- [MB Team tracks](#mb-team-tracks)
- [Lite slice vs the full spec](#lite-slice-vs-the-full-spec)

ADaPT (As-Needed Decomposition and Planning, Prasad et al., 2023, arXiv 2311.05772): plan coarse,
let the executor try each item whole, and decompose only the item that does not go through — only
when it fails, and only that item. This replaces up-front fine-grained splitting (AGR-078, AGR-080).

## Principle

- **Plans stay coarse.** A stage marks a boundary (`commands/plan.md` § 1.5), not a size unit.
- **The implementer takes the item whole.** Most items fit; splitting them in advance only adds
  hand-offs and checks.
- **Escalate, do not improvise.** When an item turns out to need a new subsystem or clearly will not
  fit, the implementer stops and returns a `complexity_escalation` block. It neither splits the item
  on its own nor keeps going blind.

## Triggers

The ADaPT fork opens on any of these (one escalation even if several fire at once):

| Trigger | Condition | Default |
|---|---|---|
| implementer signal | the report carries a `complexity_escalation` block | always on |
| verify guard | verify failed on the same item `adapt.verify_fail_cycles` times (`count >= threshold`) | 3 |
| token guard | the item spent more than `adapt.item_token_budget` tokens | `null` = off |

## `complexity_escalation` block

The implementer puts it in its report next to the STATUS (`BLOCKED`, since the item is not done):

```yaml
complexity_escalation:
  reason: "Needs a token-refresh subsystem the item does not mention; the HTTP client has no hook for it."
  estimate: "~3x the item: new refresh module, retry wiring in the client, 2 test files"
  proposed_subitems:
    - title: "Token refresh module with its contract tests"
      Files: src/auth/refresh.py, tests/auth/test_refresh.py
    - title: "Wire refresh into the HTTP client retry path"
      Files: src/http/client.py, tests/http/test_client_retry.py
```

- `reason` — required, non-empty: what makes the item bigger than it looked, with the evidence.
- `estimate` — required: the size as you see it (effort, files, rough tokens). The full spec's
  envelope carries the same fact as `estimated_tokens`.
- `proposed_subitems[]` — 2–5 entries, each with `title` and `Files:` (the files that sub-item edits).
  Together they cover the whole item (AND semantics): the parent closes only after all of them.

## Escalation ladder

A failure is a finished attempt that did not pass: `BLOCKED`, the turn limit, or findings of the final checks (a red
test inside an attempt is not one). Below `adapt.escalate_after` (default 2) failures the item runs again on its own
model with the failure evidence; from that count on, once on the host's `premium` model (effort medium); the tree may
hold partial work to continue from. `1` = the first failure escalates. The fixes of the final checks count the same
way, each with its own re-check. A further failure → split (the planner, effort high, 2–5
sub-items); an item already on that model or a stronger one goes straight there. A sub-item that fails → stop for the owner. A `BLOCKED` because another run owns the item never escalates. An implementer that stops at its turn limit counts as `BLOCKED`.

## Fork — auto vs HITL

- **auto** — the planner (`mb-architect`, decompose mode) splits only this item into 2–5 sub-items with
  `Files:`, starting from `proposed_subitems` when present. Sub-items run through the same workflow.
- **HITL** — the user picks one of four choices:
  1. **continue** — run the item as is; a later failure can open a new fork;
  2. **simplify** — the item stays open and the run stops until its scope/DoD is cut;
  3. **decompose** — split the item into sub-items as in auto;
  4. **skip** — leave the item open, move to the next one, list it as not done in the summary.

**Depth ≤ 2** (`adapt.max_depth`): a sub-item may escalate once more; a third level is refused with a
message and the run halts on that item.

## /mb work handling (implemented in Stage 2)

Stage 2 of `plans/2026-10-07_feature_adapt-lite.md` wires this into `/mb work` (`commands/work.md` step
5c1). The mechanics live in `scripts/mb_work_adapt.py` and `scripts/mb-work-state.sh`.

**Config.** The effective `verify_fail_cycles` is raised to `escalate_after + 1` when it is not larger (absent: exactly that;
`1` set alone stays: fork at once). An invalid block is ignored with a warning. `pipeline.yaml` → `adapt: {enabled: true, escalate_after: 2, verify_fail_cycles: 3, item_token_budget: null,
max_depth: 2}` (validated by `mb-pipeline-validate.sh`). `mb-workflow.sh --json` returns the effective
block once per run as `adapt`. `--no-adapt` (or `enabled: false`) sets `enabled: false`, which means
today's behavior: an escalation is a plain `BLOCKED` and a failed verify halts the item.

**Detect.** Run the checks after each implement/fix dispatch and after each verify FAIL:

1. Signal: save the implementer report to a file and run
   `python3 "$SKILL_DIR"/scripts/mb_work_adapt.py parse --file <report>`. It accepts a YAML block
   (fenced or bare) or a JSON object with the key. Exit 0 prints the normalized block
   (`proposed_subitems[].files` as a list). Exit 1 = no block. Exit 3 = invalid block (fewer than 2
   or more than 5 sub-items, a missing `title`/`Files`, an empty `reason`/`estimate`), with the reason
   on stderr; treat it as `BLOCKED` and ask the implementer for a valid block once.
2. Verify guard: on a verify FAIL record `mb-work-state.sh step verify_fail` (for a sub-item:
   `step verify_fail@<id>`), then run `mb-work-state.sh adapt-check [<sub-item id>] --run-id "$RUN_ID"
   --mb <bank>`. It counts those steps in the item's run state (`steps[]`, reset by `init` for the next
   item; the fix loop's `cycle` ceiling still applies on its own). The JSON reports
   `trigger: true` with `reasons: ["verify_fail_cycles"]` once `count >= verify_fail_cycles`.
   Below the threshold the item is retried within the run: re-dispatch the implementer with the
   verifier's findings, then verify again. With `enabled: false` the first FAIL halts, as before.
   Under `plan`/`run` cadence one verifier pass judges several items: record `verify_fail` on each
   item its findings name (on the last item when they name none) and retry those items.
3. Token guard: pass `--item-tokens N` to the same call, where N is the item's spend: the
   `mb-work-budget.sh status` `spent` delta since the item started, or the sum of its Task usage. It
   fires only when `item_token_budget` is set and N is over it.

Without a trigger nothing changes. With `enabled: false`, `adapt-check` never triggers.

**Fork.** On a trigger (once per item, even when several fire):

- **auto (`pause: off`, the default)** — dispatch `roles.planner` (`mb-architect`, "Decompose mode") with the item body,
  the escalation block or guard reason, and the verifier findings. Pass its 2–5 sub-items as JSON to
  `mb-work-state.sh split <item> --subitems '[{"title":…,"Files":…},…]' --run-id "$RUN_ID" --mb <bank>`.
  A split refused at `max_depth` stops the run for the owner.
- **HITL (`pause: stage`)** — show reason, estimate and proposed sub-items, then ask for one of:
  - **continue** — record `step adapt_continue`, re-dispatch the implementer; a later failure can open
    a new fork;
  - **simplify** — stop the run; the item stays open until the user cuts its scope/DoD;
  - **decompose** — as auto;
  - **skip** — leave the item open (no `done`, no checkbox flip), go to the next item, list it as not
    done in the summary.

**Split and run.** `split` validates the list, stores the sub-items in the run state under
`adapt.subitems[]` (`id` = `<parent>.<n>`, `parent`, `depth`, `title`, `files`, `phase: open`), appends
`ADaPT: item <N> split into <ids> (depth d)` to `progress.md` through `mb-work-progress-append.sh`, and
prints the sub-items with a `wave` number (`scripts/mb_work_waves.py`: disjoint `Files:` share a wave).

Each sub-item runs the workflow's item steps (implement → verify → review/judge/fix when selected)
with its title, `Files:` and the parent's DoD as context. The diff and verify are scoped to its
`Files:`. A same-wave group may be dispatched in one message, as in `commands/work.md` step 3. Close
each sub-item with `mb-work-state.sh sub-done <id>`. The plan file is never edited: `mb-stage:N` stays
an integer, and the sub-items live only in the run state and the progress line. `status` shows them,
and re-arming `init` on the same open item keeps them (resume).

**Close.** The parent goes through the normal `done` → `flip` once every sub-item is done.
`mb-work-state.sh done` (and `sub-done` of a split sub-item) exits **6** while a sub-item is open.

**Depth.** A sub-item may escalate once more: `split 2.1` creates `2.1.1…` at depth 2. Splitting at depth
`max_depth` (`split 2.1.1` with the default 2) exits **6** with `ADaPT refused: … > max_depth 2`. Halt on
that item and report it.

**Summary.** The end-of-run summary has one line per escalation: item, trigger (signal / verify guard /
token guard), and outcome (split into ids / continue / simplify / skip / refused at depth).

## MB Team tracks

Tracks of `/mb team` (AGR-226, `workflows/mb-team-track.js`) use the same block. The reaction is
configured in `team.adapt` of `pipeline.yaml`:

```yaml
team:
  adapt:
    review_rounds: 2                # the round from which a blocker means "not converging"
    on_trouble: {not_converging: split, no_go: escalate}   # split | escalate
```

**Triggers**
- **Executor signal** (any track). The executor puts a `complexity_escalation` block in its report and
  returns ADAPT. The Workflow books `mb-team.sh adapt record <ID> --reason complexity_escalation --from <report>`. The block is
  validated as above. The track goes `blocked`, and the Workflow returns
  `decision: ADAPT, proposed_subitems, next`.
- **Not converging** (a tiered track). A review round number `review_rounds`, or a later one, still
  finds a blocker. No further fix runs, and the reaction comes from `on_trouble.not_converging`.
  Both reactions are booked by `adapt record --reason not_converging --action split|escalate`:
  - `split`: `decision: ADAPT` with the review file;
  - `escalate`: a hint to the orchestrator to run `tier escalate`.
- **NO_GO** (a tiered track). The final result carries `adapt: {reason: no_go, action, next}`. With
  `split`, the stop is booked too.

**Turn limit** (a Claude executor or fixer, any track). A role weaker than the host's `premium` model is continued on its own model
until `adapt.escalate_after` attempts stopped, then once on `premium` at effort medium; any other role is continued once
on itself. A further stop is `BLOCKED` with the open items. The Workflow does not split: you do, or relaunch.

**Fix rounds** (a track without a tier). As in `/mb work`: fix k runs on the executor's own model below
`adapt.escalate_after` and on `premium` at it, each with its own re-check; a fix that `carry` moved to `premium` is the
last one. A role not weaker than `premium`, or an external fixer, gets one. Tiered tracks keep their review rounds.

**Split.** The orchestrator or the planner runs `mb-team.sh adapt split <ID> [--from <file with a block>] [--tier T]`.
- The block comes from `--from`, or else the recorded one. A not-converging stop needs the planner's block.
- Follow-up tracks `<ID>1`…`<ID>N` are created, one per sub-item: its title, its `Files` as globs,
  and the parent's task, DoD, role, deps and tier.
- The parent is cancelled and keeps `split_into`. The sub-tracks run through the same pipeline.

Review rounds after a fix see only the fix diff and the previous findings. A mandatory base round
that follows a clean round, with no fix (complex round 2), reviews the full scope again: it is an
independent second review.

**Acceptance while stopped.** `adapt record` drops the track's judge start and verdict. While the stop
is active, `verdict` refuses everything but NO_GO, so `team commit` refuses the track. The stop ends
either with `adapt split`, or with `adapt clear <ID> --note N`, which sends the track back to
`planned` (e.g. after `tier escalate`).

**Split is atomic.** The parent's cancel, every sub-track and the re-pointed deps land in one
`team.json` write; an error, even on the last sub-track, writes nothing. A track that depended on the
parent depends on all its parts afterwards.

**Recording.** The Workflow returns ADAPT only after `adapt record` succeeded. A failed record is a
technical BLOCKED.

## Lite slice vs the full spec

This is the first slice of `specs/svp-adapt-escalation` (AGR-080, AGR-082; commit 190251c). The spec
was rebased on it (revision 4, 2026-11-19): what is below is delivered, the rest is owned by tasks on
`scripts/mb_work_adapt.py` and the `adapt:` block.

| Part | Status |
|---|---|
| REQ-001 signal, REQ-002 verify and token guards, REQ-003 `verify_fail_cycles: 3`, REQ-005 four HITL choices, REQ-006 in-run sub-items (no new spec registry) | delivered (Task 1 waiver) |
| REQ-002 scope, review, judge, eval-not-green guards; REQ-003 `review_cycles: 3`, `judge_cycles: 2` | delivered (Task 2) |
| REQ-007 escalation journal under `mb_lock_acquire`, REQ-008 run summary, REQ-010 cascade stop (`cascade_stop: 3`) | delivered (Task 3) |
| REQ-009 stub gate in verify | delivered (Task 4) |
| REQ-004 stub behind a flag plus a backlog item, when the auto split is refused at `max_depth` | delivered (Task 5) |

Subcommands of `scripts/mb_work_adapt.py` added by Tasks 2-5: `adapt-check --declared/--changed` (scope guard),
`esc-open|esc-resolve|esc-clean|esc-summary` (journal `<bank>/tmp/escalations.jsonl`, written under
`mb_lock_acquire` through a bash holder), `verify-stub`, `stub-backlog`. Step 5c1 of `commands/work.md` calls them.
