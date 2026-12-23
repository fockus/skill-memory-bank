# claude-skill-memory-bank: Статус проекта

**Current phase:** Memory Bank costs less and helps more (AGR-190…200) — **paused by the owner on 2026-12-23**. On `main` and on GitHub: guards by model level, fast command guards, full-text search over the whole bank, topic pages, the external-model runner; private names are out of the tree (AGR-198).
**Focus:** resume with [plans/2026-12-23_feature_mb-economy-finish.md](plans/2026-12-23_feature_mb-economy-finish.md), Stage 1: green CI and the home-removal gap. No new features before the log measurement of Stage 2.
**Blockers:** нет для текущей работы; действует репо-wide FREEZE на деструктивные git-операции (rebase / `reset --hard` / `checkout .` / whole-tree stash) — см. `COORDINATION.md`.

## Metrics

- VERSION: **5.8.3**; scripts: 42 sh / 9 py; hooks: 10; agents: 17 dispatchable + partials; commands: 24
- Tests (baseline 2026-06-10): pytest 1190 / bats 779, 0 failed — свежие числа по сессиям в `progress.md`
- RAG closure verification 2026-11-25: independent installed-wheel recheck PASS; Bats 4156 passed / 16 skipped; pytest 5219 passed / 22 skipped / 6 timeouts (all six passed on serial rerun). The separate `/mb done` test gate returned red; see the override record in `progress.md`.
- Audit fixes 2026-09-14: R01–R15 закрыты; полный pytest **2614 passed, 1 skipped**, связанные Bats/linters/wheel smoke прошли; независимая проверка 6/6 этапов ([отчёт](reports/2026-09-14_skill-audit-remediation.md)).
- Site: https://fockus.github.io/skill-memory-bank/ · remote: `fockus/skill-memory-bank`
- Last compact: 2026-09-10 (`actualize --strict`, AGR-043 — 10 секций архивировано в `progress.md`)

## Active plans

<!-- mb-active-plans -->
- [2026-05-23] `queued` [2026-05-23_feature_cost-multi-model.md](plans/2026-05-23_feature_cost-multi-model.md) — feature — Cost (multi-model role assignment, S4 of harness-upgrade)
- [2026-05-23] `queued` [2026-05-23_feature_skill-improvements-anthropic-audit.md](plans/2026-05-23_feature_skill-improvements-anthropic-audit.md) — feature — skill-improvements-anthropic-audit
- [2026-05-24] `queued` [2026-05-24_fix_pi-compatibility-remediation.md](plans/2026-05-24_fix_pi-compatibility-remediation.md) — fix — Pi Compatibility Remediation
- [2026-06-23] `in_progress` [2026-06-23_SEQUENCE_codex-remediation.md](plans/2026-06-23_SEQUENCE_codex-remediation.md) — sequence — Execution Sequence — codex/GPT-5.5 remediation (I-082..I-086)
- [2026-06-23] `queued` [2026-06-23_feature_dispatcher-wiring-transports.md](plans/2026-06-23_feature_dispatcher-wiring-transports.md) — feature — Capability Dispatcher Wiring + Transports
- [2026-06-23] `in_progress` [2026-06-23_fix_config-validation-docs.md](plans/2026-06-23_fix_config-validation-docs.md) — fix — Config Validation & Doc Consistency
- [2026-07-05] `in_progress` [2026-07-05_SEQUENCE_long-running-sessions.md](plans/2026-07-05_SEQUENCE_long-running-sessions.md) — sequence-plan — SEQUENCE — Long-running autonomous sessions
- [2026-07-15] `cancelled` [2026-07-15_feature_mb-donor-evolution-v5-4-baseline.md](plans/2026-07-15_feature_mb-donor-evolution-v5-4-baseline.md) — feature — mb-donor-evolution — v5.4.0 Trustworthy Baseline
- [2026-09-05] `queued` [2026-09-05_fix_mb-work-cost-diet-sprint2.md](plans/2026-09-05_fix_mb-work-cost-diet-sprint2.md) — fix — mb-work-cost-diet · Sprint 2 «work-loop-diet»
- [2026-09-05] `queued` [2026-09-05_fix_mb-work-cost-diet-sprint3.md](plans/2026-09-05_fix_mb-work-cost-diet-sprint3.md) — fix — mb-work-cost-diet · Sprint 3 «instruction-diet + гигиена»
- [2026-10-07] [plans/2026-10-07_fix_proportional-effortsprint2-execution-economy.md](plans/2026-10-07_fix_proportional-effortsprint2-execution-economy.md) — fix — proportional-effort · Sprint 2 «экономия исполнения: целевые тесты, тон по модели, замер»
- [2026-10-09] [plans/2026-10-09_feature_codex-memory-parity.md](plans/2026-10-09_feature_codex-memory-parity.md) — Codex memory and lifecycle completion
- [2026-12-13] [plans/2026-12-13_fix_performance-simplification.md](plans/2026-12-13_fix_performance-simplification.md) — fix — performance-simplification
- [2026-12-20] [plans/2026-12-20_feature_agent-economy.md](plans/2026-12-20_feature_agent-economy.md) — feature — agent-economy
- [2026-12-20] [plans/2026-12-20_feature_agent-economy-hosts.md](plans/2026-12-20_feature_agent-economy-hosts.md) — feature — agent-economy-hosts
- [2026-12-20] [plans/2026-12-20_feature_rule-enforcement.md](plans/2026-12-20_feature_rule-enforcement.md) — feature — rule-enforcement
- [2026-12-20] [plans/2026-12-20_feature_memory-benchmark.md](plans/2026-12-20_feature_memory-benchmark.md) — feature — memory-benchmark
- [2026-12-20] [plans/2026-12-20_feature_epics.md](plans/2026-12-20_feature_epics.md) — feature — epics
- [2026-12-20] [plans/2026-12-20_feature_review-policy.md](plans/2026-12-20_feature_review-policy.md) — feature — review-policy
- [2026-12-23] [plans/2026-12-23_feature_mb-economy-finish.md](plans/2026-12-23_feature_mb-economy-finish.md) — feature — mb-economy-finish
<!-- /mb-active-plans -->

