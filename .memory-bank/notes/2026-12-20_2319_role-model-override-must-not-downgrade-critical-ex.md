---
type: note
tags: [session-memory]
importance: medium
source: session-memory
---

# Role model override must not downgrade critical (extra) work

- **Gotcha:** `roles.<role>.model` in `pipeline.yaml` could silently move `extra` work to a weaker model, against AGR-183/AGR-184 (critical work starts on premium). The review found this in both commands.
- **Rule:** in `/mb team` and Claude Code `/mb work`, a role model weaker than premium does not replace premium on `extra` work.
- **Fix direction:** compare model strength in `scripts/mb_work_models.py` (`strength` / `weaker`), moved out of `mb_pipeline_adopt.py`, so there is one shared ranking.
- **Apply:** check every new model-override path against the `extra` tier, not only the default tiers.

---
*Auto-captured by MB session-memory (session 27768638).*
