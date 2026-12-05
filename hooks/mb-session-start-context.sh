#!/usr/bin/env bash
# sessionStart hook: auto-inject Memory Bank context into Cursor system prompt.
#
# Cursor sessionStart may return:
#   {"additional_context": "..."}
#
# Fail-open: missing jq, missing workspace, missing .memory-bank/, or errors → {}

set -eu

if [ "${MB_AUTOLOAD_CONTEXT:-on}" = "off" ]; then
  echo '{}'
  exit 0
fi

if ! command -v jq >/dev/null 2>&1; then
  echo '{}'
  exit 0
fi

INPUT=$(cat || true)
WORKSPACE=$(printf '%s' "$INPUT" | jq -r '.workspace_roots[0] // empty' 2>/dev/null || true)
if [ -z "$WORKSPACE" ]; then
  echo '{}'
  exit 0
fi

HOOK_DIR=$(cd "$(dirname "$0")" 2>/dev/null && pwd)
# shellcheck source=hooks/_skill_root.sh
. "$HOOK_DIR/_skill_root.sh"

MB=""
if hit="$(mb_hook_resolve_mb_path "$WORKSPACE" 2>/dev/null || true)" && [ -n "$hit" ]; then
  MB="$hit"
fi
if [ -z "$MB" ] || [ ! -d "$MB" ]; then
  echo '{}'
  exit 0
fi
MB_U="$(mb_hook_user_dir "$MB" 2>/dev/null || printf %s "$MB")"

CONTEXT="[MEMORY BANK: ACTIVE]\n\n"

# Strip complete spans before line selection can discard their delimiters.
public_source() {
  "${MB_PYTHON:-python3}" - "$HOOK_DIR/.." "$1" 2>/dev/null <<'PY' || true
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from memory_bank_skill.private import strip_private
try:
    sys.stdout.write(strip_private(Path(sys.argv[2]).read_text(encoding="utf-8"))[0])
except (OSError, UnicodeError):
    sys.exit(1)
PY
}

# Stale managed project blocks (I-251) — same one-line hint / MB_AUTO_REFRESH=on
# refresh as the Claude Code SessionStart hook.
MB_LIB="$HOOK_DIR/../adapters/_lib_agents_md.sh"
[ -f "$MB_LIB" ] || MB_LIB="$HOME/.cursor/skills/memory-bank/adapters/_lib_agents_md.sh"
if [ -f "$MB_LIB" ]; then
  # shellcheck source=../adapters/_lib_agents_md.sh
  blocks_hint="$(. "$MB_LIB" && mb_project_blocks_hint "$WORKSPACE" 2>/dev/null)" || blocks_hint=""
  [ -z "$blocks_hint" ] || CONTEXT+="${blocks_hint}\n\n"
fi

# ── Core-file cap notice (AGR-043) ──
# One line, only when a core registry is over its cap. Placed right after the
# banner so it survives the 2500-byte truncation below. Fail-open: a missing or
# erroring mb-core-cap.sh adds nothing (the script itself is the gate, not this).
CAP_SH="$HOOK_DIR/../scripts/mb-core-cap.sh"
if [ -f "$CAP_SH" ]; then
  cap_report=""
  cap_rc=0
  cap_report="$(bash "$CAP_SH" check --mb "$MB" 2>/dev/null)" || cap_rc=$?
  if [ "$cap_rc" -eq 1 ] && [ -n "$cap_report" ]; then
    s_n="$(printf '%s' "$cap_report" | sed -E 's/.*status_lines=([0-9]+).*/\1/')"
    s_c="$(printf '%s' "$cap_report" | sed -E 's/.*status_cap=([0-9]+).*/\1/')"
    c_n="$(printf '%s' "$cap_report" | sed -E 's/.*checklist_lines=([0-9]+).*/\1/')"
    c_c="$(printf '%s' "$cap_report" | sed -E 's/.*checklist_cap=([0-9]+).*/\1/')"
    CONTEXT+="[core-cap] status.md ${s_n}/${s_c}, checklist.md ${c_n}/${c_c} — /mb update --strict\n\n"
  fi
fi

if [ -f "$MB_U/status.md" ]; then
  CONTEXT+="## status.md\n$(public_source "$MB_U/status.md" | head -30)\n\n"
