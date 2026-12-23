#!/usr/bin/env bash
# mb-coord.sh — read and write the cross-session coordination board without
# loading all of it into context.
#
# Usage:
#   mb-coord.sh active [--tail N] [--mb <path>]
#   mb-coord.sh append --type <FREEZE|LIFT|HANDOVER|ACK|STATUS|BLOCKED|COMMIT> --title <t>
#                      [--track <id>] [--body-file <f>] [--mb <path>]
#   mb-coord.sh tracks --json [--mb <path>]
#   mb-coord.sh compact [--keep-days N] [--min-age N] [--dry-run] [--mb <path>]
#
# Why: `<bank>/COORDINATION.md` used to grow without bound (200 KB /
# 2000 lines in this repo). Every agent was told to "read the board" before
# stages, commits and shared-file edits — i.e. to pay for the whole history to
# learn the three facts it needs. `active` prints those three facts:
#
#   1. active FREEZEs      — a frozen file must not be touched until it is lifted
#   2. HANDOVERs with no ACK — someone is waiting on a receipt
#   3. the last N entries (default 3) verbatim — what just happened
#   + one `board:` line with the totals and the path, for when you must dig.
#
# Entry grammar (canonical, what `append` writes):
#
#   ## <TYPE> · YYYY-MM-DD · <scope/title>
#
# TYPE ∈ FREEZE | LIFT | HANDOVER | ACK | STATUS | BLOCKED | COMMIT. BLOCKED is
# cancelled by a later ACK with the same scope; COMMIT is informational.
# `append --track D3` prefixes the title with `D3: `; `tracks --json` attributes
# entries by that prefix (legacy entries without it are ignored). `scope` is the text after the
# LAST `·`; a LIFT cancels an EARLIER freeze with the same scope, an ACK cancels
# an earlier HANDOVER with the same scope.
#
# Untagged headings (the entire legacy corpus) are STATUS — EXCEPT an entry
# whose body declares a freeze in a **bolded** marker line (`FREEZE REQUEST` or
# `⚠️ FREEZE`), which is reported as a `[legacy]` freeze. Rationale: the one
# freeze in force on this board predates the tag grammar, and a freeze the
# reader never sees invites a `git rebase` that eats another session's work,
# while a freeze reported once too often costs one line. Bold is required
# because prose *referring* to a freeze ("despite the FREEZE REQUEST above")
# is not a declaration. Legacy freezes are never auto-lifted: prose lifts are
# not parsed, so append a tagged `## LIFT · … · <scope>` to clear one.
#
# The board is live state, not a journal. `append` compacts after every write: open items,
# the newest STATUS of each unfinished track and the last MB_COORD_KEEP_LAST entries stay,
# the rest moves verbatim to <bank>/archive/coordination/<YYYY-MM>.md. `active` starts with
# the running tracks from reports/*/team.json; a track whose console (mb-console.sh) is `active`
# keeps its newest STATUS however old it is; a finished track has no STATUS, and the
# contract freeze of a wave ends with its last track. Open items older than
# MB_COORD_STALE_DAYS (7) are tagged `[stale Nd]`.
# Board model: scripts/mb_coord_board.py (one parser for active and compact).
#
# Exit codes:
#   0  printed (including the fail-open "no board" case)
#   1  usage error, or an `append` that could not be published (lock/write)
#
# Env overrides:
#   MB_COORD_LOCK_TIMEOUT   seconds to wait for the append lock (default 10)
#   MB_COORD_LOCK_TTL       seconds before a held lock is stale (default 120)
#   MB_COORD_KEEP_LAST      newest entries that always stay on the board (default 10)
#   MB_COORD_KEEP_DAYS      a session outside /mb team keeps its newest STATUS this long (default 1)
#   MB_COORD_MIN_AGE_DAYS   entries younger than this never leave the board (default 0)
#   MB_COORD_STALE_DAYS     active marks open items older than this stale (default 7)

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"

# shellcheck source=_lib.sh
source "$SCRIPT_DIR/_lib.sh"

LOCK_TIMEOUT="${MB_COORD_LOCK_TIMEOUT:-10}"
LOCK_TTL="${MB_COORD_LOCK_TTL:-120}"
KEEP_DAYS="${MB_COORD_KEEP_DAYS:-1}"

