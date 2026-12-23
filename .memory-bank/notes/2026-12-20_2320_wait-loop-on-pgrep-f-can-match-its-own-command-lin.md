---
type: note
tags: [session-memory]
importance: medium
source: session-memory
---

# Wait loop on pgrep -f can match its own command line and never end

- A shell loop that waits until `pgrep -f run_part.sh` / `pgrep -f bats-exec-suite` returns nothing can match its own command line, because the pattern is part of that text. It then never exits.
- Seen when a teammate was told to wait for background test runs this way; the lead had to stop the wait by message.
- Prefer waiting on a recorded PID or task id, or an explicit "tree is free" message. If `pgrep -f` is unavoidable, use a self-excluding pattern such as `[r]un_part.sh`, and keep the plain string out of the rest of the command.

---
*Auto-captured by MB session-memory (session b3ae3b57).*
