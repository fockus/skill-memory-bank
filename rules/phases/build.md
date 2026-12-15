# Build phase — what good code looks like here

New code and modules follow these criteria; an edit inside existing code follows that code's conventions (naming, layering, test style); SOLID, DRY, KISS, YAGNI apply everywhere. Precedence: project rule files (`RULES.md`, the rules profile — `/mb rules`) over existing code conventions over these defaults. Reviewers apply them: a violation with a concrete consequence is a finding. Not gates: the order of test and code, interface first, a size threshold with no other symptom.

<!-- mb-build-rules:start -->
- SOLID: one reason to change per module, narrow interfaces, inversion at real boundaries; >300 lines or >5 interface methods = split candidate
- DRY: the same logic in 3+ places → extract; three identical lines beat a premature abstraction
- KISS: the simplest working solution wins
- YAGNI: no code, flags or config for imagined needs
- No placeholders: no TODO, `...` or pseudocode; code is copy-paste ready (stubs only behind a feature flag)
- Fix the root cause, not the symptom: check every caller and fix once in the shared path
- Never simplify away trust-boundary validation, security, or error handling that prevents data loss
- Modular monolith: modules talk only via public APIs; no cross-module internals or tables
- Clean Architecture: Infra → App → Domain, never backward; Domain has 0 external deps
- FSD (frontend): app→pages→widgets→features→entities→shared; imports only downward
- DDD folders: group by bounded context in every layer; no flat dump, no single-file folders
- Testing Trophy: integration > unit > e2e; mock only external boundaries; >5 mocks → integration test
- Tests check behavior, not lines: test_<what>_<condition>_<result>, AAA; no mock-tests of glue, config or external SDK calls
- No new documents unless asked; README/CHANGELOG get 1–2 lines
<!-- mb-build-rules:end -->

A repeated mistake is closed by a check in code or a test, not by stronger wording. Full text: `rules/RULES.md` § Architecture, § SOLID, § Tests.
