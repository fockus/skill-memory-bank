#!/usr/bin/env bash
# mb-notify-send.sh — one owner-chat line through the agents-board notify seam.
#
# The heartbeat relay must be able to put a compact digest into the owner's Telegram chat
# WITHOUT reimplementing the plugin's delivery: this script imports the installed plugin's
# own `notify` module (through mb_agents_lib.py: one synthetic package, the plugin `__init__`
# is never executed) and uses the same Notifier the gateway hooks use.
#
# What is reused from the plugin's failure-notify path:
#   * settings.notify from the gateway config.yaml (enabled, chat_id, events, max_per_hour,
#     quiet_hours) — read with NotifyConfig.from_home(), the same CLI path mb-inbox --urgent uses;
#   * TELEGRAM_BOT_TOKEN from the process env or <hermes home>/.env (never printed or stored);
#   * quiet hours APPLY: a heartbeat digest is visibility, not an emergency (unlike urgent);
#   * the max_per_hour policy numbers (default 10) are enforced by Notifier.bucket — but the
#     bucket is process-local, so this one-shot CLI starts with a full bucket and the gateway's
#     failure notifications keep their own bucket. The policy is the same; starvation between
#     them is impossible in either direction.
#
# Usage: mb-notify-send.sh "<text>"    (one text argument; scrubbed and clipped to 3500 chars)
# Exit codes: 0 sent (receipt JSON on stdout) · 2 usage · 3 plugin missing · 4 notify
# disabled/unconfigured or token missing · 5 quiet hours · 6 rate limited (defensive: a fresh
# process starts with a full bucket, so a one-shot CLI cannot reach this) · 7 send failed.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

exec "${MB_PYTHON:-python3}" -B -P - "$SCRIPT_DIR" "$@" <<'PY'
from __future__ import annotations

import json
import sys
from datetime import datetime

sys.path.insert(0, sys.argv[1])

from mb_agents_lib import (  # noqa: E402 - the skill's own helper, resolved at runtime
    EXIT_PLUGIN,
    PluginMissing,
    hermes_home,
    load_modules,
    plugin_dir,
)

PROG = "mb-notify-send"
EXIT_USAGE = 2
EXIT_DISABLED = 4
EXIT_QUIET = 5
EXIT_RATE_LIMITED = 6
EXIT_SEND_FAILED = 7
MAX_TEXT = 3500  # Telegram allows 4096; keep room for URL-encoding overhead


def fail(message: str, code: int) -> int:
    print("%s: %s" % (PROG, message), file=sys.stderr)
    return code


def main(argv) -> int:
    if len(argv) != 1 or not argv[0].strip():
        return fail('usage: mb-notify-send.sh "<text>"', EXIT_USAGE)
    text = argv[0]
    home = hermes_home()
    try:
        modules = load_modules(plugin_dir(), ("scrub", "notify"))
    except PluginMissing as error:
        return fail(str(error), EXIT_PLUGIN)
    notify, scrub = modules["notify"], modules["scrub"]
    config = notify.NotifyConfig.from_home(home)
    if not config.can_send:
        details = "; ".join(config.problems) or "notify.enabled is false or chat_id is unset"
        return fail("notify is disabled or unconfigured, nothing sent (%s)" % details,
                    EXIT_DISABLED)
    if not notify.export_env_token(home):
        return fail("TELEGRAM_BOT_TOKEN is not set and %s/.env has none, nothing sent" % home,
                    EXIT_DISABLED)
    if notify.in_quiet_hours(config, datetime.now()):
        return fail("quiet hours are active, nothing sent (digests are non-urgent)", EXIT_QUIET)
    notifier = notify.Notifier(config)
    if not notifier.bucket.take():
        return fail("rate limit reached (%d/h, process-local bucket), nothing sent"
                    % config.max_per_hour, EXIT_RATE_LIMITED)
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    message = scrub.clean("; ".join(lines), MAX_TEXT)
    if not message:
        return fail("the text is empty after scrubbing, nothing sent", EXIT_USAGE)
    receipt = {}
    if not notifier.send(message, receipt):
        return fail("the Bot API send failed, nothing sent", EXIT_SEND_FAILED)
    print(json.dumps({"sent": True, "message_id": receipt.get("message_id"),
                      "chat_id": receipt.get("chat_id")}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[2:]))
PY
