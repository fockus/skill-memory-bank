#!/usr/bin/env bats
# Tests for hooks/mb-session-start.sh — inject _recent.md as # Recent Sessions
# plus the how-to cheat-sheet (graph + recall quick ref). macOS-safe (no hang).

load lib/assert

setup() {
  REPO_ROOT="$(cd "$(dirname "$BATS_TEST_FILENAME")/../.." && pwd)"
  HOOK="$REPO_ROOT/hooks/mb-session-start.sh"
  command -v jq >/dev/null || skip "jq required"
  TMP="$(mktemp -d)"
  PROJ="$TMP/proj"; MB="$PROJ/.memory-bank"
  mkdir -p "$MB/session"
}
teardown() { [ -n "${TMP:-}" ] && [ -d "$TMP" ] && rm -rf "$TMP"; }

@test "emits valid # Recent Sessions JSON" {
  printf '## 2026-06-06 18:35 (dev) — abc12345\nsummary text here\n' > "$MB/session/_recent.md"
  run bash -c "CLAUDE_PROJECT_DIR='$PROJ' bash '$HOOK'"
  [ "$status" -eq 0 ]
  echo "$output" | jq -e '.hookSpecificOutput.hookEventName=="SessionStart"' >/dev/null
  echo "$output" | jq -r '.hookSpecificOutput.additionalContext' | grep -q '# Recent Sessions'
  echo "$output" | jq -r '.hookSpecificOutput.additionalContext' | grep -q 'summary text here'
}

@test "includes how-to cheat-sheet by default (graph + recall quick ref)" {
  printf '## x\nbody\n' > "$MB/session/_recent.md"
  run bash -c "CLAUDE_PROJECT_DIR='$PROJ' bash '$HOOK'"
  [ "$status" -eq 0 ]
  ctx="$(echo "$output" | jq -r '.hookSpecificOutput.additionalContext')"
  echo "$ctx" | grep -q '# How to use project memory'
  echo "$ctx" | grep -q '/mb recall'
  echo "$ctx" | grep -q 'mb-graph.sh'
  echo "$ctx" | grep -q '# Recent Sessions'
}

@test "MB_SESSION_CHEATSHEET=off suppresses cheat-sheet, keeps Recent Sessions" {
  printf '## x\nbody\n' > "$MB/session/_recent.md"
  run bash -c "MB_SESSION_CHEATSHEET=off CLAUDE_PROJECT_DIR='$PROJ' bash '$HOOK'"
  [ "$status" -eq 0 ]
  ctx="$(echo "$output" | jq -r '.hookSpecificOutput.additionalContext')"
  echo "$ctx" | grep -q '# Recent Sessions'
  echo "$ctx" | grep -q 'body'
  if echo "$ctx" | grep -q '# How to use project memory'; then false; fi
}

@test "Recent Sessions: one line per session, at most three, subagent briefs skipped" {
  cat > "$MB/session/_recent.md" <<'RECENT'
## 2026-11-23 19:38 (-) — 36f3675b
Extractive conversation memory (no model-generated summary).
User: You are the single cross-model reviewer, round 1 of at most 1, for track X
Assistant: VERDICT: CHANGES_REQUESTED REVIEWERBODY

## 2026-11-22 20:56 (main) — 5fb2e132
### What changed
- 21:03: Added the table-of-contents generator and its test. Outcome ok.
- 21:04: Commit attempt failed.

### Decisions
- Add the generator (user, 21:03).

## 2026-11-21 10:00 (main) — aaaa1111
Extractive conversation memory (no model-generated summary).
User: please release 5.4.2 through npm
Assistant: published

## 2026-11-20 09:00 (main) — bbbb2222
User: third real session
Assistant: ok

## 2026-11-19 08:00 (main) — cccc3333
User: fourth real session is one too many
Assistant: ok
RECENT
  run bash -c "MB_SESSION_CHEATSHEET=off MB_FRESHNESS_BANNER=off CLAUDE_PROJECT_DIR='$PROJ' bash '$HOOK'"
  [ "$status" -eq 0 ]
  ctx="$(echo "$output" | jq -r '.hookSpecificOutput.additionalContext')"
  recent="$(printf '%s\n' "$ctx" | awk '/^# Recent Sessions/{f=1;next} f && NF')"
  [ "$(printf '%s\n' "$recent" | wc -l | tr -d ' ')" -eq 3 ]
  assert_substring "$recent" "- 2026-11-22 20:56 (main): Added the table-of-contents generator"
  assert_substring "$recent" "- 2026-11-21 10:00 (main): please release 5.4.2 through npm"
  assert_substring "$recent" "- 2026-11-20 09:00 (main): third real session"
  refute_substring "$ctx" "cross-model reviewer"
  refute_substring "$ctx" "REVIEWERBODY"
  refute_substring "$ctx" "fourth real session"
  refute_substring "$ctx" "Commit attempt failed"
}

