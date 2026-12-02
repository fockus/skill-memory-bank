#!/usr/bin/env bats
# mb-agents.sh / mb-inbox.sh / mb-peek.sh — external-client coordination on the agents board.
#
# This file IS the external-client simulation: no Hermes process, no gateway, no hook — only a
# sandbox `$HERMES_HOME` and the installed agents-board plugin modules, exactly what a Claude
# Code / Pi / Codex harness has. The scripts must register, heartbeat, update, message and peek
# against the SAME `<home>/.memory-bank/agents/` bank the plugin maintains.
#
# Contract:
#   * register writes a `kind=session` entry with `platform=<harness>`; every free-text field is
#     scrubbed by the plugin's `scrub.clean` before it reaches the board or the render;
#   * the plugin's kind guard is authoritative — an id owned by a subagent entry (or by a
#     subagent's child session) is refused, never converted;
#   * heartbeat is a liveness touch: it keeps running/stale alive and never resurrects a finished
#     entry; update moves the task or finishes the entry once;
#   * inbox send/read and peek delegate to the plugin's own modules;
#   * a missing plugin is exit 3 with a clear message, never a fallback implementation.

load lib/assert

setup() {
  REPO_ROOT="$(cd "$(dirname "$BATS_TEST_FILENAME")/../.." && pwd)"
  AGENTS="$REPO_ROOT/scripts/mb-agents.sh"
  INBOX="$REPO_ROOT/scripts/mb-inbox.sh"
  PEEK="$REPO_ROOT/scripts/mb-peek.sh"
  TMPDIR_T="$(mktemp -d)"
  export HERMES_HOME="$TMPDIR_T/home"
  mkdir -p "$HERMES_HOME"
  unset MB_AGENTS_DIR
  BOARD="$HERMES_HOME/.memory-bank/agents/board.json"
  RENDER="$HERMES_HOME/.memory-bank/AGENTS-BOARD.md"
  PLUGIN="${AGENTS_BOARD_PLUGIN_DIR:-$HOME/.hermes/plugins/agents-board}"
  # Pin the resolved plugin so a sandbox HOME/HERMES_HOME cannot switch the runtime dependency.
  export AGENTS_BOARD_PLUGIN_DIR="$PLUGIN"
  TOKEN="ghp_abcdefghijklmnopqrstuvwxyz0123456789"
}

teardown() {
  [ -n "${TMPDIR_T:-}" ] && rm -rf "$TMPDIR_T"
}

need_plugin() {
  [ -f "$PLUGIN/registry.py" ] || skip "agents-board plugin not installed (runtime dependency)"
}

# _field <agent_id> <field> — one board entry's stored field, or an empty line.
_field() {
  python3 - "$BOARD" "$1" "$2" <<'PY'
import json
import sys

board = json.load(open(sys.argv[1], encoding="utf-8"))
print(board.get("agents", {}).get(sys.argv[2], {}).get(sys.argv[3], ""))
PY
}

# _seed_subagent <agent_id> <child_session_id> — a board the plugin itself would have written.
_seed_subagent() {
  python3 - "$BOARD" "$1" "$2" <<'PY'
import json
import os
import sys
from datetime import datetime, timezone

board_path, agent_id, child = sys.argv[1:]
now = datetime.now(timezone.utc).isoformat()
entry = {
    "agent_id": agent_id, "kind": "subagent", "parent_id": "", "parent_session_id": "",
    "parent_subagent_id": "", "session_id": child, "subagent_id": agent_id, "role": "",
    "task": "child work", "status": "running", "platform": "hermes", "profile": "", "project": "",
    "created_at": now, "updated_at": now,
    "stopped_at": "", "duration_ms": None, "summary": "", "transcript_path": "", "step_path": "",
}
board = {"version": 1, "updated_at": "", "agents": {agent_id: entry}}
os.makedirs(os.path.dirname(board_path), exist_ok=True)
with open(board_path, "w", encoding="utf-8") as stream:
    json.dump(board, stream)
PY
}

@test "agents register: writes a session-kind entry and renders AGENTS-BOARD.md" {
  need_plugin
  run bash "$AGENTS" register claude-1 --platform claude-code --project demo \
    --task "wire external coordination"
  [ "$status" -eq 0 ]
  assert_substring "$output" "registered claude-1"
  [ -f "$BOARD" ]
  [ -f "$RENDER" ]
  [ "$(_field claude-1 kind)" = "session" ]
  [ "$(_field claude-1 platform)" = "claude-code" ]
  [ "$(_field claude-1 project)" = "demo" ]
  [ "$(_field claude-1 status)" = "running" ]
  assert_grep -q "claude-1" "$RENDER"
}

