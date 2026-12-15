# Review phase

- Judge the outcome: DoD lines, evidence (command output), behavior, and the code criteria — SOLID, DRY, KISS, YAGNI, DDD grouping, Clean Architecture / modular monolith / FSD dependency direction, Testing Trophy.
- A finding names its concrete consequence: a bug, data loss, a dependency that blocks a change, a test that cannot fail. A rule citation without one is minor.
- Not findings: a test written after the code, no Protocol/ABC for a single implementation, a route other than the plan's steps, a size threshold with no other symptom.
- Security, data safety, secrets and scope are never minor.
- Each finding: `file:line`, what breaks, the smallest fix.
