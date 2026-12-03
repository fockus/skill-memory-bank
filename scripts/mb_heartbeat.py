#!/usr/bin/env python3
"""The whole heartbeat decision for the coordination relay — one JSON line, no send, no LLM.

A cron job every 15 minutes must not embed Python in its prompt: a prompt that carries a heredoc
is the thing that breaks when the working directory, the interpreter or a leader's copy changes.
This helper owns the decision instead, and the prompt only routes its answer:

    action == "digest"    -> hand digest_text to scripts/mb-notify-send.sh
    action == "unchanged" -> nothing (the same pending rows were already digested)
    action == "quiet"     -> nothing (no digest-worthy rows, or quiet hours hold them)

What it does, in order:

* reads pending inboxes with the plugin's own read-only math (``max(.pos, .qpos)`` and the
  segment parser, exactly what ``mb-inbox.sh pending`` prints) — it never takes a lock, never
  opens an inbox for append and never writes ``.pos``/``.qpos``;
* keeps only rows whose oldest pending record is at least five minutes old. A row whose
  ``oldest_pending_line_iso`` is ``null`` (a corrupt or unparseable tail) is digest-worthy
  immediately and is labelled ``неизвестен/битые записи`` — previously those rows were dropped
  forever, which made a damaged inbox invisible;
* computes a canonical-row sha256 signature (agent, unread bytes, oldest timestamp; the human
  age label is deliberately excluded, so time passing alone cannot re-digest) and compares it
  with the state file (``$HERMES_HOME/cache/scratch/heartbeat-last.json`` by default);
* honours quiet hours before writing state: a held digest leaves the state untouched, so the
  same rows fire again after the quiet window instead of being lost;
* prints one JSON object ``{action, digest_text, rows}`` and exits 0. A missing plugin is exit
  3 and a usage error exit 2, like every other agents-board client.

The actual Telegram send is NOT here: ``mb-notify-send.sh`` owns the token, the Bot API and the
receipt. This helper only decides; a send failure is best-effort visibility and never touches
the inbox.

CWD safety: every skill CLI runs Python with ``-P`` (no cwd/script-dir prelude on ``sys.path``),
and this file adds its own directory explicitly before importing ``mb_agents_lib``. A hostile
working directory cannot shadow a stdlib module.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from mb_agents_lib import (  # noqa: E402 - the skill's own helper, resolved at runtime
    EXIT_PLUGIN,
    PluginMissing,
    board_root,
    hermes_home,
    load_modules,
    plugin_dir,
)

PROG = "mb-heartbeat"
EXIT_USAGE = 2
DEFAULT_MIN_AGE_MINUTES = 5
NULL_AGE_LABEL = "неизвестен/битые записи"
STATE_RELATIVE = ("cache", "scratch", "heartbeat-last.json")


def _parse_iso(value: str) -> datetime:
    """Parse an ISO timestamp, treating a naive one as UTC (the inbox always writes UTC)."""
    moment = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment


def pending_rows(inbox, root) -> list[dict]:
    """Read unread state per inbox without consuming a byte — the plugin's own math.

    Mirrors ``mb-inbox.sh pending``: effective position = ``max(.pos, .qpos)`` exactly like
    ``Inbox.has_new``, and the oldest record is read with the inbox module's read-only segment
    parser. Nothing opens a file for append or touches a position file.
    """
    box = inbox.Inbox(root)
    rows: list[dict] = []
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
    return rows


def digest_rows(pending: list[dict], now: datetime, min_age_minutes: int) -> list[dict]:
    """Keep rows older than the threshold; a null/unparseable oldest is immediately worthy."""
    cutoff = now - timedelta(minutes=max(min_age_minutes, 0))
    rows: list[dict] = []
    for row in pending:
        oldest = row["oldest_pending_line_iso"]
        moment = None
        if oldest is not None:
            try:
                moment = _parse_iso(oldest)
            except ValueError:
                moment = None  # corrupt tail: digest it now rather than hide it forever
        if moment is not None and moment > cutoff:
            continue
        if moment is None:
            age = NULL_AGE_LABEL
        else:
            minutes = int(max((now - moment).total_seconds(), 0.0) // 60)
            age = "%d мин" % minutes
        rows.append(dict(row, age=age))
    return rows


def render_digest(rows: list[dict]) -> str:
    """One compact owner-facing message; deterministic for a given row set."""
    lines = ["agents-board: непрочитанные сообщения ждут:"]
    for row in rows:
        lines.append("%s → %d непрочитанных байт, возраст: %s"
                     % (row["agent"], row["unread_bytes"], row["age"]))
    lines.append("Закрой их, написав агенту.")
    return "\n".join(lines)


def signature(rows: list[dict]) -> str:
    """Canonical-row sha256: machine fields only, sorted, no whitespace variance."""
    canonical = [{"agent": row["agent"], "unread_bytes": row["unread_bytes"],
                  "oldest_pending_line_iso": row["oldest_pending_line_iso"]}
                 for row in sorted(rows, key=lambda row: row["agent"])]
    payload = json.dumps(canonical, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def state_path(raw: str) -> Path:
    """Explicit ``--state`` path, else ``$HERMES_HOME/cache/scratch/heartbeat-last.json``."""
    if raw:
        return Path(raw).expanduser()
    return hermes_home().joinpath(*STATE_RELATIVE)


def load_signature(path: Path) -> str:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    value = data.get("signature") if isinstance(data, dict) else ""
    return str(value or "")


def write_state(path: Path, digest: str, now: datetime) -> None:
    """Atomic publish, so a reader never sees a half-written state file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(dir=str(path.parent), prefix=".heartbeat-last.",
                                             suffix=".tmp")
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            json.dump({"signature": digest,
                       "digested_at": now.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")},
                      stream)
        os.replace(temporary, path)
    except BaseException:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog=PROG,
        description="Decide the coordination heartbeat: digest / unchanged / quiet. "
                    "Read-only; the Telegram send belongs to mb-notify-send.sh.")
    where = parser.add_mutually_exclusive_group()
    where.add_argument("--agents-dir", default="",
                       help="the agents directory (…/.memory-bank/agents)")
    where.add_argument("--mb", default="", help="a Memory Bank root; its agents/ directory is used")
    parser.add_argument("--state", default="",
                        help="state file (default: <hermes home>/cache/scratch/heartbeat-last.json)")
    parser.add_argument("--now", default="",
                        help="ISO timestamp to evaluate ages against (default: now UTC; tests)")
    parser.add_argument("--min-age-minutes", type=int, default=DEFAULT_MIN_AGE_MINUTES,
                        help="age threshold before a row is digested (default: 5)")
    args = parser.parse_args(argv)

    now = _parse_iso(args.now) if args.now else datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)

    try:
        modules = load_modules(plugin_dir(), ("scrub", "registry", "inbox", "notify"))
    except PluginMissing as error:
        print("%s: %s" % (PROG, error), file=sys.stderr)
        return EXIT_PLUGIN
    inbox, notify = modules["inbox"], modules["notify"]
    root = board_root(modules["registry"], args.agents_dir, args.mb)

    rows = digest_rows(pending_rows(inbox, root), now, args.min_age_minutes)
    if not rows:
        print(json.dumps({"action": "quiet", "digest_text": "", "rows": []}, ensure_ascii=False))
        return 0

    # Quiet hours hold the digest: no state write, so the same rows fire after the window.
    config = notify.NotifyConfig.from_home(hermes_home())
    if notify.in_quiet_hours(config, datetime.now()):
        print(json.dumps({"action": "quiet", "digest_text": "", "rows": rows},
                         ensure_ascii=False))
        return 0

    state = state_path(args.state)
    digest = signature(rows)
    if digest == load_signature(state):
        print(json.dumps({"action": "unchanged", "digest_text": "", "rows": rows},
                         ensure_ascii=False))
        return 0

    write_state(state, digest, now)
    print(json.dumps({"action": "digest", "digest_text": render_digest(rows), "rows": rows},
                     ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
