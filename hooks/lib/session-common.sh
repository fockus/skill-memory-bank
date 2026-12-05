# shellcheck shell=bash
# session-common.sh — shared helpers for the MB session-memory subsystem.
# Sourced by mb-session-turn.sh / mb-session-end.sh / mb-session-start.sh / mb-recall.sh.
# Defines functions only — no side effects on source. Do NOT `set -u` here (sourced into bats).

# Keep session history and semantic recall on the same bank as lifecycle guards.
sc_resolve_mb() (
  local dir="${1:-$PWD}" hook_dir agent="${MB_AGENT:-claude-code}"
  [ -d "$dir" ] || dir="$PWD"
  hook_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)" || return 0
  # shellcheck source=hooks/_skill_root.sh
  . "$hook_dir/_skill_root.sh" || return 0
  # Codex/Cursor/Pi adapters set MB_AGENT; copied Claude hooks do not.
  MB_AGENT="$agent" mb_hook_resolve_mb_path "$dir" || true
)

# Personal dir of the current user (<mb>/users/<nick> in a multi-user bank), else <mb>.
sc_user_dir() (
  local hook_dir
  hook_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)" || { printf '%s\n' "$1"; exit 0; }
  # shellcheck source=hooks/_skill_root.sh
  . "$hook_dir/_skill_root.sh" || { printf '%s\n' "$1"; exit 0; }
  HOOK_DIR="$hook_dir" mb_hook_user_dir "$1"
)

# Build the per-session file path: <mb>/session/<date>_<hhmm>_<sid8>.md
sc_session_file() {
  local mb="$1" sid="$2" date="$3" hhmm="$4"
  local sid8="${sid:0:8}"
  printf '%s\n' "$mb/session/${date}_${hhmm}_${sid8}.md"
}

