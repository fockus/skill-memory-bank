#!/usr/bin/env bash
# mb-session-start.sh — SessionStart hook. Inject _recent.md as `# Recent Sessions`
# (one line per session: opening request → outcome; after a compaction the whole
# window, since that context was just lost) and a live orchestrator console.
# Read-only: runs even while MB_SESSION_CAPTURE=off. macOS-safe: stdin is read with a
# 1 s bound and then detached (`INPUT=$(cat)` would block on `claude --resume` without
# EOF on macOS).
set -u
INPUT=""
[ -t 0 ] || IFS= read -r -t 1 -d '' INPUT 2>/dev/null || true
exec < /dev/null
SOURCE=""
case "$INPUT" in *'"source"'*'"compact"'*) SOURCE="compact" ;; esac

HOOK_DIR="$(cd "$(dirname "$0")" 2>/dev/null && pwd)" || { printf '{}\n'; exit 0; }
# shellcheck source=lib/session-common.sh
. "$HOOK_DIR/lib/session-common.sh"

CWD="${CLAUDE_PROJECT_DIR:-$PWD}"
MB="$(sc_resolve_mb "$CWD")"
[ -n "$MB" ] || { printf '{}\n'; exit 0; }

# Managed project blocks (CLAUDE.md / AGENTS.md / rule files) with a stale mb-stamp
# (I-251): one hint line naming the refresh command; MB_AUTO_REFRESH=on refreshes in
# place. Local files only, no python on the fresh path.
BLOCKS_HINT=""
_mb_lib="$HOOK_DIR/../adapters/_lib_agents_md.sh"
[ -f "$_mb_lib" ] || _mb_lib="$HOME/.claude/skills/memory-bank/adapters/_lib_agents_md.sh"
if [ -f "$_mb_lib" ]; then
  # shellcheck source=../adapters/_lib_agents_md.sh
  BLOCKS_HINT="$(. "$_mb_lib" && mb_project_blocks_hint "${MB%/.memory-bank}" 2>/dev/null)" || BLOCKS_HINT=""
fi

# _emit CONTEXT — the SessionStart JSON; the blocks hint leads the context and is also
# shown to the user (systemMessage). Nothing at all → {}.
_emit() {
  local c="$1" esc
  if [ -n "$BLOCKS_HINT" ]; then
    c="$BLOCKS_HINT${c:+$(printf '\n\n%s' "$c")}"
  fi
  [ -n "$c" ] || { printf '{}\n'; exit 0; }
  if command -v "${JQ:-jq}" >/dev/null 2>&1; then
    # shellcheck disable=SC2016  # $c/$m are jq variables, not shell expansions
    "${JQ:-jq}" -n --arg c "$c" --arg m "$BLOCKS_HINT" \
      '{hookSpecificOutput:{hookEventName:"SessionStart",additionalContext:$c}}
       + (if $m == "" then {} else {systemMessage:$m} end)'
  elif command -v python3 >/dev/null 2>&1; then
    esc="$(printf '%s' "$c" | python3 -c 'import json,sys;print(json.dumps(sys.stdin.read()))' 2>/dev/null || true)"
    if [ -n "$esc" ]; then
      printf '{"hookSpecificOutput":{"hookEventName":"SessionStart","additionalContext":%s}}\n' "$esc"
    else
      printf '{}\n'
    fi
  else
    printf '{}\n'
  fi
  exit 0
}

# Opt-in code-graph freshness marking (MB_GRAPH_AUTO, default off). Runs BEFORE the
# _recent.md early-exit so it fires on any active bank, not just ones with session
# history. I-133 discipline: session-start NEVER spawns a rebuild (the old detached
# builder spawn is gone) — it only marks `.graph-dirty` on an existing +
# stale graph; the next graph query / SessionEnd catchup rebuilds inline, bounded,
# under a flock. Fail-safe: never blocks startup, always continues.
_mb_graph_auto_should_rebuild() {
  case "${MB_GRAPH_AUTO:-off}" in
    on | auto) ;;
    *) return 1 ;;
  esac
  [ -f "$MB/codebase/graph.json" ] || return 1        # first build stays manual
  command -v python3 >/dev/null 2>&1 || return 1
  local gq="$HOOK_DIR/../scripts/mb-graph-query.py"
  [ -f "$gq" ] || gq="$HOME/.claude/skills/memory-bank/scripts/mb-graph-query.py"
  [ -f "$gq" ] || return 1
  python3 "$gq" status --graph "$MB/codebase/graph.json" --src-root "$CWD" --json 2>/dev/null \
    | "${JQ:-jq}" -e '.stale==true' >/dev/null 2>&1 || return 1
  return 0
}
if _mb_graph_auto_should_rebuild; then
  if [ -n "${MB_GRAPH_AUTO_DRYRUN:-}" ]; then
    printf 'mark-dirty %s/codebase/.graph-dirty\n' "$MB"
  else
    : >> "$MB/codebase/.graph-dirty" 2>/dev/null || true
  fi
