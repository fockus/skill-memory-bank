#!/usr/bin/env bash
# mb-inbox.sh — peer messages for agents, usable without the Hermes runtime.
#
# Thin wrapper over the agents-board plugin's own inbox module: it imports `inbox` (and the
# `registry` it resolves ids through) from the installed plugin and calls `inbox.main()`, the
# very CLI the plugin ships. Nothing about the record format, at-least-once semantics or the
# `san-` reserved prefix is reimplemented here.
#
#   mb-inbox.sh send <agent_id> <text>          append one message (scrubbed, clipped to 500 chars)
#   mb-inbox.sh read <agent_id> [--clear-read]  print unread messages and a position token on stderr;
#                                               --clear-read consumes the printed batch immediately
#   mb-inbox.sh confirm <token>                acknowledge just the batch named by the token
#   mb-inbox.sh pending [--json]               list unread state without consuming: per agent the
#                                               unread byte count and the oldest pending timestamp;
#                                               --json prints [{"agent","unread_bytes",
#                                               "oldest_pending_line_iso"}]. Read-only: no lock,
#                                               no .pos/.qpos write, never opens for append.
#
# Root resolution: a leading `--agents-dir <dir>` or `--mb <bank>` pair, then $MB_AGENTS_DIR,
# then $HERMES_HOME/.memory-bank/agents, then ~/.hermes/.memory-bank/agents.
#
# Exit codes: 0 ok · 2 usage error (argparse) or a reserved "san-" id · 3 plugin missing.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

exec "${MB_PYTHON:-python3}" -B -P - "$SCRIPT_DIR" "$@" <<'PY'
from __future__ import annotations

import json
import sys

sys.path.insert(0, sys.argv[1])

from mb_agents_lib import (  # noqa: E402 - the skill's own helper, resolved at runtime
    EXIT_PLUGIN,
    PluginMissing,
    board_root,
    load_modules,
    plugin_dir,
)

PROG = "mb-inbox"


def pending(inbox, root, argv) -> int:
    """Print unread state per inbox without consuming a byte (no lock, no writes).

    The math is the plugin's own: effective position = max(.pos, .qpos), exactly what
    ``Inbox.has_new`` uses. The oldest record is read with the inbox module's read-only
    segment parser; nothing here opens a file for append or touches a position file.
    """
    as_json = False
    for arg in argv:
        if arg == "--json":
            as_json = True
        else:
            print("%s: pending: unexpected argument %r (usage: pending [--json])"
                  % (PROG, arg), file=sys.stderr)
            return 2
    box = inbox.Inbox(root)
    rows = []
    try:
        names = sorted(entry.name for entry in box.dir.iterdir() if entry.name.endswith(".md"))
    except OSError:
        names = []
    for name in names:
        key = name[:-3]
        path = box.dir / name
        try:
            size = path.stat().st_size
        except OSError:
            continue
        if size <= 0:
            continue
        try:
            position = max(box._position(key, size), box._quarantine(key, size))
        except OSError:
            continue
        if position >= size:
            continue
        oldest = None
        try:
            with path.open("rb") as stream:
                for _offset, segment in inbox._segments(stream, position, size):
                    if not isinstance(segment, bytes):
                        continue
                    record = inbox._parse(segment)
                    if record is not None:
                        oldest = record["at"]
                        break
        except OSError:
            oldest = None
        rows.append({"agent": key, "unread_bytes": size - position,
                     "oldest_pending_line_iso": oldest})
    rows.sort(key=lambda row: (row["oldest_pending_line_iso"] or "9999", row["agent"]))
    if as_json:
        print(json.dumps(rows, ensure_ascii=False))
        return 0
    if not rows:
        print("%s: no unread messages" % PROG)
        return 0
    for row in rows:
        print("%s: %d unread bytes, oldest %s" % (
            row["agent"], row["unread_bytes"],
            row["oldest_pending_line_iso"] or "(no parseable record)"))
    return 0


def main(argv) -> int:
    agents_dir = ""
    mb = ""
    rest = list(argv)
    while len(rest) >= 2 and rest[0] in ("--agents-dir", "--mb"):
        if rest[0] == "--agents-dir":
            agents_dir = rest[1]
        else:
            mb = rest[1]
        rest = rest[2:]
    try:
        modules = load_modules(plugin_dir(), ("scrub", "registry", "inbox"))
    except PluginMissing as error:
        print("%s: %s" % (PROG, error), file=sys.stderr)
        return EXIT_PLUGIN
    registry, inbox = modules["registry"], modules["inbox"]
    root = board_root(registry, agents_dir, mb)
    if rest and rest[0] == "pending":
        return pending(inbox, root, rest[1:])
    board = registry.Board(root)
    return inbox.main(rest, board=board)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[2:]))
PY
