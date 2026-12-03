#!/usr/bin/env bats
# mb-notify-send.sh — one owner-chat line through the agents-board notify seam.
#
# The script must reuse the plugin's Notifier (config, token, quiet hours, max_per_hour
# bucket) instead of reimplementing Telegram delivery. Tests mock the exact seam the
# plugin documents — urllib.request.urlopen inside notify._post — via a sitecustomize
# on PYTHONPATH, so the real notify module, config parser and quiet-hours logic run.
# The token comes from $HERMES_HOME/.env and must never reach stdout or stderr.

load lib/assert

setup() {
  REPO_ROOT="$(cd "$(dirname "$BATS_TEST_FILENAME")/../.." && pwd)"
  NOTIFY="$REPO_ROOT/scripts/mb-notify-send.sh"
  TMPDIR_T="$(mktemp -d)"
  export HERMES_HOME="$TMPDIR_T/home"
  mkdir -p "$HERMES_HOME"
  unset MB_AGENTS_DIR AGENTS_BOARD_PLUGIN_DIR TELEGRAM_BOT_TOKEN
  export FAKE_NOTIFY_LOG="$TMPDIR_T/seam.log"
  mkdir -p "$TMPDIR_T/site"
  cat > "$TMPDIR_T/site/sitecustomize.py" <<'PY'
import json
import os
import urllib.request


class _Reply:
    def __init__(self, body):
        self._body = body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self):
        return self._body


def _fake_urlopen(request, timeout=None):
    if os.environ.get("FAKE_NOTIFY_FAIL") == "1":
        raise OSError("simulated network failure")
    log = os.environ.get("FAKE_NOTIFY_LOG")
    if log:
        with open(log, "a", encoding="utf-8") as stream:
            stream.write(request.data.decode("utf-8") + "\n")
    body = os.environ.get("FAKE_NOTIFY_REPLY") or (
        '{"ok":true,"result":{"message_id":777,"chat":{"id":747622}}}'
    )
    return _Reply(body.encode("utf-8"))


urllib.request.urlopen = _fake_urlopen
PY
  export PYTHONPATH="$TMPDIR_T/site${PYTHONPATH:+:$PYTHONPATH}"
}

teardown() {
  [ -n "${TMPDIR_T:-}" ] && rm -rf "$TMPDIR_T"
}

need_plugin() {
  PLUGIN="${AGENTS_BOARD_PLUGIN_DIR:-$HOME/.hermes/plugins/agents-board}"
  [ -f "$PLUGIN/registry.py" ] || skip "agents-board plugin not installed (runtime dependency)"
}

# _enable_notify [start end] — a real gateway-shaped config.yaml plus a token in .env.
_enable_notify() {
  local start="${1:-}" end="${2:-}"
  {
    printf 'plugins:\n  entries:\n    agents-board:\n      settings:\n        notify:\n'
    printf '          enabled: true\n          chat_id: "747622"\n          max_per_hour: 10\n'
    if [ -n "$start" ]; then
      printf '          quiet_hours:\n            enabled: true\n            start: "%s"\n            end: "%s"\n' "$start" "$end"
    fi
  } > "$HERMES_HOME/config.yaml"
  printf 'TELEGRAM_BOT_TOKEN=fake-secret-token-123\n' > "$HERMES_HOME/.env"
}

# _quiet_window — a window that contains the current local time (wrap-safe).
_quiet_window() {
  python3 - <<'PY'
from datetime import datetime, timedelta

now = datetime.now()
print((now - timedelta(hours=1)).strftime("%H:%M"), (now + timedelta(hours=1)).strftime("%H:%M"))
PY
}

# _fake_rate_limited_plugin — a faithful module-surface stub whose bucket is empty.
_fake_rate_limited_plugin() {
  mkdir -p "$TMPDIR_T/stub"
  printf '# marker only: registry.py proves the plugin directory exists\n' > "$TMPDIR_T/stub/registry.py"
  cat > "$TMPDIR_T/stub/scrub.py" <<'PY'
def clean(value, limit=None):
    text = " ".join(str(value or "").split())
    return text[:limit] if limit else text
PY
  cat > "$TMPDIR_T/stub/notify.py" <<'PY'
class NotifyConfig:
    can_send = True
    chat_id = "747622"
    problems = ()
    max_per_hour = 10

    @classmethod
    def from_home(cls, home):
        return cls()


class _Bucket:
    def take(self):
        return False


class Notifier:
    def __init__(self, config):
        self.bucket = _Bucket()

    def send(self, text, receipt=None):
        raise AssertionError("a rate-limited digest must not send")


def export_env_token(home):
    return "fake"


def in_quiet_hours(config, moment=None):
    return False
PY
  export AGENTS_BOARD_PLUGIN_DIR="$TMPDIR_T/stub"
}

@test "notify-send: one text through the plugin seam, receipt printed, token never echoed" {
  need_plugin
  _enable_notify
  run bash "$NOTIFY" "digest: two messages"
  [ "$status" -eq 0 ]
  assert_substring "$output" '"sent": true'
  assert_substring "$output" '"message_id": 777'
  assert_substring "$output" '"chat_id": 747622'
  refute_substring "$output" "fake-secret-token-123"
  [ -s "$FAKE_NOTIFY_LOG" ]
  assert_grep -qF "chat_id=747622" "$FAKE_NOTIFY_LOG"
  assert_grep -qF "text=digest%3A+two+messages" "$FAKE_NOTIFY_LOG"
}

@test "notify-send: quiet hours suppress a non-urgent digest with exit 5" {
  need_plugin
  window="$(_quiet_window)"
  _enable_notify "${window% *}" "${window#* }"
  run bash "$NOTIFY" "night digest"
  [ "$status" -eq 5 ]
  assert_substring "$output" "quiet hours"
  [ ! -s "$FAKE_NOTIFY_LOG" ] || return 1
}

@test "notify-send: notify disabled is honest (exit 4) and never calls the seam" {
  need_plugin
  run bash "$NOTIFY" "hello"
  [ "$status" -eq 4 ]
  assert_substring "$output" "disabled"
  [ ! -s "$FAKE_NOTIFY_LOG" ] || return 1
}

@test "notify-send: a rate-limited digest is honest (exit 6) and never sends" {
  _fake_rate_limited_plugin
  run bash "$NOTIFY" "hello"
  [ "$status" -eq 6 ]
  assert_substring "$output" "rate"
  [ ! -s "$FAKE_NOTIFY_LOG" ] || return 1
}

@test "notify-send: a missing plugin is exit 3, never a fallback" {
  run env AGENTS_BOARD_PLUGIN_DIR="$TMPDIR_T/absent" bash "$NOTIFY" "hello"
  [ "$status" -eq 3 ]
  assert_substring "$output" "agents-board plugin was not found"
}

@test "notify-send: an empty text is a usage error, exit 2" {
  need_plugin
  run bash "$NOTIFY" ""
  [ "$status" -eq 2 ]
}
