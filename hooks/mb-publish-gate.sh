#!/usr/bin/env bash
# mb-publish-gate.sh — the push / PR gate of `mb-evidence.py check publish` (AGR-134, AGR-142).
#
#   PreToolUse Bash (Claude Code)   `git push` / `gh pr create` on HEAD; with no saved mode the
#                                   command is refused once with the question for the agent (--ask).
#   --pre-push <remote> <url>       git pre-push hook (adapters/git-hooks-fallback.sh: Pi, Codex,
#                                   Kilo) → every pushed commit; nobody to ask, so an unset mode is
#                                   the default `block` and the check prints how to change it.
#
# No passing full-suite record for the published tree → `publish_gate=` in <bank>/.mb-config
# decides: block refuses (exit 2 here, exit 1 in pre-push), warn lets it through with one line,
# block-without-ci blocks only without CI. With a record: silent. Only a project with a Memory Bank
# is gated, a plain `git commit` never is. Fail-open: a failure of the check itself allows.

set -uo pipefail

HOOK_DIR="$(cd "$(dirname "$0")" 2>/dev/null && pwd)" || exit 0
EVIDENCE="$HOOK_DIR/../scripts/mb-evidence.py"
{ [ -f "$EVIDENCE" ] && command -v python3 >/dev/null 2>&1; } || exit 0
# shellcheck source=_skill_root.sh
. "$HOOK_DIR/_skill_root.sh" 2>/dev/null || exit 0

# published <dir> <rev> [--ask] — 1 when the publication is refused; the check's lines go to WARN.
WARN=""
published() {
  local top bank rc
  top="$(git -C "$1" rev-parse --show-toplevel 2>/dev/null)" || return 0
  bank="$(mb_hook_resolve_mb_path "$top" 2>/dev/null)" || return 0
  WARN="$(python3 "$EVIDENCE" --dir "$top" --mb "$bank" check publish --rev "$2" ${3:+"$3"} 2>&1 >/dev/null)"
  rc=$?
  [ "$rc" -ne 1 ]
}

if [ "${1:-}" = "--pre-push" ]; then
  refused=0
  # stdin: <local ref> <local sha> <remote ref> <remote sha>; an all-zero local sha is a delete.
  while read -r _ sha _ _; do
    case "$sha" in *[!0]*) published . "$sha" || refused=1 ;; esac
    [ -z "$WARN" ] || printf '%s\n' "$WARN" >&2
  done
  [ "$refused" -eq 0 ] || printf '[MB] push refused: no passing full-suite record for the pushed commit\n' >&2
  exit "$refused"
fi

INPUT="$(cat)"
FIELDS="$(printf '%s' "$INPUT" | python3 -c '
import json, sys
d = json.load(sys.stdin)
print(d.get("cwd") or "")
print((d.get("tool_input") or {}).get("command") or "")' 2>/dev/null)" || exit 0
CWD="$(printf '%s\n' "$FIELDS" | head -n 1)"
CMD="$(printf '%s\n' "$FIELDS" | tail -n +2)"
# Quoted text is data, not a command: `git commit -m "then git push"` is no publication.
BARE="$(printf '%s\n' "$CMD" | sed -e "s/'[^']*'/Q/g" -e 's/"[^"]*"/Q/g')"
# git by name or by path (/usr/bin/git), with any global options before `push`
# (-C <dir>, -c <k=v>, --no-pager, …); `git stash push` is no publication.
PUBLISH='(^|[;&|(]|[[:space:]])(([^[:space:];&|()]*/)?git([[:space:]]+(-[Cc][[:space:]]+[^[:space:]]+|--?[A-Za-z][^[:space:]]*))*[[:space:]]+push|gh[[:space:]]+pr[[:space:]]+create)([[:space:]]|$)'
[[ "$BARE" =~ $PUBLISH ]] || exit 0
case "$BARE" in *--delete*) exit 0 ;; esac

DIR="${CWD:-${CLAUDE_PROJECT_DIR:-$PWD}}"
SUB="$(printf '%s' "$CMD" | tr -d "\"'" | sed -n 's/.*git[[:space:]]\{1,\}-C[[:space:]]\{1,\}\([^[:space:]]\{1,\}\)[[:space:]]\{1,\}push.*/\1/p' | head -n 1)"
case "$SUB" in "") ;; /*) DIR="$SUB" ;; *) DIR="$DIR/$SUB" ;; esac

if published "$DIR" HEAD --ask; then
  [ -n "$WARN" ] || exit 0
  # The mode lets it through: the command runs, the agent sees the warning line.
  MB_WARN="$WARN" python3 -c 'import json, os
print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                         "additionalContext": os.environ["MB_WARN"]}}))' 2>/dev/null
  exit 0
fi
printf '%s\n[MB] publication refused (AGR-142).\n' "$WARN" >&2
exit 2
