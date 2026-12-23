---
type: note
tags: [session-memory]
importance: medium
source: session-memory
---

# Benchmark admission: never mix verdicts from different emulation backends

- Task admission (reference passes / empty fails) depends on the amd64 emulation backend in Colima: QEMU and Rosetta give different verdicts.
- Rosetta is not strictly better: 11 of 22 QEMU-rejected tasks recovered (Swift, OCaml, Haskell, C#, F#), while others (e.g. Julia `flexichains.jl-229`) passed under QEMU but failed under Rosetta on package precompilation.
- Root cause of the confusion: stitching verdicts from two catalogs into one set. Fix: one authoritative record (`admitrosetta/controls/admit.json`, `backends: ['rosetta']`) with a guard that rejects more than one backend; the old QEMU slice stays historical (AGR-153).
- Gotcha: restarting the Colima VM (to enable Rosetta) drops the docker socket, so a concurrent recheck returns `error` rather than a real verdict.
- Gotcha: `pilot.sh admitted` filters the record by `PILOT_TASKS` (defaults to the 3 pilot tasks), so substituting its output into `PILOT_TASKS` silently shrinks a paid run to 3 tasks instead of 19. A subcommand that feeds a selector must not be filtered by that same selector.

---
*Auto-captured by MB session-memory (session eb025fe8).*
