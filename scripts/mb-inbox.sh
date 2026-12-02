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
#
# Root resolution: a leading `--agents-dir <dir>` or `--mb <bank>` pair, then $MB_AGENTS_DIR,
# then $HERMES_HOME/.memory-bank/agents, then ~/.hermes/.memory-bank/agents.
#
# Exit codes: 0 ok · 2 usage error (argparse) or a reserved "san-" id · 3 plugin missing.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

exec "${MB_PYTHON:-python3}" -B - "$SCRIPT_DIR" "$@" <<'PY'
from __future__ import annotations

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
    board = registry.Board(board_root(registry, agents_dir, mb))
    return inbox.main(rest, board=board)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[2:]))
PY
