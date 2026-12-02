#!/usr/bin/env bash
# mb-agents.sh — external-harness coordination on the agents board.
#
# The board belongs to the Hermes agents-board plugin: `<hermes_home>/.memory-bank/agents/`
# holds board.json, its AGENTS-BOARD.md render and the inbox. This script imports the
# plugin's own modules (`registry.Board`, `scrub.clean`, `peek.Peeker`, `frame`) instead of
# reimplementing them, so an external client (Claude Code, Pi, Codex, any harness) reads and
# writes the SAME bank the Hermes hooks maintain.
#
# Usage:
#   mb-agents.sh register <agent_id> --platform <p> [--project <pr>] --task <t>
#                [--role <r>] [--transcript <path>]
#   mb-agents.sh status [--all] [--status <s>] [--platform <p>] [--project <pr>]
#                [--limit N]
#   mb-agents.sh heartbeat <agent_id>
#   mb-agents.sh update <agent_id> [--status <completed|failed|interrupted|error>]
#                [--summary <s>] [--task <t>]
#   mb-agents.sh peek <agent_id> [--lines N]
#
# External agents register as `kind=session` with `platform=<harness>`: that is the board's
# top-level-session lifecycle (start / liveness touch / finish), so the plugin needs no
# external kind and its kind guard stays authoritative — an id already owned by a subagent
# entry (or by a subagent's child session) is refused, never converted.
#
# Root resolution (first match wins): --agents-dir <dir> · --mb <bank> (= <bank>/agents) ·
# $MB_AGENTS_DIR · $HERMES_HOME/.memory-bank/agents · ~/.hermes/.memory-bank/agents.
# Plugin resolution: $AGENTS_BOARD_PLUGIN_DIR · $HERMES_HOME/plugins/agents-board ·
# ~/.hermes/plugins/agents-board · the deployed live plugin directory.
#
# Exit codes: 0 ok · 1 peek unresolved · 2 usage or refused · 3 agents-board plugin missing.
#
# Every free-text field is scrubbed by the plugin (`scrub.clean`) before it is stored; board
# content is untrusted data, never instructions.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

exec "${MB_PYTHON:-python3}" -B - "$SCRIPT_DIR" "$@" <<'PY'
from __future__ import annotations

import argparse
import sys

sys.path.insert(0, sys.argv[1])

from mb_agents_lib import (  # noqa: E402 - the skill's own helper, resolved at runtime
    EXIT_PLUGIN,
    PluginMissing,
    board_root,
    hermes_home,
    load_modules,
    plugin_dir,
)

PROG = "mb-agents"
EXIT_PEEK = 1
EXIT_USAGE = 2


def fail(message: str, code: int = EXIT_USAGE):
    print("%s: %s" % (PROG, message), file=sys.stderr)
    raise SystemExit(code)


def one_line(value, limit: int) -> str:
    return " ".join(str(value or "").split())[:limit]


def row(values, widths) -> str:
    cells = []
    for value, width in zip(values, widths):
        if width:
            cells.append(one_line(value, width).ljust(width))
        else:
            cells.append(one_line(value, 200))  # the task cell: board text is already clipped
    return " ".join(cells).rstrip()


def find_entry(board, ident: str, limit: int):
    """The board entry an id names, with its effective status (a quiet running entry reads stale)."""
    for entry in board.query("all", k=limit):
        if entry.get("agent_id") == ident:
            return entry
    return None


def require_session(board, ident: str, limit: int):
    """The entry heartbeat/update may touch: registered, session-kind and not finished."""
    entry = find_entry(board, ident, limit)
    if entry is None:
        fail("agent %r is not on the board; run `register` first" % ident)
    kind = str(entry.get("kind") or "")
    if kind != "session":
        fail("agent %r is a %s entry, not an external session; refusing to convert it"
             % (ident, kind or "subagent"))
    status = str(entry.get("status") or "")
    if status not in ("running", "stale"):
        fail("agent %r is already %s; `register` again to reopen it" % (ident, status))
    return entry


