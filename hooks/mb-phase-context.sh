#!/usr/bin/env bash
# mb-phase-context.sh — add the rules of a work phase to the context when the phase starts.
#
#   PreToolUse Edit|Write|MultiEdit|NotebookEdit → rules/phases/build.md (first file edit)
#   PreToolUse Bash `git commit|git push|gh pr create` → rules/phases/publish.md (the push/PR
#     refusal without a full-suite record is hooks/mb-publish-gate.sh, not this hook)
#   UserPromptSubmit `/mb plan`, `/plan` or plan mode → rules/phases/plan.md
#   UserPromptSubmit `/mb review|verify`, `/review` → rules/phases/review.md
#   SessionStart:compact `--reset` → every phase is shown again after a compaction
#
# Once per phase per session (per subagent when the payload names one). The build rules
# between the mb-build-rules markers are the catalog defaults; with a rules profile (user
# or project), or in a project without a Memory Bank (AGR-138: no architecture defaults,
# only the principles and "match the existing code"), they are replaced by the effective
# lines (`mb-rules.sh render --phase=build`).
# Only for a model of the strict level (scripts/mb-guard-level.sh; a payload without `model` counts as
# strict): a strong model has these rules in its Key rules block already.
# Fail-open: any failure prints `{}` and exits 0; nothing here ever blocks a tool.
# Hosts without this hook keep the build rules inline in their Key rules block.

set -uo pipefail

_silent() { printf '{}\n'; exit 0; }

[ -n "${MB_CAPTURE_SUBPROCESS:-}" ] && _silent

HOOK_DIR="$(cd "$(dirname "$0")" 2>/dev/null && pwd)" || _silent
SKILL_ROOT="$(cd "$HOOK_DIR/.." 2>/dev/null && pwd)" || _silent
PHASES_DIR="$SKILL_ROOT/rules/phases"
STATE_DIR="${MB_PHASE_STATE_DIR:-${TMPDIR:-/tmp}/mb-phase-context-$(id -u 2>/dev/null || echo 0)}"

# SessionStart:compact — no stdin read (a SessionStart hook blocking on `cat` hangs
# `claude --resume` on macOS). The session id is unknown here, so every marker goes.
if [ "${1:-}" = "--reset" ]; then
  rm -f "$STATE_DIR"/*.phase 2>/dev/null || true
  _silent
fi

INPUT="$(cat)"
[ -n "$INPUT" ] || _silent

# _field NAME — a top-level string field of the hook payload (no jq needed).
_field() {
  printf '%s' "$INPUT" | tr '\n' ' ' \
    | sed -n "s/.*\"$1\"[[:space:]]*:[[:space:]]*\"\([^\"]*\)\".*/\1/p" | head -n 1
}

EVENT="$(_field hook_event_name)"
TOOL="$(_field tool_name)"
PHASE=""
case "$EVENT:$TOOL" in
  PreToolUse:Edit | PreToolUse:Write | PreToolUse:MultiEdit | PreToolUse:NotebookEdit) PHASE=build ;;
  PreToolUse:Bash)
    # Inside the command string only: a description that mentions a commit starts no phase,
    # or the reminder would be spent before the real commit.
    printf '%s' "$INPUT" | grep -qE '"command"[[:space:]]*:[[:space:]]*"([^"\\]|\\.)*(git[[:space:]]+(-C[[:space:]]+[^[:space:]]+[[:space:]]+)?(commit|push)|gh[[:space:]]+pr[[:space:]]+create)' \
      && PHASE=publish ;;
  UserPromptSubmit:*)
    if [ "$(_field permission_mode)" = plan ] \
      || printf '%s' "$INPUT" | grep -qE '"prompt"[[:space:]]*:[[:space:]]*"[[:space:]]*/(mb[[:space:]]+)?plan([[:space:]"\\]|$)'; then
      PHASE=plan
    elif printf '%s' "$INPUT" | grep -qE '"prompt"[[:space:]]*:[[:space:]]*"[[:space:]]*/(mb[[:space:]]+)?(review|verify)([[:space:]"\\]|$)'; then
      PHASE=review
    fi ;;
esac
[ -n "$PHASE" ] || _silent
[ -f "$PHASES_DIR/$PHASE.md" ] || _silent

CWD="$(_field cwd)"
[ -n "$CWD" ] || CWD="${CLAUDE_PROJECT_DIR:-$PWD}"
LEVEL="$(bash "$SKILL_ROOT/scripts/mb-guard-level.sh" "$(_field model)" "${MB_PATH:-$CWD/.memory-bank}" 2>/dev/null)" || LEVEL=strict
[ "$LEVEL" = strict ] || _silent

SESSION="$(_field agent_id)"
[ -n "$SESSION" ] || SESSION="$(_field session_id)"
[ -n "$SESSION" ] || SESSION="${CLAUDE_SESSION_ID:-$(date +%Y%m%d 2>/dev/null || echo day)}"
SESSION="$(printf '%s' "$SESSION" | tr -c 'A-Za-z0-9_-' '_')"
mkdir -p "$STATE_DIR" 2>/dev/null || _silent
MARKER="$STATE_DIR/$SESSION.$PHASE.phase"
[ -e "$MARKER" ] && _silent
# The marker is written before the output: a failed write means silence, never a repeat.
{ : > "$MARKER"; } 2>/dev/null || _silent
find "$STATE_DIR" -maxdepth 1 -name '*.phase' -mmin +1440 -delete 2>/dev/null || true

TEXT="$(cat "$PHASES_DIR/$PHASE.md")"
if [ "$PHASE" = build ]; then
  # Effective lines only when a profile or a missing local bank can change them; the defaults
  # need no python. MB_AGENT lets the renderer find a global-storage bank in the registry.
  BANK="${MB_PATH:-$CWD/.memory-bank}"
  case "$BANK" in /*) ;; *) BANK="$CWD/$BANK" ;; esac
  if [ ! -d "$BANK" ] || [ -f "$HOME/.claude/memory-bank/rules-profile.json" ] \
    || [ -f "$BANK/rules-profile.json" ]; then
    LINES="$(cd "$CWD" 2>/dev/null && MB_AGENT="${MB_AGENT:-claude-code}" \
      bash "$SKILL_ROOT/scripts/mb-rules.sh" render --phase=build 2>/dev/null)" || LINES=""
    if [ -n "$LINES" ]; then
      TEXT="$(printf '%s\n' "$TEXT" | MB_LINES="$LINES" awk '
        /<!-- mb-build-rules:start -->/ { print; print ENVIRON["MB_LINES"]; skip = 1; next }
        /<!-- mb-build-rules:end -->/ { skip = 0 }
        !skip { print }')"
    fi
  fi
fi

PY="${PYTHON:-python3}"
command -v "$PY" >/dev/null 2>&1 || _silent
MB_PHASE_TEXT="$TEXT" MB_PHASE_EVENT="$EVENT" "$PY" -c '
import json, os
print(json.dumps({"hookSpecificOutput": {"hookEventName": os.environ["MB_PHASE_EVENT"],
                                         "additionalContext": os.environ["MB_PHASE_TEXT"]}}, ensure_ascii=False))
' 2>/dev/null || _silent
exit 0
