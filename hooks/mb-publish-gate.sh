#!/usr/bin/env bash
# mb-publish-gate.sh — the push / PR gate of `mb-evidence.py check publish` (AGR-134, AGR-142) and the
# commit gate of `check commit` (AGR-160).
#
#   PreToolUse Bash (Claude Code)   `git commit` → `commit_gate=` in <bank>/.mb-config: observe (default)
#                                   lets it through with one line when the tree has no passing test
#                                   record, block refuses it, off is silent.
#   PreToolUse Bash (Claude Code)   `git push` / `gh pr create` on HEAD; with no saved mode the
#                                   command is refused once with the question for the agent (--ask).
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
case "$INPUT" in *push* | *commit* | *create*) ;; *) exit 0 ;; esac
# Text is data, not a command: a quoted string (`git commit -m "then git push"`) and a here-document body, also
# over several lines. The body of `bash <<EOF` is a command and stays.
FIELDS="$(printf '%s' "$INPUT" | python3 -c '
import json, re, sys
d = json.load(sys.stdin)
cmd = (d.get("tool_input") or {}).get("command") or ""
def body(m):
    return m.group(0) if re.search(r"(^|[\s/;&|(])(ba|z|da|k)?sh\b[^\n]*$", m.group(1)) else m.group(1) + " " + m.group(3) + "\n"
bare = re.sub(r"(?ms)^([^\n]*)<<-?[ \t]*[\x22\x27]?(\w+)[\x22\x27]?([^\n]*)\n.*?^[ \t]*\2\b", body, cmd)
bare = re.sub(r"\x27[^\x27]*\x27|\x22(?:\\.|[^\x22\\])*\x22", "Q", bare, flags=re.S)
print(d.get("cwd") or "", bare, cmd, sep="\x1f")' 2>/dev/null)" || exit 0
CWD="${FIELDS%%$'\x1f'*}"
FIELDS="${FIELDS#*$'\x1f'}"
BARE="${FIELDS%%$'\x1f'*}"
CMD="${FIELDS#*$'\x1f'}"
# git by name or by path (/usr/bin/git), with any global options before `push`
# (-C <dir>, -c <k=v>, --no-pager, …); `git stash push` is no publication.
GIT='([^[:space:];&|()]*/)?git([[:space:]]+(-[Cc][[:space:]]+[^[:space:]]+|--?[A-Za-z][^[:space:]]*))*[[:space:]]+'
PUBLISH="(^|[;&|(]|[[:space:]])(${GIT}push|gh[[:space:]]+pr[[:space:]]+create)([[:space:]]|\$)"
COMMIT="(^|[;&|(]|[[:space:]])${GIT}commit([[:space:]]|\$)"
publish=0 commit=0
[[ "$BARE" =~ $PUBLISH ]] && case "$BARE" in *--delete*) ;; *) publish=1 ;; esac
[[ "$BARE" =~ $COMMIT ]] && commit=1
[ "$publish$commit" != 00 ] || exit 0

DIR="${CWD:-${CLAUDE_PROJECT_DIR:-$PWD}}"
SUB="$(printf '%s' "$CMD" | tr -d "\"'" | sed -nE 's/.*git[[:space:]]+-C[[:space:]]+([^[:space:]]+)[[:space:]]+(push|commit).*/\1/p' | head -n 1)"
case "$SUB" in "") ;; /*) DIR="$SUB" ;; *) DIR="$DIR/$SUB" ;; esac

NOTE=""
if [ "$commit" = 1 ]; then
  allowed "$DIR" commit || { printf '%s\n[MB] commit refused (AGR-160).\n' "$WARN" >&2; exit 2; }
  NOTE="$WARN" WARN=""
fi
if [ "$publish" = 0 ] || allowed "$DIR" publish --rev HEAD --ask; then
  WARN="$NOTE${NOTE:+${WARN:+$'\n'}}$WARN"
  [ -n "$WARN" ] || exit 0
  # The mode lets it through: the command runs, the agent sees the warning line.
  MB_WARN="$WARN" python3 -c 'import json, os
print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                         "additionalContext": os.environ["MB_WARN"]}}))' 2>/dev/null
  exit 0
fi
printf '%s\n[MB] publication refused (AGR-142).\n' "$WARN" >&2
exit 2