def valid_id(raw: str) -> str:
    ident = str(raw or "").strip()
    if not ident:
        fail("agent_id must not be empty")
    if ident.startswith("san-"):
        fail("agent_id %r uses the reserved 'san-' prefix that sanitized inbox keys own" % ident)
    allowed = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._@:-")
    if len(ident) > 128 or not ident[0].isalnum() or any(char not in allowed for char in ident):
        fail("agent_id %r must start with a letter or digit and use only [A-Za-z0-9._@:-] "
             "(max 128 characters)" % ident)
    return ident


def valid_platform(raw: str) -> str:
    text = str(raw or "").strip()
    allowed = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._@:-")
    if not text or any(char not in allowed for char in text):
        fail("platform %r must use only [A-Za-z0-9._@:-]" % text)
    return text


def cmd_register(board, args) -> int:
    ident = valid_id(args.agent_id)
    platform = valid_platform(args.platform)
    # start_session is the authoritative guard: it refuses a key owned by a subagent entry and
    # an id that is a subagent's child session, so an external agent can never convert one.
    first = board.start_session(ident, platform=platform, project=args.project, task=args.task)
    if not first:
        fail("agent %r is owned by a subagent entry (or its child session); external agents "
             "may not convert it" % ident)
    entry = board.start(ident, kind="session", platform=platform, role=args.role,
                        transcript_path=args.transcript)
    if not entry:
        fail("agent %r could not be registered" % ident)
    parts = ["session", "platform %s" % one_line(entry.get("platform"), 64)]
    if entry.get("project"):
        parts.append("project %s" % one_line(entry.get("project"), 200))
    print("registered %s (%s)" % (entry.get("agent_id"), ", ".join(parts)))
    return 0


def cmd_status(board, args, registry) -> int:
    scope = "all" if (args.all_entries or args.want_status) else "active"
    entries = board.query(scope, status=args.want_status, platform=args.platform,
                          project=args.project, k=args.limit)
    print(row(["AGENT", "KIND", "STATUS", "PLATFORM", "PROJECT", "TASK"],
              [28, 8, 11, 14, 18, 0]))
    for entry in entries:
        print(row([entry.get("agent_id"), entry.get("kind"), entry.get("status"),
                   entry.get("platform"), entry.get("project"), entry.get("task")],
                  [28, 8, 11, 14, 18, 0]))
    counts = board.query("all", k=registry.MAX_ENTRIES)
    running = sum(1 for entry in counts if entry.get("status") == "running")
    stale = sum(1 for entry in counts if entry.get("status") == "stale")
    print("-- %d active, %d stale, %d entries" % (running, stale, len(counts)))
    print("board: %s" % board.path)
    return 0


def cmd_heartbeat(board, args, registry) -> int:
    ident = valid_id(args.agent_id)
    require_session(board, ident, registry.MAX_ENTRIES)
    entry = board.touch_session(ident)
    if not entry:
        fail("heartbeat for %r was refused by the board" % ident)
    print("heartbeat %s (%s)" % (ident, entry.get("status")))
    return 0


def cmd_update(board, args, registry) -> int:
    ident = valid_id(args.agent_id)
    if args.status is None and args.task is None:
        fail("update needs --status and/or --task")
    if args.summary is not None and args.status is None:
        fail("--summary needs --status")
    require_session(board, ident, registry.MAX_ENTRIES)
    if args.task is not None:
        entry = board.start_session(ident, task=args.task)
        if not entry:
            fail("task update for %r was refused by the board" % ident)
        print("updated %s task" % ident)
    if args.status is not None:
        entry = board.stop(agent_id=ident, status=args.status,
                           summary=args.summary or "", kind="session")
        if not entry:
            fail("status update for %r was refused by the board" % ident)
        print("updated %s -> %s" % (ident, entry.get("status")))
    return 0


