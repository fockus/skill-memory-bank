---
type: note
tags: [session-memory]
importance: medium
source: session-memory
---

# Long test runs inside a subagent expire its prompt cache

- A subagent's prompt cache lives about 5 minutes. A 7–10 minute command (usually tests) makes the next request rewrite the whole context, at about 12x the cache-read price.
- **Policy (AGR-177):** the implementer runs only the selected tests, in one command at the end of the stage. The full suite runs once before the PR, from a script outside the model.
- Test/code order is free by default, but a new test must fail on the base code, checked by the tool. Test-first remains an opt-in project setting.

---
*Auto-captured by MB session-memory (session 86bbdd62).*
