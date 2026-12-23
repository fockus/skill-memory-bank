#!/usr/bin/env bash
# mb-publish-gate.sh — the push / PR gate of `mb-evidence.py check publish` (AGR-134, AGR-142) and the
# commit gate of `check commit` (AGR-160) and the opt-in Bash merge route (AGR-166).
#
#   PreToolUse Bash (Claude Code)   `git commit` → `commit_gate=` in <bank>/.mb-config: observe (default)
#                                   lets it through with one line when the tree has no passing test
#                                   record, block refuses it, off is silent.
#   PreToolUse Bash (Claude Code)   `git push` / `gh pr create` on HEAD; with no saved mode the
#                                   command is refused once with the question for the agent (--ask).
#   PreToolUse Bash (Claude Code)   direct `gh pr merge` or REST merge → with merge_gate=block,
#                                   use `mb-evidence.py merge`, which verifies the PR head SHA.
#   --pre-push <remote> <url>       git pre-push hook (adapters/git-hooks-fallback.sh: Pi, Codex,
#                                   Kilo) → every pushed commit; nobody to ask, so an unset mode is
#                                   the default `block` and the check prints how to change it.
#
# No passing full-suite record for the published tree → `publish_gate=` in <bank>/.mb-config
# decides: block refuses (exit 2 here, exit 1 in pre-push), warn lets it through with one line,
# block-without-ci blocks only without CI. With a record: silent. Only a project with a Memory Bank
# is gated. Fail-open: a failure of the check itself allows.

set -uo pipefail

HOOK_DIR="$(cd "$(dirname "$0")" 2>/dev/null && pwd)" || exit 0
EVIDENCE="$HOOK_DIR/../scripts/mb-evidence.py"
{ [ -f "$EVIDENCE" ] && command -v python3 >/dev/null 2>&1; } || exit 0
# shellcheck source=_skill_root.sh
. "$HOOK_DIR/_skill_root.sh" 2>/dev/null || exit 0

# allowed <dir> <check args…> — 1 when the check refuses; its lines go to WARN.
WARN=""
allowed() {
  local top bank rc
  top="$(git -C "$1" rev-parse --show-toplevel 2>/dev/null)" || return 0
  bank="$(mb_hook_resolve_mb_path "$top" 2>/dev/null)" || return 0
  shift
  WARN="$(python3 "$EVIDENCE" --dir "$top" --mb "$bank" check "$@" 2>&1 >/dev/null)"
  rc=$?
  [ "$rc" -ne 1 ]
}

if [ "${1:-}" = "--pre-push" ]; then
  refused=0
  # stdin: <local ref> <local sha> <remote ref> <remote sha>; an all-zero local sha is a delete.
  while read -r _ sha _ _; do
    case "$sha" in *[!0]*) allowed . publish --rev "$sha" || refused=1 ;; esac
    [ -z "$WARN" ] || printf '%s\n' "$WARN" >&2
  done
  [ "$refused" -eq 0 ] || printf '[MB] push refused: no passing full-suite record for the pushed commit\n' >&2
  exit "$refused"
fi

INPUT="$(cat)"
# Every Bash call comes through here: leave before the first python when no gated word is in it.
case "$INPUT" in *push* | *commit* | *create* | *[Mm]erge* | *graphql*) ;; *) exit 0 ;; esac
CALLS="$(printf '%s' "$INPUT" | python3 "$HOOK_DIR/lib/git_commands.py" 2>/dev/null)" || exit 0
[ -n "$CALLS" ] || exit 0

# Every call is checked in its own repository (`git -C a commit && git -C b push`).
NOTES=""
while IFS=$'\t' read -r kind dir; do
  case "$kind" in
    commit)
      allowed "$dir" commit || { printf '%s\n[MB] commit refused (AGR-160).\n' "$WARN" >&2; exit 2; }
      ;;
    merge)
      allowed "$dir" merge-route || { printf '%s\n' "$WARN" >&2; exit 2; }
      ;;
    publish)
      allowed "$dir" publish --rev HEAD --ask || { printf '%s\n[MB] publication refused (AGR-142).\n' "$WARN" >&2; exit 2; }
      ;;
  esac
  [ -z "$WARN" ] || NOTES="$NOTES${NOTES:+$'\n'}$WARN"
done <<<"$CALLS"
[ -n "$NOTES" ] || exit 0
# The mode lets it through: the command runs, the agent sees the warning lines.
MB_WARN="$NOTES" python3 -c 'import json, os
print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                         "additionalContext": os.environ["MB_WARN"]}}))' 2>/dev/null
exit 0