usage() {
  sed -n '2,13p' "$0" | sed 's/^# \{0,1\}//' >&2
}

die() {
  printf '[coord] %s\n' "$1" >&2
  exit 1
}

# Portable mtime (epoch seconds); empty if missing/unknown. GNU-first +
# validate — see scripts/mb-work-progress-append.sh::_mtime.
_mtime() {
  local m
  m="$(stat -c %Y "$1" 2>/dev/null || true)"
  case "$m" in '' | *[!0-9]*) : ;; *)
    printf '%s\n' "$m"
    return 0
    ;;
  esac
  m="$(stat -f %m "$1" 2>/dev/null || true)"
  case "$m" in '' | *[!0-9]*) return 0 ;; *)
    printf '%s\n' "$m"
    return 0
    ;;
  esac
}

# Atomic mkdir lock with owner token (no flock on macOS), mirroring
# scripts/mb-work-progress-append.sh. Breaks a lock older than $ttl.
_lock_acquire() {
  local lock="$1" timeout="$2" ttl="$3" waited=0 age now token
  token="$$-${RANDOM:-0}"
  while true; do
    if mb_mkdir_excl "$lock"; then
      printf '%s' "$token" >"$lock/owner" 2>/dev/null || true
      printf '%s' "$token"
      return 0
    fi
    age="$(_mtime "$lock")"
    if [ -n "$age" ]; then
      now="$(date +%s)"
      if [ "$((now - age))" -gt "$ttl" ]; then
        rm -rf "$lock" 2>/dev/null || true
        continue
      fi
    fi
    if [ "$waited" -ge "$timeout" ]; then
      return 1
    fi
    sleep 1
    waited=$((waited + 1))
  done
}

_lock_release() {
  local lock="$1" token="${2:-}" current
  [ -z "$token" ] && return 0
  current="$(cat "$lock/owner" 2>/dev/null || true)"
  [ "$current" = "$token" ] && rm -rf "$lock" 2>/dev/null || true
  return 0
}

cmd_active() {
  local tail_n=3 mb_arg=""
  while [ $# -gt 0 ]; do
    case "$1" in
      --tail)
        tail_n="${2:-}"
        shift 2
        ;;
      --tail=*)
        tail_n="${1#--tail=}"
        shift
        ;;
      --mb)
        mb_arg="${2:-}"
        shift 2
        ;;
      --mb=*)
        mb_arg="${1#--mb=}"
        shift
        ;;
      *) die "unknown arg for active: $1" ;;
    esac
  done
  case "$tail_n" in '' | *[!0-9]*) die "--tail expects a non-negative integer, got: '$tail_n'" ;; esac

  local bank board
  bank="$(mb_resolve_path "$mb_arg")"
  board="$bank/COORDINATION.md"
  if [ ! -f "$board" ]; then
    # Fail-open: no board = no parallel session = no protocol overhead.
    printf 'no board: %s\n' "$board"
    return 0
  fi

  "${MB_PYTHON:-python3}" "$SCRIPT_DIR/mb_coord_board.py" active "$board" "$tail_n"
}

