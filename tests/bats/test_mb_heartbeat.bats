#!/usr/bin/env bats
# mb-heartbeat.sh / mb_heartbeat.py — the whole heartbeat decision, no LLM, no send.
#
# The cron prompt must only: run the helper, parse one JSON line, and (for action=digest) hand
# digest_text to mb-notify-send.sh. Everything else — the read-only pending scan through the
# plugin's own math, the 5-minute age filter, the corrupt-tail (null-oldest) case, the canonical
# signature and the state file — lives in the helper and is proven here.
#
# CWD-safety: every Python entry point runs with `python3 -P`, so a hostile working directory
# (for example a scratch dir containing an inspect.py or json.py that shadows the stdlib) can
# never change what the CLI imports. The last test reproduces exactly that.

load lib/assert

setup() {
  REPO_ROOT="$(cd "$(dirname "$BATS_TEST_FILENAME")/../.." && pwd)"
  HEARTBEAT="$REPO_ROOT/scripts/mb-heartbeat.sh"
  INBOX="$REPO_ROOT/scripts/mb-inbox.sh"
  AGENTS="$REPO_ROOT/scripts/mb-agents.sh"
  PEEK="$REPO_ROOT/scripts/mb-peek.sh"
  NOTIFY="$REPO_ROOT/scripts/mb-notify-send.sh"
  TMPDIR_T="$(mktemp -d)"
  export HERMES_HOME="$TMPDIR_T/home"
  mkdir -p "$HERMES_HOME"
  unset MB_AGENTS_DIR
  PLUGIN="${AGENTS_BOARD_PLUGIN_DIR:-$HOME/.hermes/plugins/agents-board}"
  # Pin the resolved plugin so a sandbox HOME/HERMES_HOME cannot switch the runtime dependency.
  export AGENTS_BOARD_PLUGIN_DIR="$PLUGIN"
  STATE="$HERMES_HOME/cache/scratch/heartbeat-last.json"
  INBOX_DIR="$HERMES_HOME/.memory-bank/agents/inbox"
  SCRATCH="hb-scratch"
}

teardown() {
  [ -n "${TMPDIR_T:-}" ] && rm -rf "$TMPDIR_T"
}

need_plugin() {
  [ -f "$PLUGIN/registry.py" ] || skip "agents-board plugin not installed (runtime dependency)"
}

# _iso_plus <minutes> — a UTC ISO timestamp N minutes from now, for --now time travel.
_iso_plus() {
  python3 -c "from datetime import datetime, timedelta, timezone; print((datetime.now(timezone.utc) + timedelta(minutes=$1)).isoformat())"
}

# _quiet_window — a local-time window that contains now (wrap-safe), for quiet-hours config.
_quiet_window() {
  python3 - <<'PY'
from datetime import datetime, timedelta

now = datetime.now()
print((now - timedelta(hours=1)).strftime("%H:%M"), (now + timedelta(hours=1)).strftime("%H:%M"))
PY
}

# _enable_quiet <start> <end> — a gateway-shaped notify config with an active quiet window.
_enable_quiet() {
  printf 'plugins:\n  entries:\n    agents-board:\n      settings:\n        notify:\n          enabled: true\n          chat_id: "747622"\n          max_per_hour: 10\n          quiet_hours:\n            enabled: true\n            start: "%s"\n            end: "%s"\n' \
    "$1" "$2" > "$HERMES_HOME/config.yaml"
}

# _json <python-body> — read the helper's stdout JSON into `data` and run assertions on it.
_json() {
  python3 -c "import json, sys
data = json.load(sys.stdin)
$1" <<<"$output"
}

@test "heartbeat: no unread rows is quiet, exit 0, and writes no state" {
  need_plugin
  run bash "$HEARTBEAT"
  [ "$status" -eq 0 ]
  _json 'assert data["action"] == "quiet", data
assert data["rows"] == [], data
assert data["digest_text"] == "", data'
  refute_file "$STATE"
}

@test "heartbeat: a message younger than five minutes is not digested" {
  need_plugin
  run bash "$INBOX" send "$SCRATCH" "too fresh to digest"
  [ "$status" -eq 0 ]
  run bash "$HEARTBEAT"
  [ "$status" -eq 0 ]
  _json 'assert data["action"] == "quiet", data
assert data["rows"] == [], data'
  refute_file "$STATE"
}