fi

# Background code-graph catch-up (AGR-044): the graph is only useful to
# implementer/verifier/reviewer if it is fresh, and nobody refreshes it by hand.
# `mb-graph-query.py catchup` is the bounded single-consumer path (non-blocking
# flock, hard MB_GRAPH_CATCHUP_BUDGET, cooldown after failure), so I-131/I-133
# hold: the hook only DISPATCHES it detached and returns immediately — no
# synchronous heavy work, no unbounded builder. Absent graph → nothing (the
# first build stays manual). Off: MB_GRAPH_CATCHUP=off.
if [ "${MB_GRAPH_CATCHUP:-on}" != "off" ] && [ -f "$MB/codebase/graph.json" ] \
  && command -v python3 >/dev/null 2>&1; then
  _cgq="$HOOK_DIR/../scripts/mb-graph-query.py"
  [ -f "$_cgq" ] || _cgq="$HOME/.claude/skills/memory-bank/scripts/mb-graph-query.py"
  if [ -f "$_cgq" ]; then
    # Detached double-fork (macOS has no setsid). The result — including an
    # honest `timed_out`/`cooldown` — lands in .graph-catchup.log instead of
    # /dev/null, so a graph that never catches up is visible, not silent.
    ( python3 "$_cgq" catchup --graph "$MB/codebase/graph.json" --src-root "$CWD" --json \
        </dev/null > "$MB/codebase/.graph-catchup.log" 2>&1 & ) >/dev/null 2>&1
  fi
fi

RECENT="$MB/session/_recent.md"
[ -f "$RECENT" ] || _emit ""