# Find an existing session file by full session_id. The filename carries only sid8
# (and a cosmetic wall-clock minute), so scan every sid8-matching file and confirm the
# full `session_id` frontmatter. Echoes the most recent match (lexicographic = latest
# date_hhmm), or nothing. This is the canonical lookup for both the Stop and SessionEnd
# hooks — it keeps all turns of one session in ONE file regardless of minute boundaries.
sc_find_session_file() {
  local mb="$1" sid="$2" sid8="${2:0:8}" f found=""
  for f in "$mb"/session/*_"$sid8".md; do
    [ -f "$f" ] || continue
    [ "$(sc_fm_get "$f" session_id)" = "$sid" ] && found="$f"
  done
  printf '%s\n' "$found"
}

# Read a frontmatter key (between the first two `---` fences). Echoes value or nothing.
sc_fm_get() {
  local file="$1" key="$2"
  [ -f "$file" ] || return 0
  awk -v k="$key" '
    NR==1 && /^---$/ { infm=1; next }
    infm && /^---$/  { exit }
    infm {
      pos=index($0, ":")
      if (pos>0) {
        kk=substr($0,1,pos-1)
        gsub(/^[ \t]+/,"",kk); gsub(/[ \t]+$/,"",kk)
        if (kk==k) {
          v=substr($0,pos+1)
          gsub(/^[ \t]+/,"",v); gsub(/[ \t]+$/,"",v)
          print v; exit
        }
      }
    }
  ' "$file"
}

# Set/replace a frontmatter key (atomic temp->mv). Assumes a frontmatter block exists.
sc_fm_set() {
  local file="$1" key="$2" value="$3"
  local tmp="${file}.tmp.$$"
  awk -v k="$key" -v v="$value" '
    BEGIN { infm=0; done=0 }
    NR==1 && /^---$/ { infm=1; print; next }
    infm && /^---$/ {
      if (!done) { print k": "v; done=1 }
      infm=0; print; next
    }
    infm {
      pos=index($0, ":")
      kk=(pos>0)?substr($0,1,pos-1):""
      gsub(/^[ \t]+/,"",kk); gsub(/[ \t]+$/,"",kk)
      if (kk==k) { print k": "v; done=1; next }
      print; next
    }
    { print }
  ' "$file" > "$tmp" && mv "$tmp" "$file"
}

# sc_livelog_append <file> <text> — insert <text> as a new line inside the `## Live log`
# section, immediately BEFORE the first `## ` heading that follows Live log (e.g. an
# already-generated `## Summary` from a resumed session). If no such heading exists — the
# common fresh-session path — append <text> to EOF. <text> arrives already redacted by the
# caller. Atomic temp->mv, bash-3.2 safe (awk only). Keeps ALL bullets in one contiguous
# Live log so `sc_build_summary_src` (which stops at the next `## `) always sees every turn.
sc_livelog_append() {
  local file="$1" text="$2"
  local tmp="${file}.tmp.$$"
  # Pass the bullet via ENVIRON, NOT `-v t=`: awk's -v interprets backslash escapes (\n, \t,
  # \d…), which would corrupt or split a bullet whose User text contains a regex/Windows path.
  # ENVIRON is byte-verbatim, preserving the public bullet-format contract.
  MB_LL_TEXT="$text" awk '
    BEGIN { inserted=0; ll=0; t=ENVIRON["MB_LL_TEXT"] }
    /^## Live log/ { print; ll=1; next }
    ll && /^## / {
      if (!inserted) { print t; inserted=1 }
      ll=0; print; next
    }
    { print }
    END { if (!inserted) print t }
  ' "$file" > "$tmp" && mv "$tmp" "$file"
}

# Portable mtime (seconds since epoch) of a path; empty if missing/unknown.
# GNU-first + validate: on Linux `stat -f` means --file-system, and with the format
# as a SEPARATE argument it prints a whole FS dump to STDOUT before failing — so a
# BSD-first chain returns that dump concatenated with the real epoch.
_sc_mtime() {
  local m
  m="$(stat -c %Y "$1" 2>/dev/null || true)"          # GNU
  case "$m" in ''|*[!0-9]*) : ;; *) printf '%s\n' "$m"; return 0 ;; esac
  m="$(stat -f %m "$1" 2>/dev/null || true)"          # BSD
  case "$m" in ''|*[!0-9]*) return 0 ;; *) printf '%s\n' "$m"; return 0 ;; esac
}

# _sc_mkdir_excl <dir> — create <dir> only if it does not exist yet: the atomic gate of
# every mkdir-based lock. mkdir(2) itself, not the `mkdir` binary: uutils coreutils
# (Ubuntu 26.04's default `mkdir`) reports success to several concurrent callers.
_sc_mkdir_excl() {
  "${MB_PYTHON:-python3}" -c 'import os, sys; os.mkdir(sys.argv[1])' "$1" 2>/dev/null
}

# Acquire a portable atomic lock via mkdir (flock is absent on macOS).
#   sc_lock <lockdir> [timeout_s=10] [ttl_s=300]
# Returns 0 on acquire, non-zero on timeout. Breaks a stale lock older than ttl.
sc_lock() {
  local lock="$1" timeout="${2:-10}" ttl="${3:-300}" waited=0 age now
  while true; do
    if _sc_mkdir_excl "$lock"; then
      return 0
    fi
    age="$(_sc_mtime "$lock")"
    if [ -n "$age" ]; then
      now="$(date +%s)"
      if [ "$((now - age))" -gt "$ttl" ]; then
        rm -rf "$lock" 2>/dev/null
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

# Release a lock acquired with sc_lock.
sc_unlock() {
  rm -rf "$1" 2>/dev/null || true
}

# True if capture must be skipped (anti-recursion sentinel or global off-switch).
sc_capture_disabled() {
  [ -n "${MB_CAPTURE_SUBPROCESS:-}" ] && return 0
  [ "${MB_SESSION_CAPTURE:-auto}" = "off" ] && return 0
  return 1
}

# Redact API keys/tokens from stdin before persisting session text.
# Default ON; disable with MB_REDACT_SECRETS=off. Keep the pattern set in sync
# with hooks/lib/redact.py (the python side used by the semantic chunker).
# POSIX ERE only (BSD sed on macOS): no \b, no case-insensitive flag — the
# env-var pattern intentionally covers uppercase env-style names only.
sc_redact_secrets() {
  if [ "${MB_REDACT_SECRETS:-on}" = "off" ]; then
    cat
    return 0
  fi
  sed -E \
    -e 's/sk-[A-Za-z0-9_-]{20,}/[REDACTED]/g' \
    -e 's/gh[pousr]_[A-Za-z0-9]{20,}/[REDACTED]/g' \
    -e 's/github_pat_[A-Za-z0-9_]{22,}/[REDACTED]/g' \
    -e 's/(AKIA|ASIA)[A-Z0-9]{16}/[REDACTED]/g' \
    -e 's/xox[baprs]-[A-Za-z0-9-]{10,}/[REDACTED]/g' \
    -e 's/AIza[A-Za-z0-9_-]{30,}/[REDACTED]/g' \
    -e 's/hf_[A-Za-z0-9]{30,}/[REDACTED]/g' \
    -e 's/npm_[A-Za-z0-9]{30,}/[REDACTED]/g' \
    -e 's/pypi-[A-Za-z0-9_-]{20,}/[REDACTED]/g' \
    -e 's|eyJ[A-Za-z0-9_=-]{10,}\.[A-Za-z0-9_=-]{10,}\.[A-Za-z0-9_.+/=-]{5,}|[REDACTED]|g' \
    -e 's/([Bb]earer[[:space:]]+)[A-Za-z0-9._~+/=-]{20,}/\1[REDACTED]/g' \
    -e "s/([A-Z0-9_]*(API_?KEY|TOKEN|SECRET|PASSWORD|PASSWD)[A-Z0-9_]*[[:space:]]*[=:][[:space:]]*)['\"]?[^[:space:]'\"]{8,}['\"]?/\1[REDACTED]/g"
}


# Remove <private>...</private> blocks from stdin before persist/summary.
sc_strip_private() {
  awk '
    BEGIN { in_private = 0 }
    {
      line = $0
      out = ""
      while (length(line) > 0) {
        if (in_private) {
          pos = index(line, "</private>")
          if (pos > 0) {
            line = substr(line, pos + 10)
            in_private = 0
          } else {
            line = ""
          }
        } else {
          pos = index(line, "<private>")
          if (pos > 0) {
            out = out substr(line, 1, pos - 1) "[PRIVATE]"
            line = substr(line, pos + 9)
            in_private = 1
          } else {
            out = out line
            line = ""
          }
        }
      }
      if (!in_private) {
        print out
      }
    }
  '
}

# sc_build_summary_src <session_file> — echo the SRC fed to the summarizer/judge:
# the frontmatter + `## Live log` section (preferred), falling back to the raw transcript
# when the Live log is contentless, then redacted and capped to MB_SUMMARY_MAX_CHARS.
# Single source of truth shared by mb-session-summarize.sh (summary) and mb-session-end.sh
# (judge) so the "what gets summarized" formula is defined in exactly one place (DRY).
sc_build_summary_src() {
  local SF="$1"
  # A6: default window lowered to 60000 (~15K Haiku tokens). After A1–A4 the Live log is
  # the primary source and small; 200K only ever mattered for the raw-transcript fallback,
  # where it was oversized. Restore any value with MB_SUMMARY_MAX_CHARS.
  local MAX_CHARS="${MB_SUMMARY_MAX_CHARS:-60000}"
  local LIVELOG SRC TRANSCRIPT head_n tail_n tail_start
  # Frontmatter block + the `## Live log` section ONLY. Stop at the NEXT `## ` heading after
  # Live log so an already-generated `## Summary`/`## Auto-notes` cannot masquerade as bullets.
  LIVELOG="$(awk '
    NR==1 && /^---$/ { print; fm=1; next }
    fm && /^---$/    { print; fm=0; next }
    fm               { print; next }
    ll && /^## / && !/^## Live log/ { ll=0 }
    /^## Live log/   { ll=1 }
    ll               { print }
  ' "$SF")"
  if printf '%s\n' "$LIVELOG" | grep -qE 'User: "[^"]|tools: [A-Za-z]'; then
    SRC="$LIVELOG"
  else
    # Contentless Live log → fall back to the raw transcript when it fits the window.
    TRANSCRIPT="$(sc_fm_get "$SF" transcript)"
    if [ -n "$TRANSCRIPT" ] && [ -f "$TRANSCRIPT" ] && [ "$(wc -c < "$TRANSCRIPT")" -le "$MAX_CHARS" ]; then
      SRC="$(cat "$TRANSCRIPT")"
    else
      SRC="$LIVELOG"
    fi
  fi
  # Redact secrets BEFORE the source ever reaches an LLM prompt.
  SRC="$(printf '%s' "$SRC" | sc_strip_private | sc_redact_secrets)"
  # Final cap so the prompt always fits (cheap no-op when already small).
  if [ "${#SRC}" -gt "$MAX_CHARS" ]; then
    head_n=$(( MAX_CHARS * 6 / 10 ))
    tail_n=$(( MAX_CHARS - head_n ))
    tail_start=$(( ${#SRC} - tail_n ))
    SRC="$(printf '%s\n…[transcript truncated for summary]…\n%s' "${SRC:0:head_n}" "${SRC:tail_start}")"
  fi
  printf '%s' "$SRC"
}

# sc_semantic_py <hook_dir> <mb_root> — echo the python for the semantic CLI.
# Order: MB_SEMANTIC_PY override → a venv beside the running hooks (project-local
# bin/.venv, or ~/.claude/hooks/.venv for the installed copies) → the global
# ~/.claude/hooks/.venv that mb-semantic-bootstrap.sh creates (also what
# semantic_index.py reads — found even when the hook runs from "$SKILL_DIR"/hooks)
# → a legacy .memory-bank/.venv → system python3.
sc_semantic_py() {
  # Explicit override wins (interpreter pinning / deterministic tests). When set to a
  # non-runnable path, callers' `command -v` guard fails-open and skips the semantic step.
  if [ -n "${MB_SEMANTIC_PY:-}" ]; then printf '%s' "$MB_SEMANTIC_PY"; return; fi
  if [ -x "$1/.venv/bin/python" ]; then
    printf '%s' "$1/.venv/bin/python"
  elif [ -x "$HOME/.claude/hooks/.venv/bin/python" ]; then
    printf '%s' "$HOME/.claude/hooks/.venv/bin/python"
  elif [ -n "${2:-}" ] && [ -x "$2/.venv/bin/python" ]; then
    printf '%s' "$2/.venv/bin/python"
  else
    printf 'python3'
  fi
}

# sc_agent_from_file <session_file> — echo the agent name from frontmatter field 'agent'.
# Fallback: heuristically detect from session_id or transcript path. Returns 'claude' if unknown.
sc_agent_from_file() {
  local sf="$1" agent
  agent="$(sc_fm_get "$sf" agent)"
  if [ -n "$agent" ]; then
    printf '%s\n' "$agent"
    return 0
  fi
  # Heuristic: pi sessions have session_id matching UUID pattern from Pi session files
  local sid="$(sc_fm_get "$sf" session_id)"; local transcript="$(sc_fm_get "$sf" transcript)"
  case "$sid" in
    */.pi/agent/sessions/*) printf 'pi\n'; return 0 ;;
  esac
  case "$transcript" in
    */.pi/agent/sessions/*) printf 'pi\n'; return 0 ;;
  esac
  printf 'claude\n'
}

# sc_summary_backend — resolve the effective summarizer backend.
# Precedence: MB_SUMMARY_BACKEND env → MB_SUMMARY_BIN env → agent-default.
# Returns: claude-code | pi | command | none
sc_summary_backend() {
  local agent="${1:-claude}"
  # Explicit override wins
  case "${MB_SUMMARY_BACKEND:-}" in
    claude-code|pi|command|none) printf '%s\n' "$MB_SUMMARY_BACKEND"; return 0 ;;
  esac
  # If MB_SUMMARIZE_BIN is set, treat as 'command'
  if [ -n "${MB_SUMMARIZE_BIN:-}" ]; then
    printf 'command\n'; return 0
  fi
  # Agent-appropriate default
  case "$agent" in
    pi)     printf 'pi\n' ;;
    *)      printf 'claude-code\n' ;;
  esac
}

# Wall-clock bound for a single session-capture LLM call. This is a ZOMBIE GUARD, not a
# speed knob: since mb-session-end.sh re-execs detached, nobody waits on these any more,
# so cutting them short buys nothing and costs summaries. Measured: a 477KB / 125-turn
# session needs well over 45s, and a 45s bound killed it mid-stream (rc=124) — the
# summariser honourably refused to write the truncated result, so the only visible effect
# was silence. 240s matches the hook cap this used to block on.
# Both callers run `set -u`, so this default must exist here — it is referenced before any
# caller has a chance to define it.
MB_SESSION_LLM_TIMEOUT="${MB_SESSION_LLM_TIMEOUT:-240}"

# sc_run_bounded <secs> <cmd...> — run a command with a wall-clock bound, stdout on
# stdout, stdin passed through. macOS ships neither `timeout` nor `gtimeout`, and both
# session-capture LLM calls used to be unbounded: `claude -p` swallows its own errors
# (`2>/dev/null || true`), so a stalled or retrying call had NO failure mode — it just
# waited, silently, up to the hook's 240s cap. Returns 124 on timeout, like coreutils.
sc_run_bounded() {
  local secs="$1"; shift
  local out rc watcher pid
  out="$(mktemp "${TMPDIR:-/tmp}/sc_bounded.XXXXXX")" || return 1
  "$@" <&0 >"$out" 2>/dev/null &
  pid=$!
  # The watcher MUST NOT inherit our stdout: a caller using $(sc_run_bounded ...) waits
  # for every writer to close the pipe, so a watcher holding it makes EVERY call take the
  # full bound — slower than the unbounded original. Caught by timing the fast path.
  (
    timer=""
    trap 'if [ -n "$timer" ]; then kill "$timer" 2>/dev/null; wait "$timer" 2>/dev/null; fi; exit 0' TERM INT
    sleep "$secs" &
    timer=$!
    wait "$timer"
    kill -TERM "$pid" 2>/dev/null
  ) </dev/null >/dev/null 2>&1 &
  watcher=$!
  wait "$pid" 2>/dev/null; rc=$?
  kill "$watcher" 2>/dev/null; wait "$watcher" 2>/dev/null
  [ "$rc" -gt 128 ] && rc=124
  cat "$out"; rm -f "$out"
  return "$rc"
}