@test "heartbeat: old pending digests once, is unchanged on rerun, and is quiet after consume" {
  need_plugin
  run bash "$INBOX" send "$SCRATCH" "first pending"
  [ "$status" -eq 0 ]
  run bash "$INBOX" send "$SCRATCH" "second pending"
  [ "$status" -eq 0 ]
  INBOX_FILE="$INBOX_DIR/$SCRATCH.md"
  POS_FILE="$INBOX_DIR/$SCRATCH.pos"
  QPOS_FILE="$INBOX_DIR/$SCRATCH.qpos"
  snapshot "$INBOX_FILE" "$TMPDIR_T/inbox.before"

  run bash "$HEARTBEAT" --now "$(_iso_plus 10)"
  [ "$status" -eq 0 ]
  _json 'assert data["action"] == "digest", data
assert "hb-scratch" in data["digest_text"], data
assert "непрочитанных байт" in data["digest_text"], data
assert len(data["rows"]) == 1, data
row = data["rows"][0]
assert row["agent"] == "hb-scratch", row
assert row["unread_bytes"] > 0, row
assert row["oldest_pending_line_iso"], row
assert row["age"].endswith(" мин"), row'
  [ -f "$STATE" ]
  python3 - "$STATE" <<'PY'
import json
import sys

state = json.load(open(sys.argv[1], encoding="utf-8"))
assert len(state.get("signature", "")) == 64, state
assert state.get("digested_at"), state
PY
  # The helper reads only: it must not create or move the delivery positions.
  refute_file "$POS_FILE"
  refute_file "$QPOS_FILE"
  assert_unchanged "$INBOX_FILE" "$TMPDIR_T/inbox.before"

  run bash "$HEARTBEAT" --now "$(_iso_plus 20)"
  [ "$status" -eq 0 ]
  _json 'assert data["action"] == "unchanged", data
assert data["digest_text"] == "", data'
  assert_unchanged "$INBOX_FILE" "$TMPDIR_T/inbox.before"

  run bash "$INBOX" read "$SCRATCH"
  [ "$status" -eq 0 ]
  token="$(printf '%s\n' "$output" | awk '/^position-token: / {print $2}')"
  [ -n "$token" ]
  run bash "$INBOX" confirm "$token"
  [ "$status" -eq 0 ]

  run bash "$HEARTBEAT" --now "$(_iso_plus 30)"
  [ "$status" -eq 0 ]
  _json 'assert data["action"] == "quiet", data
assert data["rows"] == [], data'
}

@test "heartbeat: a null-oldest corrupt tail is immediately digest-worthy, then quiet after cleanup" {
  need_plugin
  run bash "$INBOX" send "$SCRATCH" "consumed before the damage"
  [ "$status" -eq 0 ]
  run bash "$INBOX" read "$SCRATCH"
  [ "$status" -eq 0 ]
  token="$(printf '%s\n' "$output" | awk '/^position-token: / {print $2}')"
  run bash "$INBOX" confirm "$token"
  [ "$status" -eq 0 ]
  printf 'this tail is not a record and has no timestamp\n' >> "$INBOX_DIR/$SCRATCH.md"

  run bash "$HEARTBEAT"
  [ "$status" -eq 0 ]
  _json 'assert data["action"] == "digest", data
assert len(data["rows"]) == 1, data
row = data["rows"][0]
assert row["oldest_pending_line_iso"] is None, row
assert row["age"] == "неизвестен/битые записи", row
assert "неизвестен/битые записи" in data["digest_text"], data'

  # The plugin's own read consumes/quarantines the corrupt tail; then the row disappears.
  run bash "$INBOX" read "$SCRATCH" --clear-read
  [ "$status" -eq 0 ]
  run bash "$HEARTBEAT" --now "$(_iso_plus 10)"
  [ "$status" -eq 0 ]
  _json 'assert data["action"] == "quiet", data
assert data["rows"] == [], data'
}

@test "heartbeat: quiet hours hold the digest without writing state" {
  need_plugin
  run bash "$INBOX" send "$SCRATCH" "must survive the quiet window"
  [ "$status" -eq 0 ]
  window="$(_quiet_window)"
  _enable_quiet "${window% *}" "${window#* }"

  run bash "$HEARTBEAT" --now "$(_iso_plus 10)"
  [ "$status" -eq 0 ]
  _json 'assert data["action"] == "quiet", data
assert len(data["rows"]) == 1, data
assert data["digest_text"] == "", data'
  refute_file "$STATE"

  rm -f "$HERMES_HOME/config.yaml"
  run bash "$HEARTBEAT" --now "$(_iso_plus 10)"
  [ "$status" -eq 0 ]
  _json 'assert data["action"] == "digest", data'
}

@test "heartbeat: a hostile CWD cannot shadow a stdlib module in any CLI" {
  need_plugin
  POISON="$TMPDIR_T/poison"
  mkdir -p "$POISON"
  cat > "$POISON/inspect.py" <<'PY'
raise RuntimeError("poisoned inspect.py shadowed the stdlib")
PY
  cat > "$POISON/json.py" <<'PY'
raise RuntimeError("poisoned json.py shadowed the stdlib")
PY

  run bash -c "cd '$POISON' && bash '$HEARTBEAT'"
  [ "$status" -eq 0 ]
  _json 'assert data["action"] == "quiet", data'

  run bash -c "cd '$POISON' && bash '$INBOX' pending --json"
  [ "$status" -eq 0 ]
  [ "$output" = "[]" ]

  run bash -c "cd '$POISON' && bash '$AGENTS' status --json"
  [ "$status" -eq 0 ]
  [ "$output" = "[]" ]

  run bash -c "cd '$POISON' && bash '$AGENTS' peek ghost"
  [ "$status" -eq 1 ]
  assert_substring "$output" "peek_unresolved"

  run bash -c "cd '$POISON' && bash '$PEEK' ghost"
  [ "$status" -eq 1 ]
  assert_substring "$output" "peek_unresolved"

  run bash -c "cd '$POISON' && bash '$NOTIFY' 'poison check'"
  [ "$status" -eq 4 ]
  assert_substring "$output" "disabled"
}

@test "heartbeat: a missing plugin is exit 3, never a fallback" {
  run env AGENTS_BOARD_PLUGIN_DIR="$TMPDIR_T/absent" bash "$HEARTBEAT"
  [ "$status" -eq 3 ]
  assert_substring "$output" "agents-board plugin was not found"
}
