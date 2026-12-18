
# claude-skill-memory-bank — Чеклист

> **Convention.** Short active list only; hard cap ≤100 lines. Detailed history lives in `progress.md`, `roadmap.md`, and `plans/done/`. Commit hashes, test counts and closeouts belong in `progress.md`, not here.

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

<!-- mb-plan:2026-12-18_refactor_claude-native-workflow.md -->
## claude-native-workflow — 6/6
- ✅ Stage 1 — Fewer gates in the team track Workflow
- ✅ Stage 2 — Evidence before a commit
- ✅ Stage 3 — `/mb work` through a Workflow on Claude Code
- ✅ Stage 4 — Thin `/mb drive` loop and `/mb goal`
- ✅ Stage 5 — Shorter instructions
- ✅ Stage 6 — Hook latency