@test "Recent Sessions: a line carries the outcome; source=compact restores the whole window" {
  printf '## 2026-12-13 15:10 (-) — 0198c0de\nUser: Which storage did we choose?\nAssistant: We chose SQLite for local persistence.\n' \
    > "$MB/session/_recent.md"
  run bash -c "printf '{\"source\":\"startup\"}' | MB_SESSION_CHEATSHEET=off MB_FRESHNESS_BANNER=off CLAUDE_PROJECT_DIR='$PROJ' bash '$HOOK'"
  ctx="$(echo "$output" | jq -r '.hookSpecificOutput.additionalContext')"
  assert_substring "$ctx" "- 2026-12-13 15:10 (-): Which storage did we choose? → We chose SQLite for local persistence."
  run bash -c "printf '{\"source\":\"compact\"}' | MB_SESSION_CHEATSHEET=off MB_FRESHNESS_BANNER=off CLAUDE_PROJECT_DIR='$PROJ' bash '$HOOK'"
  ctx="$(echo "$output" | jq -r '.hookSpecificOutput.additionalContext')"
  assert_substring "$ctx" "## 2026-12-13 15:10 (-) — 0198c0de"
  assert_substring "$ctx" "Assistant: We chose SQLite for local persistence."
}

@test "no _recent.md → {}" {
  run bash -c "CLAUDE_PROJECT_DIR='$PROJ' bash '$HOOK'"
  [ "$status" -eq 0 ]
  [ "$output" = "{}" ]
}

@test "unresolved MB → {}" {
  mkdir -p "$TMP/nobank"
  run bash -c "CLAUDE_PROJECT_DIR='$TMP/nobank' bash '$HOOK'"
  [ "$status" -eq 0 ]
  [ "$output" = "{}" ]
}

@test "does not hang with no stdin (drains via exec)" {
  printf '## x\nbody\n' > "$MB/session/_recent.md"
  run bash -c "CLAUDE_PROJECT_DIR='$PROJ' bash '$HOOK'"
  [ "$status" -ne 124 ]
}

@test "graph quick-ref: at most 2 lines, runs mb-graph.sh by its resolved path" {
  # graph-semantic-adoption Stage 4: the short wrapper replaces the python call.
  printf '## x\nbody\n' > "$MB/session/_recent.md"
  mkdir -p "$MB/codebase"
  printf '{"type":"meta","generated_at":"%s","commit":null,"nodes":0,"edges":0}\n' \
    "$(date -u +%Y-%m-%dT%H:%M:%SZ)" > "$MB/codebase/graph.json"
  run bash -c "CLAUDE_PROJECT_DIR='$PROJ' PATH=\"$REPO_ROOT/.venv/bin:\$PATH\" bash '$HOOK'"
  [ "$status" -eq 0 ]
  ctx="$(echo "$output" | jq -r '.hookSpecificOutput.additionalContext')"
  [ "$(printf '%s\n' "$ctx" | grep -c 'mb-graph')" -le 2 ]
  assert_substring "$ctx" "bash $REPO_ROOT/scripts/mb-graph.sh who-calls|impact|tests <Name>"
  refute_substring "$ctx" "mb-graph-query"
  # Markdown code spans, not literal backslash-backtick pairs.
  assert_substring "$ctx" "\`bash $REPO_ROOT/scripts/mb-graph.sh who-calls"
  refute_substring "$ctx" '\`'
}

