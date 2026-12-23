---
type: note
tags: [session-memory]
importance: medium
source: session-memory
---

# Implementer turn limit: measure real turn counts before setting a default

- `adapt.max_turns` (AGR-183) was first set to 60; measured implementer turns showed it was far too low for this repository.
- Measured: median 136 requests here (a 122-turn median was cited as decisive); field project median 30, with 3% above 150.
- The default was changed to 150. Turn counts differ widely between projects, so measure before lowering it.
- The setting was decided to be Claude Code only: Pi and OpenCode drop the limit, and docs should say so (the re-check of this fix was requested; its result is not in the log).

---
*Auto-captured by MB session-memory (session 4553c880).*