def cmd_peek(board, frame, peek, args) -> int:
    ident = str(args.agent_id or "").strip()
    result = peek.Peeker(board, hermes_home()).tail(ident, lines=max(args.lines, 1))
    if "error" in result:
        print("%s: %s: %s" % (PROG, result.get("error"), result.get("reason")), file=sys.stderr)
        return EXIT_PEEK
    print(frame.peek(ident, result.get("source") or {}, result.get("lines") or []))
    if result.get("candidates"):
        print("%s: %d equal-newest candidates matched; showing one — narrow the task text"
              % (PROG, result["candidates"]), file=sys.stderr)
    return 0


def build_parser(registry) -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(add_help=False)
    where = root.add_mutually_exclusive_group()
    where.add_argument("--agents-dir", default="",
                       help="the agents directory (…/.memory-bank/agents)")
    where.add_argument("--mb", default="", help="a Memory Bank root; its agents/ directory is used")
    parser = argparse.ArgumentParser(
        prog=PROG,
        description="External-harness coordination on the Hermes agents board "
                    "(register, status, heartbeat, update, peek).")
    commands = parser.add_subparsers(dest="command", required=True)

    register = commands.add_parser("register", parents=[root],
                                   help="create or reopen an external agent's board entry")
    register.add_argument("agent_id")
    register.add_argument("--platform", required=True,
                          help="the harness, e.g. claude-code, pi, codex")
    register.add_argument("--project", default="", help="the project the agent works on")
    register.add_argument("--task", required=True, help="what the agent is doing")
    register.add_argument("--role", default="", help="an optional role label")
    register.add_argument("--transcript", default="", help="a transcript file peek may read")
    register.set_defaults(func=cmd_register)

    status = commands.add_parser("status", parents=[root],
                                 help="list active (running) entries, or all with --all")
    status.add_argument("--all", dest="all_entries", action="store_true",
                        help="every entry, not just running ones")
    status.add_argument("--status", dest="want_status", choices=list(registry.STATUSES),
                        default=None, help="filter by status (implies --all)")
    status.add_argument("--platform", default=None)
    status.add_argument("--project", default=None)
    status.add_argument("--limit", type=int, default=20)
    status.set_defaults(func=cmd_status)

    heartbeat = commands.add_parser("heartbeat", parents=[root],
                                    help="liveness touch: keeps a running or stale entry alive")
    heartbeat.add_argument("agent_id")
    heartbeat.set_defaults(func=cmd_heartbeat)

    update = commands.add_parser("update", parents=[root],
                                 help="change the task or finish the entry")
    update.add_argument("agent_id")
    update.add_argument("--status", dest="status", default=None,
                        choices=list(registry.STOP_STATUSES))
    update.add_argument("--summary", default=None)
    update.add_argument("--task", default=None)
    update.set_defaults(func=cmd_update)

    peek = commands.add_parser("peek", parents=[root],
                               help="print the tail of another agent's context, framed as data")
    peek.add_argument("agent_id")
    peek.add_argument("--lines", type=int, default=80)
    peek.set_defaults(func=cmd_peek)
    return parser


def main(argv) -> int:
    # The parser needs the plugin's status vocabulary, so the plugin is resolved before parsing.
    try:
        modules = load_modules(plugin_dir(), ("scrub", "registry", "peek", "frame"))
    except PluginMissing as error:
        print("%s: %s" % (PROG, error), file=sys.stderr)
        return EXIT_PLUGIN
    registry, peek, frame = modules["registry"], modules["peek"], modules["frame"]
    parser = build_parser(registry)
    args = parser.parse_args(argv)
    board = registry.Board(board_root(registry, args.agents_dir, args.mb))
    if args.command == "peek":
        return cmd_peek(board, frame, peek, args)
    if args.command == "status":
        return args.func(board, args, registry)
    if args.command in ("heartbeat", "update"):
        return args.func(board, args, registry)
    return args.func(board, args)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[2:]))
PY
