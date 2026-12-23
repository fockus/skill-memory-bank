---
type: note
tags: [session-memory]
importance: medium
source: session-memory
---

# Stale agreement blocks and test-once policy: design decisions from the performance-simplification cycle

- Test policy: run only tests for changed files during work (targeted selection via `scripts/_test_select.sh`); full suite (hours-long here) only before release. A guard reports when a targeted selection covers more than half of the suite (AGR-145).
- Push gate is a per-project setting (block/warn/off). Here it is warn-only; it blocks only when the project has no CI (AGR-142).
- Base rules (SOLID/DDD/etc.) apply to greenfield projects; in existing code, follow the team's approach (AGR-138).
- Plans of 1–3 stages use no Phase/Sprint hierarchy; QA checklists are written with the plan and run after review, only when QA mode is on (AGR-139/140).
- Agreements need a lifetime (standing vs scoped to plan/spec/stage/commit) so stale `mb-agreements` blocks get retired (AGR-143).
- Contract-first is opt-in by default, with a hint for enabling it (AGR-147); embeddings are used automatically if the model is already present, else BM25 (AGR-148).

---
*Auto-captured by MB session-memory (session c4ca58d8).*
