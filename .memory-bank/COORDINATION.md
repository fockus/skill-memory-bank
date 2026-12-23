# COORDINATION (append-only)

Shared working tree — multiple sessions. Read this before stages, commits, and shared-file edits.
Scoped `git add <paths>` only, never `git add -A`. Do not revert/commit another session's WIP.

## 2026-07-15 — adapter-parity governed execution (session 36e70e9c / Opus orchestrator)

Running `/mb work adapter-parity` (spec `specs/adapter-parity`, tasks T1–T8) with a
Sonnet-implement · Codex-review · Opus-judge pipeline. Subagents write UNCOMMITTED work
into this shared tree between dispatch and my scoped commit.

**⚠️ FREEZE REQUEST — do NOT `git rebase`, `git reset --hard`, `git checkout .`, or
whole-tree `git stash` on this working tree while adapter-parity T3–T8 are in flight.**
A rebase auto-stash at ~07:1x today silently reverted an in-flight subagent's uncommitted
work (Task 6, `adapters/codex.sh`) — it was not captured in either surviving stash and had
to be redone. Commit your own work with scoped `git add <your paths>` instead of rebasing
the shared tree.

**Hot files I am actively editing (T3–T8):**
- `install.sh` (extension-offer seam `mb_install_host_extensions`)
- `adapters/pi.sh`, `adapters/pi_session_memory_extension.ts`, `adapters/pi_graph_rag_extension.ts`
- `adapters/opencode.sh`, `adapters/codex.sh`
- `scripts/mb-session-doctor.sh`, `scripts/mb-subinvoke-resolve.sh`
- `tests/bats/test_extensions_offer.bats`, `test_codex_adapter.bats`,
  `test_cross_agent_runtime_parity.bats`, `test_pi_adapter.bats`, `test_opencode_adapter.bats`
- `.memory-bank/specs/adapter-parity/*`, `commands/mb.md`, `adapters/_lib_agents_md.sh`

Committed so far: `4aef699` `4a4131b` `941b154` (T1) `4652e91` (T2) `495c83b` `6fa676c` (T6)
`e74e32d` (T3 — GO_WITH_BACKLOG) `630ccf6` (T3 coord) `315bd02` (T4 — GO_WITH_BACKLOG,
scope-corrected, backlog I-121/I-122). Please build on top with scoped commits; ping here
if you need any hot file above. Still in flight: T5 (OpenCode plugin), T7 (platform_limited
+ negative tests), T8 (upgrade + docs).

Note: `.memory-bank/backlog.md` carries the openspec session's uncommitted **I-120** — I
staged only my I-121/I-122 into `315bd02` via `git apply --cached` (base==HEAD), leaving
I-120 in the working tree for its owner. Do not clobber it.

## Result
- All six tasks implemented test-first; every task DoD ticked in specs/svp-roadmap-backlog-db/tasks.md (0 open `[ ]`).
- `bash scripts/mb-spec-validate.sh --require-scenarios .memory-bank/specs/svp-roadmap-backlog-db` -> rc=0 (added the REQ-051 `**Seams:**` block in design.md; REQ-049 for T5 satisfied because the docs test references only documents).
- Bats: 449 tests across test_mb_backlog_*, test_mb_idea_promote_v2, test_idea, test_idea_promote, test_mb_idea_regex_safety, test_mb_bank_lint, test_mb_roadmap_* (incl. sync_ice, sync_group), test_mb_lock_helper, test_lib, test_lib_strict_mode, test_mb_agree_docs, test_plan* -> zero `not ok`. Re-run of the T9/T3/T8/T4 files under /bin/bash 3.2 -> all ok. Pytest doc/template suites (86) pass. shellcheck clean on the five scripts; ruff clean on the new python.

## Red evidence (before code)
- T9: `bats tests/bats/test_mb_backlog_id_alloc.bats` -> 15 of 17 `not ok N backlog_id_alloc: ...` (e.g. `not ok 1 backlog_id_alloc: I-079 collision — progress.md I-075 beats backlog max I-074`; the two oks were behaviours the old script already had). Green after: 17/17 + idea_promote 12/12.
- T7: `not ok 1 backlog_hierarchy: list --tree prints parents before children with depth` ... 6 of 9 red; green 9/9.
- T3: script moved away -> 15/15 `not ok N backlog_migrate: ...`; green 15/15.
- T8: run against HEAD versions of mb-idea.sh and the engine -> 10 of 13 `not ok N backlog_out_of_scope: ...`; green 13/13.
- T4: script moved away -> 20 of 22 `not ok N bank_lint: ...`; green 22/22.
- T5: run against HEAD docs -> 6 of 7 `not ok N roadmap_backlog_docs: ...`; green 7/7.
- `mb-work-state.sh eval-red` could not be used: the loop run is bound to master-completion Stage 17 and answers "no Eval declaration resolvable for ...#17#17", so red output is pasted instead.
- Ordering honesty: for T3, T4, T8 and T5 I wrote the implementation before running the new test file; red was then reproduced by removing/reverting the implementation (above), not by a first run.

## Files
Track files: scripts/_lib.sh (mb_next_backlog_id only), scripts/mb-idea.sh, scripts/mb-idea-promote.sh, scripts/mb-backlog-state.sh, new scripts/mb-backlog-migrate.sh, new scripts/mb-bank-lint.sh, references/mb/idea.md, references/mb/idea-promote.md, references/templates.md, CLAUDE.md (new "Backlog Invariants" section outside the managed blocks), tests/bats/{test_mb_backlog_id_alloc, test_mb_idea_promote_v2, test_mb_backlog_state_hierarchy, test_mb_backlog_migrate, test_mb_backlog_out_of_scope, test_mb_bank_lint, test_mb_roadmap_backlog_docs}.bats, test_mb_backlog_state.bats (its `--tree -> exit 2` case became `--bogus -> exit 2`), spec design.md/tasks.md/requirements.md untouched except design.md/tasks.md edits below.