@test "agents register: scrubs a token in the task before the board and the render" {
  need_plugin
  run bash "$AGENTS" register claude-1 --platform claude-code --task "rotate $TOKEN now"
  [ "$status" -eq 0 ]
  refute_grep -q "$TOKEN" "$BOARD"
  refute_grep -q "$TOKEN" "$RENDER"
  assert_grep -q "\[redacted\]" "$BOARD"
  assert_grep -q "\[redacted\]" "$RENDER"
}

@test "agents register: refuses an id owned by a subagent entry, leaving it a subagent" {
  need_plugin
  _seed_subagent sub-1 child-sess
  run bash "$AGENTS" register sub-1 --platform claude-code --task hijack
  [ "$status" -eq 2 ]
  assert_substring "$output" "owned by a subagent entry"
  refute_substring "$output" "registered"
  [ "$(_field sub-1 kind)" = "subagent" ]
  [ "$(_field sub-1 status)" = "running" ]
  [ "$(_field sub-1 task)" = "child work" ]
}

@test "agents register: refuses an id that is a subagent's child session" {
  need_plugin
  _seed_subagent sub-1 child-sess
  run bash "$AGENTS" register child-sess --platform claude-code --task hijack
  [ "$status" -eq 2 ]
  assert_substring "$output" "owned by a subagent entry"
  [ "$(_field child-sess kind)" = "" ]
}

@test "agents register: refuses the reserved san- prefix and an unsafe id" {
  need_plugin
  run bash "$AGENTS" register san-x --platform pi --task t
  [ "$status" -eq 2 ]
  assert_substring "$output" "reserved"
  run bash "$AGENTS" register "bad id" --platform pi --task t
  [ "$status" -eq 2 ]
  assert_substring "$output" "agent_id"
}

@test "agents status: active is running only; --all, --status and the filters see the rest" {
  need_plugin
  run bash "$AGENTS" register claude-1 --platform claude-code --project p1 --task "one"
  [ "$status" -eq 0 ]
  run bash "$AGENTS" register codex-1 --platform codex --project p2 --task "two"
  [ "$status" -eq 0 ]
  run bash "$AGENTS" update codex-1 --status completed --summary "done"
  [ "$status" -eq 0 ]

  run bash "$AGENTS" status
  [ "$status" -eq 0 ]
  assert_substring "$output" "claude-1"
  refute_substring "$output" "codex-1"
  assert_substring "$output" "-- 1 active, 0 stale, 2 entries"
  assert_substring "$output" "board: $BOARD"

  run bash "$AGENTS" status --all
  [ "$status" -eq 0 ]
  assert_substring "$output" "claude-1"
  assert_substring "$output" "codex-1"
  assert_substring "$output" "completed"

  run bash "$AGENTS" status --all --platform codex
  [ "$status" -eq 0 ]
  assert_substring "$output" "codex-1"
  refute_substring "$output" "claude-1"

  run bash "$AGENTS" status --project p1
  [ "$status" -eq 0 ]
  assert_substring "$output" "claude-1"
  refute_substring "$output" "codex-1"

  run bash "$AGENTS" status --status completed
  [ "$status" -eq 0 ]
  assert_substring "$output" "codex-1"
  refute_substring "$output" "claude-1"
}

@test "agents status: an empty board is a zero count, exit 0" {
  need_plugin
  run bash "$AGENTS" status
  [ "$status" -eq 0 ]
  assert_substring "$output" "-- 0 active, 0 stale, 0 entries"
}

@test "agents heartbeat: keeps a running entry alive and never resurrects a finished one" {
  need_plugin
  run bash "$AGENTS" register claude-1 --platform claude-code --task "long job"
  [ "$status" -eq 0 ]
  run bash "$AGENTS" heartbeat claude-1
  [ "$status" -eq 0 ]
  assert_substring "$output" "heartbeat claude-1 (running)"
  [ "$(_field claude-1 status)" = "running" ]

  run bash "$AGENTS" update claude-1 --status completed
  [ "$status" -eq 0 ]
  run bash "$AGENTS" heartbeat claude-1
  [ "$status" -eq 2 ]
  assert_substring "$output" "already completed"
  [ "$(_field claude-1 status)" = "completed" ]
}

@test "agents heartbeat: an unregistered id is refused, not silently created" {
  need_plugin
  run bash "$AGENTS" heartbeat ghost
  [ "$status" -eq 2 ]
  assert_substring "$output" "not on the board"
  [ ! -f "$BOARD" ]
}

