# Publish phase — commit, push, PR

- A commit needs the affected tests and lint of what changed, not the full suite; quote the tail of the output.
- Affected tests day to day; the full suite (`python3 "$SKILL_DIR"/scripts/mb-evidence.py test --full` on the committed tree, reused while it is unchanged) before a push or PR, as the project's `publish_gate` decides: `block` (default) refuses without that record, `warn` reports it and lets it through, `block-without-ci` blocks only without CI; with no saved choice the gate refuses once and asks you to ask the user and save the answer (AGR-142).
- Stage your own files by path; in a shared tree never `git add -A`; leave foreign hunks alone.
- No destructive git (reset --hard, force-push, mass delete) unless asked; push or open a PR only when the user asked.
- The message says what changed and why; README/CHANGELOG get 1–2 lines.
- `.env`, secrets, CI and infrastructure files stay out unless the user asked for them.