# _recent_lines — one line per session from _recent.md, newest first:
# "- <date time (branch)>: <opening> → <outcome>", at most MB_RECENT_SESSIONS (3).
# Opening = the user's first request (or the first "What changed" bullet); outcome =
# the last assistant reply (or the first "Decisions" bullet) — what the next chat needs.
# Each part is cut at 120 bytes, keeping UTF-8 whole (LC_ALL=C awk). A session that
# opens with a subagent brief ("You are …", a side-session "Background …") is skipped:
# it is someone else's task, not this project's history.
_recent_lines() {
  LC_ALL=C awk -v max="${MB_RECENT_SESSIONS:-3}" -v cap=120 '
    function cut(t) {
      gsub(/[[:space:]]+/, " ", t)
      if (length(t) <= cap) return t
      t = substr(t, 1, cap - 1)
      sub(/([\300-\337]|[\340-\357][\200-\277]?|[\360-\367][\200-\277]?[\200-\277]?)$/, "", t)
      return t "…"
    }
    function flush(   g) {
      if (!have || brief || n >= max || (head == "" && open == "")) { have = 0; return }
      have = 0
      g = (open != "") ? cut(open) : "(no summary)"
      if (outcome != "" && outcome != open) g = g " → " cut(outcome)
      print "- " (head != "" ? head ": " : "") g
      n++
    }
    BEGIN { have = 1 }
    /^## / {
      flush(); have = 1; brief = 0; open = ""; outcome = ""; sec = ""
      head = substr($0, 4); sub(/[[:space:]]+—[[:space:]]+[^[:space:]]+[[:space:]]*$/, "", head)
      next
    }
    /^### / { sec = tolower(substr($0, 5)); next }
    /^[[:space:]]*$/ || /^#/ || /^Extractive conversation memory/ { next }
    {
      t = $0
      if (sub(/^Assistant:[[:space:]]*/, "", t)) { outcome = t; next }
      if (sec ~ /^decision/) {
        if (outcome == "") { sub(/^[-*][[:space:]]+/, "", t); outcome = t }
        next
      }
      if (open != "") next
      if (sub(/^User:[[:space:]]*"?/, "", t)) {
        if (t ~ /^(You are |Background \(from the session)/) brief = 1
      } else {
        sub(/^[-*][[:space:]]+/, "", t); sub(/^[0-9][0-9]:[0-9][0-9]:[[:space:]]*/, "", t)
      }
      open = t
    }
    END { flush() }
  ' "$RECENT"
}
[ -s "$RECENT" ] || _emit ""
if [ "$SOURCE" = "compact" ]; then
  # Same conversation after a compaction: its context was just lost — restore the
  # whole recent window (capped below), not the one-line index.
  content="$(cat "$RECENT")"
else
  content="$(_recent_lines)"
  # Only subagent sessions so far: keep the quick ref and a live console anyway.
  [ -n "$content" ] || content="(none besides subagent runs)"
fi

# A5: hard-cap the injected block so a bloated file can't silently inflate every
# session start's context. head -c is byte-based (bash-3.2 safe). Opt-out: large MB_RECENT_MAX_BYTES.
rmax="${MB_RECENT_MAX_BYTES:-4000}"
if [ "$(printf '%s' "$content" | wc -c)" -gt "$rmax" ]; then
  content="$(printf '%s' "$content" | head -c "$rmax")
…[recent truncated]…"
fi

# semantic: mark the index dirty — the next recall reindexes inline under a
# non-blocking flock (I-132: lifecycle hooks spawn NO detached indexers, ever)
if [ "${MB_SEMANTIC:-auto}" != "off" ]; then
  _IDX="${MB_INDEX_DIR:-$MB/.index}"
  mkdir -p "$_IDX" 2>/dev/null && : > "$_IDX/.dirty" 2>/dev/null
fi

# Quick-reference cheat-sheet on how to use the project's memory tools.
# Rides along with the Recent Sessions injection; disable with MB_SESSION_CHEATSHEET=off.
recent_block="$(printf '# Recent Sessions\n\n%s' "$content")"
if [ "${MB_SESSION_CHEATSHEET:-on}" = "off" ]; then
  ctx="$recent_block"
else
  cheat="$(cat <<'EOF'
# How to use project memory (quick ref)
- Past decisions and chats: `/mb recall <query>` (BM25, ~50 ms; `--expand <id>` opens a hit) before asking the user; project state: `/mb context`.
EOF
)"
  # shellcheck disable=SC2016 # literal backticks for markdown, no expansion wanted
  code_line='- Code structure: `/mb graph` (`mb-graph.sh who-calls|impact|tests <Name>`); Grep for regex and raw text.'
  # I-133: graph-freshness line — only for projects that HAVE a graph, so
  # everyone else pays nothing. Stale graphs are announced, not hidden.
  _GRAPH="$MB/codebase/graph.json"
  if [ -f "$_GRAPH" ] && command -v python3 >/dev/null 2>&1; then
    _gq="$HOOK_DIR/../scripts/mb-graph-query.py"
    [ -f "$_gq" ] || _gq="${MB_SKILLS_ROOT:-${SKILL_DIR:-$HOME/.claude/skills/memory-bank}}/scripts/mb-graph-query.py"
    if [ -f "$_gq" ]; then
      _mgs="$(cd "$(dirname "$_gq")" && pwd)/mb-graph.sh"   # resolved path: runs on any host
      gline="$(python3 "$_gq" status --graph "$_GRAPH" --src-root "$CWD" 2>/dev/null | head -1)"
      # shellcheck disable=SC2016 # literal backticks for markdown, no expansion wanted
      [ -n "$gline" ] && code_line="$(printf -- '- %s — `bash %s who-calls|impact|tests <Name>`; refresh: `/mb graph --apply`.' "$gline" "$_mgs")"
    fi
  fi
  cheat="$(printf '%s\n%s' "$cheat" "$code_line")"
  ctx="$(printf '%s\n\n%s' "$cheat" "$recent_block")"
fi

# B1: prepend a drift banner when the bank is materially behind code / dirty (empty when
# fresh — mirrors the MB_SESSION_CHEATSHEET opt-out pattern). Fail-safe: any error → no banner.
if [ "${MB_FRESHNESS_BANNER:-on}" != "off" ]; then
  FRESH="$HOOK_DIR/../scripts/mb-freshness.sh"
  [ -f "$FRESH" ] || FRESH="$HOME/.claude/skills/memory-bank/scripts/mb-freshness.sh"
  if [ -f "$FRESH" ]; then
    banner="$(bash "$FRESH" --banner "$MB" 2>/dev/null || true)"
    [ -n "$banner" ] && ctx="$(printf '%s\n\n%s' "$banner" "$ctx")"
  fi
fi