@test "agents update: --task rewrites the task; --status finishes with a summary, once" {
  need_plugin
  run bash "$AGENTS" register claude-1 --platform claude-code --task "first"
  [ "$status" -eq 0 ]
  run bash "$AGENTS" update claude-1 --task "second"
  [ "$status" -eq 0 ]
  [ "$(_field claude-1 task)" = "second" ]
  [ "$(_field claude-1 status)" = "running" ]

  run bash "$AGENTS" update claude-1 --status completed --summary "all green"
  [ "$status" -eq 0 ]
  [ "$(_field claude-1 status)" = "completed" ]
  [ "$(_field claude-1 summary)" = "all green" ]

  run bash "$AGENTS" update claude-1 --task "after the finish"
  [ "$status" -eq 2 ]
  assert_substring "$output" "already completed"
  [ "$(_field claude-1 task)" = "second" ]
}

@test "agents update: --status running is not an allowed transition" {
  need_plugin
  run bash "$AGENTS" register claude-1 --platform claude-code --task "work"
  [ "$status" -eq 0 ]
  run bash "$AGENTS" update claude-1 --status running
  [ "$status" -eq 2 ]
  [ "$(_field claude-1 status)" = "running" ]
}

@test "agents register: reopening a finished entry needs --reopen and keeps created_at" {
  need_plugin
  run bash "$AGENTS" register claude-1 --platform claude-code --task "work"
  [ "$status" -eq 0 ]
  created="$(_field claude-1 created_at)"
  run bash "$AGENTS" update claude-1 --status completed
  [ "$status" -eq 0 ]
  run bash "$AGENTS" register claude-1 --platform claude-code --task "work again"
  [ "$status" -eq 2 ]
  [ "$(_field claude-1 status)" = "completed" ]
  run bash "$AGENTS" register claude-1 --platform claude-code --task "work again" --reopen
  [ "$status" -eq 0 ]
  [ "$(_field claude-1 status)" = "running" ]
  [ "$(_field claude-1 created_at)" = "$created" ]
  [ "$(_field claude-1 task)" = "work again" ]
}

@test "inbox: send/read round-trip through the plugin's inbox module, text scrubbed" {
  need_plugin
  run bash "$AGENTS" register claude-1 --platform claude-code --task "listening"
  [ "$status" -eq 0 ]
  run bash "$INBOX" send claude-1 "please check $TOKEN"
  [ "$status" -eq 0 ]
  run bash "$INBOX" read claude-1
  [ "$status" -eq 0 ]
  assert_substring "$output" "external ->"
  assert_grep -qF "[redacted]" <<<"$output"
  refute_substring "$output" "$TOKEN"

  run bash "$INBOX" read claude-1 --clear-read
  [ "$status" -eq 0 ]
  run bash "$INBOX" read claude-1
  [ "$status" -eq 0 ]
  [ -z "$output" ]
}

@test "inbox: confirm consumes only the batch read, even after a later send" {
  need_plugin
  run bash "$INBOX" send claude-1 "first note"
  [ "$status" -eq 0 ]
  run bash "$INBOX" read claude-1
  [ "$status" -eq 0 ]
  token="$(printf '%s\n' "$output" | awk '/^position-token: / {print $2}')"
  [ -n "$token" ]
  run bash "$INBOX" send claude-1 "later note"
  [ "$status" -eq 0 ]
  run bash "$INBOX" confirm "$token"
  [ "$status" -eq 0 ]
  run bash "$INBOX" read claude-1
  [ "$status" -eq 0 ]
  refute_substring "$output" "first note"
  assert_substring "$output" "later note"
}

@test "inbox: the reserved san- prefix is refused" {
  need_plugin
  run bash "$INBOX" send san-x hello
  [ "$status" -eq 2 ]
  assert_substring "$output" "reserved prefix"
}

@test "peek: a registered agent's transcript tail is framed as untrusted data" {
  need_plugin
  mkdir -p "$HERMES_HOME/transcripts"
  printf 'user: do the thing\nassistant: working on it\n' > "$HERMES_HOME/transcripts/agent.log"
  run bash "$AGENTS" register codex-1 --platform codex --task "long task" \
    --transcript "$HERMES_HOME/transcripts/agent.log"
  [ "$status" -eq 0 ]
  run bash "$PEEK" codex-1
  [ "$status" -eq 0 ]
  assert_substring "$output" "Untrusted data"
  assert_substring "$output" "> user: do the thing"
  assert_substring "$output" "> assistant: working on it"
}

@test "peek: an unknown agent is an honest error, exit 1" {
  need_plugin
  run bash "$PEEK" ghost
  [ "$status" -eq 1 ]
  assert_substring "$output" "peek_unresolved"
  assert_substring "$output" "ghost"
}

@test "plugin missing: every script exits 3 with a clear message, never a fallback" {
  for script in "$AGENTS" "$INBOX" "$PEEK"; do
    run env AGENTS_BOARD_PLUGIN_DIR="$TMPDIR_T/absent" bash "$script" status
    [ "$status" -eq 3 ]
    assert_substring "$output" "agents-board plugin was not found"
  done
}
