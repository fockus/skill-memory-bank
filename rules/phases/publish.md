# Publish phase — commit, push, PR, merge

- A commit needs the affected tests and lint of what changed, not the full suite; quote the tail of the output.
- Affected tests day to day; the full suite (`python3 "$SKILL_DIR"/scripts/mb-evidence.py test --full` on the committed tree, reused while it is unchanged) before a push or PR, as the project's `publish_gate` decides: `block` (default) refuses without that record, `warn` reports it and lets it through, `block-without-ci` blocks only without CI; with no saved choice the gate refuses once and asks you to ask the user and save the answer (AGR-142).
- GitHub merge is opt-in: `bash "$SKILL_DIR"/scripts/mb-config.sh set merge_gate block` (use `MB_PATH` for a global bank; default `off`). After explicit approval, use `python3 "$SKILL_DIR"/scripts/mb-evidence.py merge <PR number> --squash` (or `--merge` / `--rebase`). It needs `test --full` recorded on the PR's exact committed head with a clean code tree (including submodules), and GitHub rejects the request if that SHA changed. No auto-merge or merge queue. The Claude Code Bash hook redirects direct merge commands in the opted-in worktree; use GitHub rulesets and required checks to enforce policy across tools and hosts.
- Stage your own files by path; in a shared tree never `git add -A`; leave foreign hunks alone.
- No destructive git (reset --hard, force-push, mass delete) unless asked; push or open a PR only when the user asked.
- The message says what changed and why; README/CHANGELOG get 1–2 lines.
- `.env`, secrets, CI and infrastructure files stay out unless the user asked for them.