# Orchestrator console (working state of a background-agent orchestrator): injected first
# while it is live — its plan is open and a track runs or a question is open — incl. after
# compaction; capped like _recent.md. A console left behind by a closed plan stays out.
_mb_plans_lib="$HOOK_DIR/../scripts/_lib_plans.sh"
[ -f "$_mb_plans_lib" ] || _mb_plans_lib="${MB_SKILLS_ROOT:-$HOME/.claude/skills/memory-bank}/scripts/_lib_plans.sh"
# shellcheck source=../scripts/_lib_plans.sh
[ -f "$_mb_plans_lib" ] && . "$_mb_plans_lib"

# _console_live FILE DIR — 0 while live. The plan is the first plans/<name>.md the console
# names (none named → only activity counts); it is closed when moved to plans/done/, gone,
# or its frontmatter says done. Activity: a section whose heading says running, tracks,
# questions, waiting/awaited, open, pending or blocked holds an item that is not a
# placeholder ("(none)") or a finished auto track line ("[done …]"). The words are wide on
# purpose: a console dropped by mistake loses the orchestrator's state after a compaction.
_console_live() {
  local plan
  plan="$(grep -oE 'plans/(done/)?[A-Za-z0-9._-]+[.]md' "$1" 2>/dev/null | head -1)"
  if [ -n "$plan" ]; then
    case "$plan" in plans/done/*) return 1 ;; esac
    [ -f "$2/$plan" ] || return 1
    if command -v mb_plan_closed >/dev/null 2>&1 && mb_plan_closed "$2/$plan" >/dev/null; then
      return 1
    fi
  fi
  awk '
    /^## / { h = tolower($0); sec = (h ~ /running|track|question|wait|open|pending|blocked/); rows = 0; next }
    !sec { next }
    /^\|/ {
      if ($0 ~ /^\|[[:space:]:|-]+$/) next
      if (++rows == 1) next
      live = 1; exit
    }
    /^[[:space:]]*[-*][[:space:]]+/ {
      t = tolower($0); sub(/^[[:space:]]*[-*][[:space:]]+/, "", t)
      if (t ~ /^\(?(none|nothing)([^a-z]|$)/ || t ~ /^[^[]*\[(done|closed|merged|cancelled|finished)[] ]/) next
      live = 1; exit
    }
    END { exit live ? 0 : 1 }
  ' "$1"
}

MB_U="$(sc_user_dir "$MB" 2>/dev/null || printf %s "$MB")"
# Track consoles: a session cannot tell from here which track it runs, so it gets the registry
# and picks its own; one console's text would read as "yours" to every other session.
consoles=""
if compgen -G "$MB/consoles/*.md" >/dev/null || compgen -G "$MB/users/*/consoles/*.md" >/dev/null; then
  _mc="$HOOK_DIR/../scripts/mb_consoles.py"
  [ -f "$_mc" ] || _mc="${MB_SKILLS_ROOT:-$HOME/.claude/skills/memory-bank}/scripts/mb_consoles.py"
  consoles="$(python3 "$_mc" list "$MB" "$MB_U" 2>/dev/null | head -20)"
  [ "$consoles" = "no track consoles" ] && consoles=""
fi
if [ -n "$consoles" ]; then
  if [ -s "$MB_U/orchestrator-console.md" ] && _console_live "$MB_U/orchestrator-console.md" "$MB_U"; then
    _rel="${MB_U#"$MB"}"; _rel="${_rel#/}"
    consoles="$consoles
- (no track named): ${_rel:+$_rel/}orchestrator-console.md"
  fi
  # shellcheck disable=SC2016 # literal backticks for markdown, no expansion wanted
  ctx="$(printf '# Track consoles (one per track: read yours before any action, leave the others alone)\n\n%s\n\nNo row is yours: `mb-console.sh open <name> "<board track>"`.\n\n%s' "$consoles" "$ctx")"
elif [ -s "$MB_U/orchestrator-console.md" ] && _console_live "$MB_U/orchestrator-console.md" "$MB_U"; then
  oc="$(head -c "${MB_CONSOLE_MAX_BYTES:-4000}" "$MB_U/orchestrator-console.md")"
  [ "$(wc -c < "$MB_U/orchestrator-console.md")" -gt "${MB_CONSOLE_MAX_BYTES:-4000}" ] && oc="$oc
…[console truncated]…"
  ctx="$(printf '# Orchestrator console (read first)\n\n%s\n\n%s' "$oc" "$ctx")"
fi

_emit "$ctx"