cmd_append() {
  local type="" title="" body_file="" mb_arg="" track=""
  while [ $# -gt 0 ]; do
    case "$1" in
      --track)
        track="${2:-}"
        shift 2
        ;;
      --track=*)
        track="${1#--track=}"
        shift
        ;;
      --type)
        type="${2:-}"
        shift 2
        ;;
      --type=*)
        type="${1#--type=}"
        shift
        ;;
      --title)
        title="${2:-}"
        shift 2
        ;;
      --title=*)
        title="${1#--title=}"
        shift
        ;;
      --body-file)
        body_file="${2:-}"
        shift 2
        ;;
      --body-file=*)
        body_file="${1#--body-file=}"
        shift
        ;;
      --mb)
        mb_arg="${2:-}"
        shift 2
        ;;
      --mb=*)
        mb_arg="${1#--mb=}"
        shift
        ;;
      *) die "unknown arg for append: $1" ;;
    esac
  done

  case "$type" in
    FREEZE | LIFT | HANDOVER | ACK | STATUS | BLOCKED | COMMIT) : ;;
    *) die "--type must be one of FREEZE|LIFT|HANDOVER|ACK|STATUS|BLOCKED|COMMIT, got: '$type'" ;;
  esac
  [ -n "$title" ] || die "--title is required and must be non-empty"
  if [ -n "$track" ]; then
    [[ "$track" =~ ^[A-Za-z0-9][A-Za-z0-9_-]{0,31}$ ]] || die "--track must match [A-Za-z0-9][A-Za-z0-9_-]{0,31}, got: '$track'"
    title="$track: $title"
  fi

  local body=""
  if [ -n "$body_file" ]; then
    [ -f "$body_file" ] && [ -r "$body_file" ] || die "--body-file '$body_file' is missing or unreadable"
    body="$(cat "$body_file")"
  fi

  local bank board lock
  bank="$(mb_resolve_path "$mb_arg")"
  mkdir -p "$bank" || die "cannot create bank dir '$bank'"
  board="$bank/COORDINATION.md"
  lock="$bank/.coord-append.lock"

  local token=""
  if ! token="$(_lock_acquire "$lock" "$LOCK_TIMEOUT" "$LOCK_TTL")"; then
    # Loud, unlike the progress-append helper: a dropped FREEZE announcement is
    # exactly the failure this board exists to prevent. The caller must know.
    die "could not acquire append lock '$lock' within ${LOCK_TIMEOUT}s — nothing written"
  fi
  HELD_LOCK="$lock" HELD_TOKEN="$token" # globals: the trap runs after the locals are gone
  trap '_lock_release "$HELD_LOCK" "$HELD_TOKEN"' EXIT

  local tmp=""
  tmp="$(mktemp "$bank/.coord.append.XXXXXX")" || die "mktemp failed in '$bank' — nothing written"

  if [ -f "$board" ]; then
    cp -p "$board" "$tmp" || {
      rm -f "$tmp"
      die "could not read existing board — nothing written"
    }
  else
    # shellcheck disable=SC2016  # backticks are literal markdown code-spans in the board header
    {
      printf '# COORDINATION\n\n'
      printf 'Shared working tree — multiple sessions. Read it with `scripts/mb-coord.sh active`;\n'
      printf 'open the full file only when investigating history.\n'
      printf 'Scoped `git add <paths>` only, never `git add -A`. Do not revert another session'"'"'s WIP.\n'
    } >"$tmp"
  fi

  {
    printf '\n## %s · %s · %s\n' "$type" "$(date +%Y-%m-%d)" "$title"
    # `[ -n "$body" ] && printf` as the LAST command of the group makes the
    # group's status 1 on an empty body — a headline-only entry would then be
    # reported as a failed write. Keep the `if`.
    if [ -n "$body" ]; then
      printf '%s\n' "$body"
    fi
  } >>"$tmp" || {
    rm -f "$tmp"
    die "write failed — nothing published"
  }

  mv -f "$tmp" "$board" || {
    rm -f "$tmp"
    die "mv failed — nothing published"
  }

  # The entry is published; compaction is housekeeping and never fails the append.
  "${MB_PYTHON:-python3}" "$SCRIPT_DIR/mb_coord_board.py" compact "$board" "$bank/archive/coordination" \
    "$KEEP_DAYS" --quiet >/dev/null || printf '[coord] warning: auto-compact failed; the entry was written\n' >&2
}

