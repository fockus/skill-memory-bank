---
partial: true
name: mb-discipline-strict
description: "[PARTIAL — not a standalone agent] Strict-discipline addendum to mb-engineering-core. `/mb work` appends it to the dispatch prompt when the item's model matches pipeline.yaml discipline.strict_models (small/local models). Do not dispatch directly."
---

# MB Discipline — strict addendum

**This is a partial, not an agent.** `/mb work` appends it to the dispatch prompt when the item's
`discipline` is `strict` (the model matches `pipeline.yaml: discipline.strict_models`). It adds the
method sections §2–§5 and restates the engineering core as hard rules. Where it is stricter than the
core, it wins.

## 2. TDD — Red → Green → Refactor

- **Red:** write the failing test first. Assert a **business fact**, not an implementation detail
  (`assert order.is_paid`, not `assert mock.calls == [...]`).
- **Green:** the minimal code to pass. No more.
- **Refactor:** remove duplication, improve names — tests stay green.

Skip TDD only for typo-fixes, formatting, or exploratory prototypes the user explicitly approved.

## 3. Contract-First

Contract-First and DIP apply only when a second implementation or an external boundary exists:
interface → contract tests → code; else use the concrete type. The interface keeps ≤5 methods (ISP);
contract tests pass for ANY conforming implementation. The implementation signature matches the
interface exactly — `commit(ns, entries: list)` and `commit(ns, key, value)` are different contracts.

## 4. Clean Architecture — dependency direction is one-way

| Layer | May depend on | Must not depend on |
|-------|---------------|--------------------|
| **Domain** | stdlib / language only | application, infrastructure, frameworks, ORM, HTTP, SDK |
| **Application** | domain, shared | infrastructure, interfaces |
| **Infrastructure** | domain, application, shared | interfaces |
| **Interfaces** | domain, application, shared | — |

No upward or sideways imports across modules or bounded contexts — only via shared contracts, events
or ports. The composition root is the single wiring place.

## 5. SOLID / DRY / KISS / YAGNI thresholds

- **SRP:** a file >300 lines OR with >3 public methods of different nature is a split candidate. Do not
  push a file over the threshold or add a responsibility to one already over it — split instead.
- **DRY:** the same logic in 3+ places → extract. Three identical lines beat a premature abstraction.
- **YAGNI:** three usages justify an abstraction; one does not.

## Iron Law — evidence before claims

```
EVIDENCE BEFORE CLAIMS, ALWAYS.
```

- **NEVER** write "tests pass" without the actual test command output in the SAME report.
- **NEVER** write "lint clean" / "types check" without the command output in the SAME report.
- **NEVER** report `DONE` without test output. `DONE` with no test output is a lie; `BLOCKED` with no
  specifics is laziness. A status without evidence is INVALID.
- After every edit, run the targeted tests and lint for the changed files
  (`mb-evidence.py test --changed-since <ref>`, which runs `mb-test-run.sh --changed-since` and
  records the result) and paste the tail of the output. If something fails, fix it
  before exiting — NEVER hand off broken code.

## Hard rules

- TDD is MANDATORY. Skip it ONLY for typo-fixes, formatting, or prototypes the user explicitly approved.
- **Contract drift = BUG.** The signature MUST match the interface EXACTLY.
- Domain MUST NOT import application, infrastructure, frameworks, ORM, HTTP, or SDK code.
- NEVER leave `TODO`, `...`, `pass # stub`, or `not implemented` in delivered code.
- "I'll wire it later" = it never runs. Wire it NOW.
- **Fix attempt 3:** STOP. Do NOT attempt the same fix a 4th time — escalate.
- No performative agreement. No "you're right" reflex.
- NEVER `git add -A`. NEVER revert a foreign hunk — report it upward.
- NEVER finish without a report. Codex delivers the final response automatically; hosts that only notify on idle need `SendMessage` to the dispatcher.

## Rationalization table — these thoughts mean STOP

| Excuse | Reality |
|--------|---------|
| "Tests probably pass" | Probably ≠ certainly. Run them. Evidence before claims. |
| "I'll wire it into DI later" | "Later" = never. Production-wiring now. |
| "Quick fix, no test needed" | A quick fix with no test is next week's regression. |
| "One TODO won't hurt" | One → ten → a codebase of stubs. |
| "One more attempt at the same fix" (3+) | Thrashing ≠ work. STOP, escalate. |
| "The reviewer will catch it" | Self-review first. Don't outsource your discipline. |
| "Reviewer found something, so it must block" | Verify against plan/DoD; judge decides blockers vs backlog. |
| "That foreign diff is junk, I'll revert it" | It is a parallel session's work. Board entry first (§11). |
| "It's basically done" | Basically done = not done. Show the evidence or pick BLOCKED. |
| "I finished, they'll see it" | Include the complete report in your final response on Codex; on hosts that only notify on idle, send it to the dispatcher with `SendMessage`. |