# ═══ Stage 5 — opt-in background code-graph rebuild (MB_GRAPH_AUTO) ═══

_graph() {  # $1 = generated_at ISO
  mkdir -p "$MB/codebase"
  cat > "$MB/codebase/graph.json" <<EOF
{"type":"meta","generated_at":"$1","commit":null,"nodes":2,"edges":1}
{"type":"node","name":"x","file":"x.py"}
{"type":"node","name":"y","file":"y.py"}
{"type":"edge","src":"x.py","dst":"y","kind":"import"}
EOF
}

@test "graph-auto off by default: stale graph triggers no rebuild" {
  printf '## x\nbody\n' > "$MB/session/_recent.md"
  _graph "2020-01-01T00:00:00Z"
  run bash -c "CLAUDE_PROJECT_DIR='$PROJ' bash '$HOOK'"
  [ "$status" -eq 0 ]
  if echo "$output" | grep -q 'mb-codegraph.py --apply'; then false; fi
}

@test "graph-auto on + stale graph: dirty marker set (dryrun prints marker path, no rebuild spawn)" {
  # I-133: session-start no longer detaches a rebuild — it marks `.graph-dirty`;
  # the next graph query / SessionEnd catchup rebuilds inline, bounded, locked.
  printf '## x\nbody\n' > "$MB/session/_recent.md"
  _graph "2020-01-01T00:00:00Z"
  run bash -c "MB_GRAPH_AUTO=on MB_GRAPH_AUTO_DRYRUN=1 CLAUDE_PROJECT_DIR='$PROJ' bash '$HOOK'"
  [ "$status" -eq 0 ]
  echo "$output" | grep -q '.graph-dirty'
  if echo "$output" | grep -q 'mb-codegraph.py --apply'; then false; fi
}

@test "graph-auto on + stale graph: real run writes the dirty marker" {
  printf '## x\nbody\n' > "$MB/session/_recent.md"
  _graph "2020-01-01T00:00:00Z"
  run bash -c "MB_GRAPH_AUTO=on CLAUDE_PROJECT_DIR='$PROJ' bash '$HOOK'"
  [ "$status" -eq 0 ]
  [ -f "$MB/codebase/.graph-dirty" ]
}

@test "graph-auto on + absent graph: no rebuild (first build stays manual)" {
  printf '## x\nbody\n' > "$MB/session/_recent.md"
  run bash -c "MB_GRAPH_AUTO=on MB_GRAPH_AUTO_DRYRUN=1 CLAUDE_PROJECT_DIR='$PROJ' bash '$HOOK'"
  [ "$status" -eq 0 ]
  if echo "$output" | grep -q 'mb-codegraph.py --apply'; then false; fi
}

@test "graph-auto on + fresh graph: no rebuild" {
  printf '## x\nbody\n' > "$MB/session/_recent.md"
  _graph "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  run bash -c "MB_GRAPH_AUTO=on MB_GRAPH_AUTO_DRYRUN=1 CLAUDE_PROJECT_DIR='$PROJ' bash '$HOOK'"
  [ "$status" -eq 0 ]
  if echo "$output" | grep -q 'mb-codegraph.py --apply'; then false; fi
}

@test "graph-auto fail-safe: exit 0 when python3 missing" {
  printf '## x\nbody\n' > "$MB/session/_recent.md"
  _graph "2020-01-01T00:00:00Z"
  FAKEBIN="$TMP/bin"; mkdir -p "$FAKEBIN"
  for t in bash cat wc head grep sed awk date stat dirname jq mkdir printf env; do
    p="$(command -v "$t" 2>/dev/null)" && ln -sf "$p" "$FAKEBIN/$t"
  done
  run bash -c "PATH='$FAKEBIN' MB_GRAPH_AUTO=on CLAUDE_PROJECT_DIR='$PROJ' '$FAKEBIN/bash' '$HOOK'"
  [ "$status" -eq 0 ]
}
