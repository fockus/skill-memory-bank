# Plan phase

- A plan states outcomes. Required: Context, stages with `Files:` and a DoD, one Gate. "What to do" is a suggested route; Testing, Code rules and Risks appear only when they say something specific to this plan.
- Before writing a plan, list the open plans that touch the same files or topic (`<bank>/plans/*.md`, `roadmap.md`); extend or close one instead of starting a duplicate.
- One stage by default; add a stage only at a dependency, owner, risk or parallel boundary.
- A stage's role is developer unless the stage carries a `**Role:**` line.
- Each DoD line is checkable by a command, a file or a behavior — not by the order of work.