cmd_compact() {
  local keep_days="$KEEP_DAYS" min_age="${MB_COORD_MIN_AGE_DAYS:-0}" dry="" mb_arg=""
  while [ $# -gt 0 ]; do
    case "$1" in
      --keep-days)
        keep_days="${2:-}"
        shift 2
        ;;
      --keep-days=*)
        keep_days="${1#--keep-days=}"
        shift
        ;;
      --min-age)
        min_age="${2:-}"
        shift 2
        ;;
      --min-age=*)
        min_age="${1#--min-age=}"
        shift
        ;;
      --dry-run)
        dry="--dry-run"
        shift
        ;;
      --mb)
        mb_arg="${2:-}"
        shift 2
        ;;
      --mb=*)
        mb_arg="${1#--mb=}"
        shift
        ;;
      *) die "unknown arg for compact: $1" ;;
    esac
  done
  case "$keep_days" in '' | *[!0-9]*) die "--keep-days expects a non-negative integer, got: '$keep_days'" ;; esac
  case "$min_age" in '' | *[!0-9]*) die "--min-age expects a non-negative integer, got: '$min_age'" ;; esac

  local bank board lock token=""
  bank="$(mb_resolve_path "$mb_arg")"
  board="$bank/COORDINATION.md"
  [ -f "$board" ] || {
    printf 'no board: %s\n' "$board"
    return 0
  }
  lock="$bank/.coord-append.lock"
  token="$(_lock_acquire "$lock" "$LOCK_TIMEOUT" "$LOCK_TTL")" ||
    die "could not acquire append lock '$lock' within ${LOCK_TIMEOUT}s — nothing compacted"
  HELD_LOCK="$lock" HELD_TOKEN="$token" # globals: the trap runs after the locals are gone
  trap '_lock_release "$HELD_LOCK" "$HELD_TOKEN"' EXIT
  "${MB_PYTHON:-python3}" "$SCRIPT_DIR/mb_coord_board.py" compact "$board" "$bank/archive/coordination" \
    "$keep_days" "--min-age=$min_age" $dry
}

cmd_tracks() {
  local mb_arg=""
  while [ $# -gt 0 ]; do
    case "$1" in
      --json) shift ;;
      --mb)
        mb_arg="${2:-}"
        shift 2
        ;;
      --mb=*)
        mb_arg="${1#--mb=}"
        shift
        ;;
      *) die "unknown arg for tracks: $1" ;;
    esac
  done
  local bank
  bank="$(mb_resolve_path "$mb_arg")"
  MB_COORD_BOARD="$bank/COORDINATION.md" python3 - <<'PY'
import json
import os
import re

TAG_RE = re.compile(r"^##\s+(FREEZE|LIFT|HANDOVER|ACK|STATUS|BLOCKED|COMMIT)\s+·\s*(.*)$")
TRACK_RE = re.compile(r"^([A-Za-z0-9][A-Za-z0-9_-]{0,31}):\s*(.*)$")

entries = []
board = os.environ["MB_COORD_BOARD"]
if os.path.isfile(board):
    with open(board, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            m = TAG_RE.match(line.rstrip("\n"))
            if not m:
                continue
            parts = [p.strip() for p in m.group(2).split("·")]
            scope = parts[-1]
            tm = TRACK_RE.match(scope)
            entries.append({
                "type": m.group(1),
                "date": parts[0] if len(parts) > 1 else "",
                "scope": scope.casefold(),
                "track": tm.group(1) if tm else None,
                "title": tm.group(2) if tm else scope,
            })

for i, e in enumerate(entries):
    canceller = {"BLOCKED": "ACK", "HANDOVER": "ACK"}.get(e["type"])
    e["open"] = bool(canceller) and not any(
        o["type"] == canceller and o["scope"] == e["scope"] for o in entries[i + 1:]
    )

tracks = {}
for e in entries:
    if e["track"]:
        tracks[e["track"]] = {k: e[k] for k in ("type", "date", "title", "open")}


def opened(kind):
    return [{k: e[k] for k in ("track", "date", "title")} for e in entries if e["type"] == kind and e["open"]]


print(json.dumps({"tracks": tracks, "open_blocked": opened("BLOCKED"), "open_handover": opened("HANDOVER")},
                 separators=(",", ":"), ensure_ascii=False))
PY
}

main() {
  [ $# -gt 0 ] || {
    usage
    exit 1
  }
  local sub="$1"
  shift
  case "$sub" in
    active) cmd_active "$@" ;;
    append) cmd_append "$@" ;;
    tracks) cmd_tracks "$@" ;;
    compact) cmd_compact "$@" ;;
    -h | --help)
      usage
      exit 0
      ;;
    *)
      printf '[coord] unknown subcommand: %s\n' "$sub" >&2
      usage
      exit 1
      ;;
  esac
}

main "$@"
