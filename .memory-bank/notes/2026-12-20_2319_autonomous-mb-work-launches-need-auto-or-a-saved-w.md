---
type: note
tags: [session-memory]
importance: medium
source: session-memory
---

# Autonomous /mb work launches need --auto, or a saved work_pause stops them

- **Gotcha:** `/mb work` runs a plan to the end by default (AGR-180), but a saved `work_pause: stage` still pauses any launch that does not override it.
- **Found in review:** the Claude Code launch command in `commands/drive.md` had no `--auto`, so an unattended drive was exposed to that saved setting.
- **Apply:** when adding a persistent pause or interaction setting, audit all programmatic launchers (`drive`, workflows, other hosts) for an explicit override flag (`--auto` versus `--step`).

---
*Auto-captured by MB session-memory (session 27768638).*
