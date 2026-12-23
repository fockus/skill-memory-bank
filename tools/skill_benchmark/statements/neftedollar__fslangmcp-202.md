check: totalDiagnostics contradicts zero errorCount/warningCount and the payload never explains the gap
## Field evidence

Reported three times in one multi-agent session (#100, comments of 2026-08-16, fslangmcp 0.13.1, reproduced verbatim in separate runs):

- `check(scope=project)` returned `errorCount: 0`, `warningCount: 0`, `diagnosticsFileCount: 0`, empty `diagnostics` — but `totalDiagnostics: 7` (later runs: 4, then 3, once alongside `verdict: clean, escalated: fcs-reanalyze, groundTruth: true`).
- Agents read the unexplained counter as "three hidden findings" and lost time hunting for them. Quote: "Drop the field or explain what it counts."

## Root cause (confirmed at HEAD)

The three numbers are computed from different filters and the payload never states the relationship:

- `errorCount`/`warningCount` — errors+warnings only (`countDiagnosticsBySeverity`, `FcsBridge.fs:2997`).
- `diagnostics`/`files` — filtered by the severity floor (`surfaceFcs`, `FcsBridge.fs:6331`), then capped at 50 (`diagnosticsCap`, `FcsBridge.fs:6302`).
- `totalDiagnostics` — the FULL diagnostic set across ALL severities, including Info/Hidden (call sites `FcsBridge.fs:6447`, `6795`, `~7150-7169`; FSAC fast path counts the full snapshot at `6698-6717`; snippet paths emit it at `3304`, `3398`).

So any project with info/hint-level diagnostics yields `totalDiagnostics > errorCount + warningCount` with nothing in the payload explaining the gap. This was a deliberate fix for #133 (an info-only snapshot used to show diagnostics with `totalDiagnostics: 0`) — the count is correct; the payload is just silent about what it counts.

## Required change (additive only, no field removals or renames)

1. Add `infoCount: int` — full-set tally of severity Info + Hidden diagnostics — to **every** payload that emits `totalDiagnostics` (the shared `build` at `FcsBridge.fs:6285` covers the check scopes; audit the snippet emitters at 3304/3398 and any other `totalDiagnostics` emitter and give them the same field). Invariant: `totalDiagnostics = errorCount + warningCount + infoCount` on every path.
2. Add `belowSeverityFloorCount: int` — diagnostics counted in `totalDiagnostics` but excluded from the `diagnostics` array by the severity floor. This counts ONLY severity-floor exclusions; the 50-item cap is already covered by `diagnosticsTruncated` and must not leak into this number.
3. When `belowSeverityFloorCount > 0`, add `diagnosticsNote: string`: `"<N> diagnostic(s) below the current severity floor are counted in totalDiagnostics but not listed; pass severity=\"all\" to list them."` Emit `null` (or omit) when 0.
4. Update the `check` tool description in `Program.fs` and the check section of `docs/tools-detailed.md` to state the identity in one sentence.

## Tests (CheckTests.fs)

- Reproduce the field shape: a check whose full set contains info/hint diagnostics and zero errors/warnings must now return `infoCount > 0`, matching `belowSeverityFloorCount`, and the note. Prefer factoring the count computation into a pure function if that is what it takes to test the identity without a live FCS run — but at least one integration-level test must go through a real check path.
- Identity test across paths: trusted FCS scope and FSAC fast path both satisfy `totalDiagnostics = errorCount + warningCount + infoCount`.
- Regression: `severity="all"` keeps `belowSeverityFloorCount = 0` and no note.

## Acceptance

- The exact field scenario (zero counts + nonzero totalDiagnostics) is covered by a test asserting the new fields explain the gap.
- All existing tests pass; no existing response field changed shape.