## Recently done (last 10)

<!-- mb-recent-done -->
- 2026-12-18 — [plans/done/2026-12-18_refactor_claude-native-workflow.md](plans/done/2026-12-18_refactor_claude-native-workflow.md) — refactor — claude-native-workflow
- 2026-12-13 — [plans/done/2026-10-05_feature_pi-native-integration.md](plans/done/2026-10-05_feature_pi-native-integration.md) — Pi native Memory Bank integration — Implementation Plan
- 2026-11-25 — [plans/done/2026-11-25_feature_bounded-rag-refresh.md](plans/done/2026-11-25_feature_bounded-rag-refresh.md) — feature — bounded-rag-refresh
- 2026-11-25 — [plans/done/2026-11-25_feature_agent-retrieval-routing.md](plans/done/2026-11-25_feature_agent-retrieval-routing.md) — feature — agent-retrieval-routing
- 2026-11-25 — [plans/done/2026-11-24_feature_project-code-rag.md](plans/done/2026-11-24_feature_project-code-rag.md) — feature — project-code-rag
- 2026-11-19 — [plans/done/2026-11-18_feature_master-completion.md](plans/done/2026-11-18_feature_master-completion.md) — feature — master-completion
- 2026-11-19 — [plans/done/2026-09-24_fix_opus55-prompt-fit.md](plans/done/2026-09-24_fix_opus55-prompt-fit.md) — fix — opus55-prompt-fit · скил под Opus 5.5 / Fable 5.1 и любые агенты
- 2026-11-19 — [plans/done/2026-07-28_fix_graph-semantic-adoption.md](plans/done/2026-07-28_fix_graph-semantic-adoption.md) — fix — graph-semantic-adoption
- 2026-11-18 — [plans/done/2026-10-10_feature_mb-team.md](plans/done/2026-10-10_feature_mb-team.md) — `/mb team` — orchestrator-led parallel tracks
- 2026-11-18 — [plans/done/2026-10-09_fix_codex-global-native-hooks.md](plans/done/2026-10-09_fix_codex-global-native-hooks.md) — fix — codex-global-native-hooks
<!-- /mb-recent-done -->

## Roadmap (high level)

См. [roadmap.md](roadmap.md) (порядок волн, ICE-приоритизация) и [backlog.md](backlog.md) (реестр идей + ADR).
