# Review checklist — defect classes earlier reviews missed

Every line names a class of defect that a past review of this project or its users let through,
and the record where it was confirmed. `scripts/mb-review.sh` puts this list into every reviewer
payload under `## Review checklist`; a project adds its own lines in `<bank>/review-checklist.md`
(same form: one `- ` line per class, with its record). A line is a question to ask of the diff, not
a finding: report it only with the proof `agents/mb-reviewer.md` asks for.

The first records are the 24 defects two fact-checkers confirmed on 2026-12-13
(`plans/2026-12-13_fix_performance-simplification.md`, abbreviated `perf-simplification`).

- A planner or wave builder orders work by number and ignores declared dependencies (`Blocked-by`), so an item runs before its prerequisite. (recorded: perf-simplification Stage 5, `mb-work-plan.sh:315-327`)
- A gate passes when nothing ran: no stack detected, the runner is missing, or a custom command printed nothing and exited 0. (recorded: perf-simplification Stage 1, `mb-test-run.sh:259-263`, `mb-done-gates.sh:234-238`)
- A gate trusts the counts a reviewer declares instead of recounting the findings it lists. (recorded: perf-simplification Stage 1, `mb-work-review-parse.sh:250-261`, `mb-work-severity-gate.sh:273-277`)
- A final QA or verification pass is reported with no run behind it: no report file, no executed scenario. (recorded: perf-simplification Stage 1, `mb_drive_qa.py:108-109`, `mb-qa-bug.sh:242-245`)
- Deletion where a move was meant: archiving or compaction removes user text (plans, notes) instead of moving it. (recorded: perf-simplification Stage 1, `mb-compact.sh:242-244`)
- Private text is stripped from the first output channel and leaks through a second one (lexical recall, `--expand`, `--full`). (recorded: perf-simplification Stage 1, `recall_index.py:157-169`)
- A run is resumed or settled by a session that does not own it. (recorded: perf-simplification Stage 5, `pi_native_settle.mjs:30-57`, `mb-drive-resume-gate.sh:102-104`)
- A read-only command has a registering side effect (`status` registers an orchestrator and then blocks edits). (recorded: perf-simplification Stage 5, `mb_team_guard_core.py:42-45`)
- A check reads a config file other than the one the resolver picks (`<bank>/pipeline.yaml` instead of `mb-pipeline.sh path`). (recorded: perf-simplification Stages 5 and 10, `mb-reviewer-resolve.sh`)
- A numeric threshold blocks completion with no other symptom (a file crossing 300 lines fails `/mb done`). (recorded: perf-simplification Stage 1, `mb_rules_check_baseline.sh:43-47`)
- A metric or REQ-ID trace is credited to every spec that shares an id, not to the one it belongs to. (recorded: perf-simplification Stage 5, ambiguous REQ-ID tracing)
- A stale state file is injected as current context (a closed plan's console, an old session brief). (recorded: perf-simplification Stage 4, `mb-session-start.sh`)
- A byte budget drops what the next chat needs most, such as the decision made in the previous session. (recorded: perf-simplification Stage 4, session-start context)
- A "done" signal is inferred from a word near a name instead of the item's own state (a plan archived because "done" appears next to it). (recorded: perf-simplification Stage 1, `mb-compact.sh:90-99`)
- Review rounds harden an advisory mechanism (a reminder, a nudge) while the gates around it go unchecked. (recorded: perf-simplification Stage 10, four review rounds on one Stop-hook reminder)
