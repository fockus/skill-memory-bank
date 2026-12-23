---
type: note
tags: [session-memory]
importance: medium
source: session-memory
---

# Review-loop gates must track findings by item number, not by model wording

- **Gotcha:** in the `/mb work` fix and re-check loop, a verifier item stayed mandatory only if the model repeated the `must fix:` prefix. Without it, a rejected item could end as `GO_WITH_BACKLOG`.
- **Fix:** the fixer returns `rejected=[{item,reason}]`, the re-check schema carries `item`, and code (`afterRound()` in `workflows/mb-work.js`) decides by number. Downgrading to minor no longer removes the item.
- The same rule applies to `workflows/mb-team-track.js`.
- **Rule:** never make a gate depend on an LLM echoing a marker string. Pass stable IDs and decide in code. Test with stub agents that drop the prefix.

---
*Auto-captured by MB session-memory (session 86bbdd62).*