fi

if [ -f "$MB_U/checklist.md" ]; then
  unfinished=$(public_source "$MB_U/checklist.md" | grep -E '^- \[ \]' | head -10 || true)
  if [ -n "$unfinished" ]; then
    CONTEXT+="## checklist (unfinished)\n${unfinished}\n\n"
  fi
fi

if [ -f "$MB_U/roadmap.md" ]; then
  roadmap_hint=$(public_source "$MB_U/roadmap.md" | grep -E '^(## Now|## Next|_None\.)' | head -5 || true)
  if [ -n "$roadmap_hint" ]; then
    CONTEXT+="## roadmap\n${roadmap_hint}\n\n"
  fi
fi

# ── Handoff capsule (handoff-v2 §4 "SessionStart consumption") ──
# If a handoff capsule exists AND it is newer than the most recent progress.md
# entry, PREPEND its body (truncated) ahead of everything above so the next
# session restores from a fresh capsule instead of stale progress. Otherwise
# the existing fallback context is used unchanged.
HANDOFF_LATEST="$MB/handoff/latest.md"
HANDOFF_CAP=1500
if [ -f "$HANDOFF_LATEST" ]; then
  # Portable mtime (epoch seconds) of the capsule — must be strictly numeric.
  # GNU `stat -f %m` interprets the format string as a FILE path and may print
  # '?' (exit 0) instead of an epoch, so we validate the result and fall through
  # to the GNU form when it is not a plain integer.
  capsule_mtime=""
  _bsd_mtime=$(stat -f %m "$HANDOFF_LATEST" 2>/dev/null || true)
  if printf '%s' "$_bsd_mtime" | grep -qE '^[0-9]+$'; then
    capsule_mtime="$_bsd_mtime"
  else
    _gnu_mtime=$(stat -c %Y "$HANDOFF_LATEST" 2>/dev/null || true)
    if printf '%s' "$_gnu_mtime" | grep -qE '^[0-9]+$'; then
      capsule_mtime="$_gnu_mtime"
    fi
  fi
  capsule_mtime="${capsule_mtime:-0}"

  # Epoch (UTC midnight) of the MOST RECENT `## YYYY-MM-DD` heading in
  # progress.md.  progress.md is OLDEST-FIRST (newest appended at the bottom),
  # so `head -1` returns the OLDEST date — wrong.  Sort all heading dates
  # lexicographically descending (`sort -r`) and take the first to get the MAX.
  # A heading may carry a trailing parenthetical, e.g. `## 2026-06-07 (topic)`.
  last_progress_epoch=0
  if [ -f "$MB_U/progress.md" ]; then
    last_date=$(public_source "$MB_U/progress.md" | grep -oE '^## [0-9]{4}-[0-9]{2}-[0-9]{2}' \
      | sed -E 's/^## //' | sort -r | head -1 || true)
    if [ -n "$last_date" ]; then
      # BSD date (-j -f) then GNU date (-d); fall back to 0 on parse failure.
      last_progress_epoch=$(date -u -j -f '%Y-%m-%d' "$last_date" +%s 2>/dev/null \
        || date -u -d "$last_date" +%s 2>/dev/null || echo 0)
    fi
  fi

  if [ "$capsule_mtime" -gt "$last_progress_epoch" ]; then
    # jq slices by character: `head -c` could cut a multibyte character in half.
    capsule_body=$(public_source "$HANDOFF_LATEST" | jq -Rrs --argjson n "$HANDOFF_CAP" '.[:$n]' 2>/dev/null || true)
    if [ -n "$capsule_body" ]; then
      CONTEXT="[MEMORY BANK: ACTIVE]\n\n## Handoff capsule (fresh — restored from PreCompact)\n${capsule_body}\n\n${CONTEXT#\[MEMORY BANK: ACTIVE\]\\n\\n}"
      echo "[mb] using fresh handoff capsule" >&2
    fi
  fi
fi

# Hard cap (2500 characters) to avoid blowing the context window on large banks; jq counts
# characters in any locale, where bash's ${CONTEXT:0:N} counts bytes under LC_ALL=C.
# stdin, not --arg: one long status line would pass the exec argument limit (E2BIG).
printf '%s' "$CONTEXT" | jq -Rs '{additional_context: .[:2500]}'