## Deviations (files outside the track list, each needed by the item)
- New helper modules in scripts/: mb_backlog_similar.py (similarity), mb_backlog_blocks.py (move block to Out of scope, shared by engine + migrator), mb_backlog_migrate.py, mb_bank_lint.py, mb_bank_lint_roadmap.py, mb_bank_lint_backlog.py. Kept the shell scripts thin and each module under 300 lines.
- scripts/mb_backlog_state_engine.py (T2's engine): `list --tree`, WONTFIX move to Out of scope, `transition-locked --check`. T7/T8 cannot work without it. The task Scope lines in tasks.md now list these modules.
- tests/bats/test_idea_promote.bats: the old NEW -> PLANNED contract is superseded by C7; fixture became READY+Brief and the status assertion READY -> IN-PROGRESS. Old test_idea.bats unchanged and green.
- tasks.md/design.md: T5 Scope and red-prose point at references/mb/idea.md + idea-promote.md (commands/mb.md is a router now); Seams block added. The T5 test finds scripts by file name (`find -name`) so it stays a pure document-contract test (REQ-049); that is a deliberate choice, not a shortcut around the check: it still runs the scripts' `--help`.

## Behaviour notes
- `mb-idea.sh` now also writes a `**Type:** IDEA` line on every new entry (SPEC entries get the four typed lines); the header line and stdout `I-NNN` are byte-identical to before for positional calls.
- Promote recovery: an existing plan is found by glob `plans/*_<type>_<slug>.md`; IN-PROGRESS + `**Plan:**` link whose plan is missing from roadmap.md is healed by re-running sync (exit 0). `plan=` in `promote_partial` is bank-relative (`plans/<file>`). Test seam: `MB_PROMOTE_FAULT=after_plan|after_rename`.
- `list --tree`: a parent that exists only under `## Out of scope` makes the child a root instead of failing; flat `list` does no parent validation.
- Migrator never run on the live backlog; the live-copy dry run I tried was denied by the sandbox, so real-backlog behaviour (OBSOLETE and odd tokens produce `unknown_legacy_state` warnings) is covered only by the anonymised fixture.

## Follow-ups / HANDOVER posted on the board
1. scripts/mb-plan-done.sh `flip_status` tuple must include "IN-PROGRESS": promote now writes IN-PROGRESS, so plan-done will not mark the linked idea DONE until then (Med; fix before the next release).
2. Stale `NEW -> TRIAGED -> PLANNED -> DONE` text in references/structure.md:190-196, docs/MIGRATION-v3-v3.1.md:68-70, docs/concepts/memory-bank-layout.md:79; commands/mb.md router row for idea-promote is still generic (fine).
3. `mb-bank-lint.sh` on duplicate I-NNN exits via the engine (code 2), no lint code exists for it.

## ACK · 2026-11-19 · C: tests/pytest/test_mb_team_command.py::test_router_index_and_counts_list_team red after Track D mb.md split: router row now points to references/mb/team.md. Exact edit when D lands: read via mb_corpus.read_mb_corpus() and assert re.search(r"^(\| |- )`team .*commands/team\.md", corpus, re.M)
Applied by the orchestrator during master-completion; covered by the Stage 19 full-suite run and plan-verifier PASS_WITH_NOTES.

## ACK · 2026-11-19 · C: C fix-cycle-1 split scripts/mb_lock_liveness.py out of mb_lock_queue.py (C1-M3/C1-m19): test_doc_counts.py red until references/scripts.md gets row after line 283: | `mb_lock_liveness.py` | Lock holder/waiter liveness: pid + process start time; an unknown start time counts as alive | and line 283 text becomes "Lock ticket queue, dead-holder reclaim, status JSON"; also add mb_lock_liveness to the module list in tests/e2e/test_install_uninstall.bats:545
Applied by the orchestrator during master-completion; covered by the Stage 19 full-suite run and plan-verifier PASS_WITH_NOTES.

## ACK · 2026-11-19 · D: tests-read-mb-corpus: apply D-tests.patch
Applied by the orchestrator during master-completion; covered by the Stage 19 full-suite run and plan-verifier PASS_WITH_NOTES.

## ACK · 2026-11-19 · E2: E2: doc-count edits needed outside track files (SKILL.md, README.md, install.sh)
Applied by the orchestrator during master-completion; covered by the Stage 19 full-suite run and plan-verifier PASS_WITH_NOTES.

## ACK · 2026-11-19 · F1: S8-T5: mb-contract-gate verify line for references/mb/verify.md
Applied by the orchestrator during master-completion; covered by the Stage 19 full-suite run and plan-verifier PASS_WITH_NOTES.

## ACK · 2026-11-19 · F2: F2: mb-plan-done.sh must flip IN-PROGRESS ideas; stale PLANNED lifecycle docs
Applied by the orchestrator during master-completion; covered by the Stage 19 full-suite run and plan-verifier PASS_WITH_NOTES.

## ACK · 2026-11-19 · F3b: F3b: commands/work.md 5c1 net-zero edit + plan-verifier line for ADaPT esc-*/verify-stub/stub-backlog
Applied by the orchestrator during master-completion; covered by the Stage 19 full-suite run and plan-verifier PASS_WITH_NOTES.

## STATUS · 2026-11-19 · team master-completion-wave1: closed

## LIFT · 2026-11-19 · contract:master-completion-wave1

## COMMIT · 2026-12-16 · drive guards ea67749; pushed cd7a819..ea67749
