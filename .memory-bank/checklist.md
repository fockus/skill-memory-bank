
# claude-skill-memory-bank — Чеклист

> **Convention.** Short active list only; hard cap ≤120 lines. Detailed history lives in `progress.md`, `roadmap.md`, and `plans/done/`. Commit hashes, test counts and closeouts belong in `progress.md`, not here.

## 🔄 Active — long-running autonomous sessions (SEQUENCE)

Plan: [plans/2026-07-05_SEQUENCE_long-running-sessions.md](plans/2026-07-05_SEQUENCE_long-running-sessions.md).

- ✅ Phases 0–3 — doc-drift cleanup · reviewer-2.0 6/6 · work-loop-v2 5/5 · `/mb drive` (`drive-autopilot` 7/7, drive-loop superseded) — details in `progress.md`
- ⬜ Phase 4 — parallel execution (`parallel-pipeline` + `parallel-team-execution`, on `mb-fanout.sh`)
- ⬜ Phase 5 — cost-multi-model + dynamic-flow Phase 3 (T13–T14 → master-completion Stages 14–15)
- ⬜ Phase 6 — documentation: "how to use all of this"

## 🔄 In progress — I-086 config-validation-docs (codex remediation Wave 2)

- ✅ Stages 1–2 — validator runtime-block schema, dup-key loader, judge fix
- ⬜ Stage 3–6 — runtime parsers, budget/profile, config split, docs regen

## ⏭ Queued waves

- ⏸ **mb-work-cost-diet** Sprint 2 and Sprint 3 — absorbed 2026-12-13 by [performance-simplification](plans/2026-12-13_fix_performance-simplification.md) (Stages 5 and 7)
- ⏸ **Group `sdd-vision-pipeline`** (G-001, paused): S7/S8/S4/S5 → master-completion Track F; S1/S2/S3/S6/S9 + umbrella stay in [unfinished-work-completion](plans/2026-11-05_feature_unfinished-work-completion.md); live counters — `roadmap.md` § Group
- ⬜ I-084 — [dispatcher-wiring-transports](plans/2026-06-23_feature_dispatcher-wiring-transports.md) (after I-086) · W1 docs — [skill-improvements-anthropic-audit](plans/2026-05-23_feature_skill-improvements-anthropic-audit.md)

Open backlog SSOT: [backlog.md](backlog.md) (hot: cross-agent parity I-045…I-061, harness chain I-095…I-102). See also `roadmap.md`, `status.md`, `traceability.md`, `progress.md`.

<!-- mb-plan:2026-10-07_fix_proportional-effortsprint2-execution-economy.md -->
## proportional-effort · Sprint 2 «экономия исполнения: целевые тесты, тон по модели, замер» — 3/4
- ✅ Stage 1 — Целевой прогон тестов
- ✅ Stage 2 — Пропорциональная проверка в агентах и `/mb work`
- ✅ Stage 3 — Тон по силе модели
- ⬜ Stage 4 — Замер на боевых задачах

<!-- mb-plan:2026-10-09_feature_codex-memory-parity.md -->
## Codex memory and lifecycle completion — 1/4
- ⬜ Stage 1 — Durable model-free Codex session memory
- ✅ Stage 2 — Preserve graph file identity
- ⬜ Stage 3 — Native child context and bounded lifecycle wiring
- ⬜ Stage 4 — Native proof, review and documentation

<!-- mb-plan:2026-12-13_fix_performance-simplification.md -->
## performance-simplification — 13/16
- ✅ Stage 1 — No data loss and no false "done"
- ⬜ Stage 2 — Measure where the time goes and what the skill costs
- ✅ Stage 3 — Rules and prompts fit the model
- ✅ Stage 4 — Context and memory hold only what is current and relevant
- ✅ Stage 5 — Orchestration does what its contract says
- ✅ Stage 6 — Agreeing on requirements takes one to three rounds
- ✅ Stage 7 — Fast track and tool-recorded evidence
- ⬜ Stage 8 — Compare and switch the defaults
- ✅ Stage 9 — A strong model decides how; rules arrive when their phase starts
- ✅ Stage 10 — Review is strong on the full track and never slow for nothing
- ✅ Stage 11 — The Pi runner follows the shared work contract
- ✅ Stage 12 — Tests run once
- ✅ Stage 13 — Base rules apply where they belong
- ✅ Stage 14 — Agreements have a lifetime
- ✅ Stage 15 — Recall finds the agreement that answers the question
- ⬜ Stage 16 — A pilot that measures the skill's effect

<!-- mb-plan:2026-12-20_feature_agent-economy.md -->
## agent-economy — 1/5
- ⬜ Stage 1 — A plan budget that a script enforces
- ✅ Stage 2 — Cheaper implementers, escalation by signal and the short route
- ⬜ Stage 3 — Leaner context
- ⬜ Stage 4 — One-command bookkeeping, fast hooks and no long waits
- ⬜ Stage 5 — Measure on Claude Code and decide

<!-- mb-plan:2026-12-20_feature_agent-economy-hosts.md -->
## agent-economy-hosts — 0/8
- ⬜ Stage 1 — Resolve independent flags without changing existing projects
- ⬜ Stage 2 — Build an offline-first behavioral benchmark before optimizing
- ⬜ Stage 3 — Audit catalog cost and prove reversible skill selection
- ⬜ Stage 4 — Evaluate targeted verification and review convergence separately
- ⬜ Stage 5 — Bind dynamic workflows and progress to Pi, OpenCode and Cursor
- ⬜ Stage 6 — Add two manual quality tools using existing lessons and QA
- ⬜ Stage 7 — Bring Hermes to the level of the other hosts
- ⬜ Stage 8 — Validate effects and report a per-flag decision

<!-- mb-plan:2026-12-20_feature_rule-enforcement.md -->
## rule-enforcement — 1/5
- ⬜ Stage 1 — Every rule names its enforcer, and the test policy is a rule
- ⬜ Stage 2 — `/mb correct` turns a repeated mistake into a check
- ⬜ Stage 3 — The closure Stop hook answers only for its own session
- ⬜ Stage 4 — A started plan does not stop silently
- ✅ Stage 5 — A plan runs to its end by default

<!-- mb-plan:2026-12-20_feature_memory-benchmark.md -->
## memory-benchmark — 0/4
- ⬜ Stage 1 — The harness runs all five combinations
- ⬜ Stage 2 — Two task sets: single issues and chains that need memory
- ⬜ Stage 3 — Pilot and an approved estimate
- ⬜ Stage 4 — Full run and the decision

<!-- mb-plan:2026-12-20_feature_epics.md -->
## epics — 0/3
- ⬜ Stage 1 — One short document for the whole epic
- ⬜ Stage 2 — Only the next slice is detailed
- ⬜ Stage 3 — Drive runs the epic and stops only by exception

<!-- mb-plan:2026-12-20_feature_review-policy.md -->
## review-policy — 0/4
- ⬜ Stage 1 — Review levels chosen by risk
- ⬜ Stage 2 — Two models, one finding list, a judge only when needed
- ⬜ Stage 3 — Code quality without churn, and a record of what review finds
- ⬜ Stage 4 — The implementer ladder as a setting

