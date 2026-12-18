# Orchestrator console — performance-simplification

Plan: plans/2026-12-13_fix_performance-simplification.md (16 stages) · execution workflow · MB_WORK_PARALLEL=1 · Baseline 4fae61d

## Waiting on the owner
- Approve the paid layout-B pilot (EXP-skill-effect § 4 cost estimate): none+head ≈255 credits (p90 381), ≈2.1 h; with baseline ≈441 (p90 643), ≈3.2 h. Owner logs in once: `pilot.sh login`, then `pilot.sh run`.

## Done
- Stages 1, 3–7, 9–15 closed. Verifier findings fixed (Pi fixture, detached Popen test, core 6129 B, done-gates WARN, block drift test).
- Stage 16 build: proxy/relay/internal net, stub run of 3 arms green, isolation check green (no credential, no egress but the proxy), per-arm mounts + row join (closed integrity gap). 45 benchmark tests pass incl. docker.
- CHANGELOG [Unreleased] "Changed defaults" drafted (Stage 8 part).

## Open
- Stage 2 + 16 close together (run 05a281347b004a9d9fb3bfa95d4480a0) after the paid pilot.
- Stage 8 after the pilot: arms into EXP, phase report on 10 real tasks, adapter check.
- Pilot risks: real ChatGPT endpoint unverified (first 400 stops in seconds); token refresh untested; Colima only.

## Decided — owner confirmed 2026-12-14
- AGR-143 lifetime · 144 pilot B · 145 selection guard · 146 merged 030+035 · 147 contract-first opt-in · 148 auto embeddings.
- Registry triage applied; donor plan cancelled. Full suite only before release.

## Commit notes (when the owner says)
- Scoped file list; scripts/mb_work_claims.py goes with mb-work-state.sh/mb-work-slots.sh.
- 2026-12-16: audit fixes 6474a28..c884207 and drive guards ea67749 (AGR-157) pushed to origin/main; bank files of this session left uncommitted (shared with other sessions' edits).

## Next
- claude-native-workflow (plans/2026-12-18_…): 6/6 closed, uncommitted; owner decides commit, install.sh, reviewer for large work here.
- Owner approval → pilot run → Stage 8 → close 2/16 → verify → commit/install on the owner's word.
