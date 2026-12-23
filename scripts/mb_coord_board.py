#!/usr/bin/env python3
"""Board model behind `mb-coord.sh active` and `mb-coord.sh compact`.

Usage (through mb-coord.sh, which resolves the bank and holds the append lock for compact):
  mb_coord_board.py active  <board> <tail_n>
  mb_coord_board.py compact <board> <archive_dir> <keep_days> [--dry-run] [--quiet] [--min-age=N]

The board is live state, the archive is the journal. What stays on the board:
  - open items: a FREEZE without LIFT, a HANDOVER or BLOCKED without ACK, a legacy freeze;
  - the newest STATUS of each track that is not finished, while it is at most keep_days old or
    its track is running in a team.json or has an `active` console (mb_consoles.py);
  - the last MB_COORD_KEEP_LAST entries, so a sender still reads the answer it got;
  - entries with no date in the heading (nothing tells how old they are);
  - with a minimum age of N days (MB_COORD_MIN_AGE_DAYS, default 0), everything younger than that.
Everything else moves verbatim to <archive_dir>/<YYYY-MM>.md, by the date in its heading.

Who works on what is read from <bank>/reports/*/team.json, the state the team commands keep, not
from what an agent remembered to write: a finished track has no STATUS and the `contract:<topic>`
freeze of a wave ends with its last track.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import json
import os
import re
import sys
from pathlib import Path

# Explicit: `python3 -P` / PYTHONSAFEPATH do not put the script dir on sys.path.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from mb_consoles import active_tracks  # noqa: E402
from mb_coord_archive import archive  # noqa: E402
from mb_fs_atomic import atomic_write  # noqa: E402

TAG_RE = re.compile(r"^##\s+(FREEZE|LIFT|HANDOVER|ACK|STATUS|BLOCKED|COMMIT)\s+·\s*(.*)$")
FREEZE_MARKER_RE = re.compile(r"FREEZE REQUEST|⚠️\s*FREEZE")
DATE_RE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
STALE_DAYS = int(os.environ.get("MB_COORD_STALE_DAYS", "7"))
KEEP_LAST = int(os.environ.get("MB_COORD_KEEP_LAST", "10"))
MIN_AGE_DAYS = int(os.environ.get("MB_COORD_MIN_AGE_DAYS", "0"))
# The track before the colon, in any script; an addressee after an arrow is not part of the name.
TRACK_RE = re.compile(r"^([^\W_][\w -]{0,31}?)\s*(?:(?:→|->)[^:]{0,80})?:")
TERMINAL = ("done", "done_with_concerns", "cancelled")
HALTED = ("blocked", "needs_context")


def load_teams(bank: Path) -> list[dict]:
    """Every readable <bank>/reports/*/team.json, oldest first; a broken file is skipped."""
    teams = []
    for path in bank.glob("reports/*/team.json"):
        try:
            team = json.loads(path.read_text(encoding="utf-8"))
            tracks = [t for t in team["tracks"] if isinstance(t, dict) and t.get("id")]
        except (OSError, ValueError, KeyError, TypeError):
            continue
        finished = bool(tracks) and all(t.get("status") in TERMINAL for t in tracks)
        teams.append(
            {
                "topic": path.parent.name,
                "closed": bool(team.get("closed")),
                "created": str(team.get("created") or ""),
                "finished": finished,
                "tracks": tracks,
            }
        )
    return sorted(teams, key=lambda t: t["created"])


def parse(text: str, teams: list[dict] | tuple = ()) -> tuple[list[str], list[dict]]:
    """(header lines, entries); an entry keeps its raw lines (with line ends) for verbatim moves."""
    header: list[str] = []
    entries: list[dict] = []
    for line in text.splitlines(keepends=True):
        if line.startswith("## "):
            entries.append({"heading": line.rstrip("\r\n"), "lines": [line]})
        elif entries:
            entries[-1]["lines"].append(line)
        else:
            header.append(line)
    for i, e in enumerate(entries):
        e["start"] = i
        e["body"] = [ln.rstrip("\r\n") for ln in e["lines"][1:]]
        m = TAG_RE.match(e["heading"])
        if m:
            e["type"], e["scope"] = m.group(1), m.group(2).rsplit("·", 1)[-1].strip().casefold()
            e["legacy_freeze"] = None
        else:
            e["type"], e["scope"] = "STATUS", ""
            # A declaration is bolded; a mention of someone else's freeze is not.
            e["legacy_freeze"] = next(
                (ln for ln in e["body"] if "**" in ln and FREEZE_MARKER_RE.search(ln)), None
            )
        d = DATE_RE.search(e["heading"])
        e["date"] = None
        if d:
            with contextlib.suppress(ValueError):
                e["date"] = dt.date(int(d.group(1)), int(d.group(2)), int(d.group(3)))
    _mark_open(entries, {t["topic"].casefold() for t in teams if t["closed"] or t["finished"]})
    return header, entries


def _mark_open(entries: list[dict], over: set[str]) -> None:
    """e["open"] = "freeze" | "legacy" | "handover" | "blocked" | None; `over` = finished waves."""
    closers: dict[str, list[tuple[str, int]]] = {}
    for e in entries:
        closers.setdefault(e["scope"], []).append((e["type"], e["start"]))

    def cancelled(e: dict, by: str) -> bool:
        return any(t == by and s > e["start"] for t, s in closers.get(e["scope"], ()))

    for e in entries:
        if e["legacy_freeze"] is not None:
            e["open"] = "legacy"
        elif (
            e["type"] == "FREEZE"
            and not cancelled(e, "LIFT")
            and e["scope"].removeprefix("contract:") not in over
        ):
            e["open"] = "freeze"
        elif e["type"] in ("HANDOVER", "BLOCKED") and not cancelled(e, "ACK"):
            e["open"] = e["type"].lower()
        else:
            e["open"] = None


def _clip(s: str, n: int = 120) -> str:
    s = s.strip()
    return s if len(s) <= n else s[: n - 1] + "…"


def _tracks_now(teams: list[dict]) -> list[str]:
    running, blocked = [], []
    for team in (t for t in teams if not t["closed"]):
        for t in team["tracks"]:
            name, status = "%s/%s" % (team["topic"], t["id"]), t.get("status")
            if status in HALTED:
                blocked.append(name)
            elif status not in (*TERMINAL, "planned"):
                files = ", ".join((t.get("files") or [])[:3])
                running.append(
                    _clip("- %s %s · %s · %s" % (name, status, t.get("title"), files), 200)
                )
    out = ["Tracks running: %d" % len(running), *running]
    if blocked:
        out.append("blocked: " + ", ".join(blocked))
    waiting = [t["topic"] for t in teams if t["finished"] and not t["closed"]]
    if waiting:
        out.append("finished, not closed: %s — run `mb-team.sh close`" % ", ".join(waiting))
    return out


def active(board: str, tail_n: int) -> int:
    raw = Path(board).read_bytes()
    text = raw.decode("utf-8", "replace")
    teams = load_teams(Path(board).parent)
    _, entries = parse(text, teams)
    today = dt.date.today()
    stale = 0

    def line(e: dict) -> str:
        nonlocal stale
        s = "- %s%s" % (
            "[legacy] " if e["open"] == "legacy" else "",
            _clip(e["heading"].lstrip("# ")),
        )
        if e["date"] and (today - e["date"]).days > STALE_DAYS:
            stale += 1
            s += " [stale %dd]" % (today - e["date"]).days
        return s

    out = _tracks_now(teams) if teams else []
    for title, kinds in (
        ("FREEZE (active)", ("freeze", "legacy")),
        ("HANDOVER (no ACK)", ("handover",)),
        ("BLOCKED (no ACK)", ("blocked",)),
    ):
        items = [e for e in entries if e["open"] in kinds]
        if out:
            out.append("")
        out.append("%s: %d" % (title, len(items)))
        for e in items:
            out.append(line(e))
            if e["open"] == "legacy":
                out.append("  %s" % _clip(e["legacy_freeze"], 160))

    if tail_n > 0 and entries:
        shown = entries[-tail_n:]
        out.append("")
        out.append("Last %d entries:" % len(shown))
        out.append("")
        out.extend("".join(ln for e in shown for ln in e["lines"]).splitlines())

    out.append("")
    if stale:
        out.append(
            "stale: %d open item(s) older than %dd — LIFT/ACK what is finished "
            "(`mb-team.sh close` lifts a wave's contract)" % (stale, STALE_DAYS)
        )
    out.append("board: %d entries, %d bytes — full file: %s" % (len(entries), len(raw), board))
    sys.stdout.write("\n".join(out).rstrip("\n") + "\n")
    return 0


def _movable(
    entries: list[dict], teams: list[dict], consoles: set[str], cutoff: dt.date, young: dt.date
) -> list[dict]:
    # track -> still running: an active console says yes, the newest team that has it decides
    state: dict[str, bool] = dict.fromkeys(consoles, True)
    for team in teams:
        for t in team["tracks"]:
            state[t["id"].casefold()] = not team["closed"] and t.get("status") not in TERMINAL
    newest: dict[str, int] = {}
    for e in entries:
        m = TRACK_RE.match(e["heading"].rsplit("·", 1)[-1].strip())
        e["track"] = m.group(1).casefold() if m else ""
        if e["type"] == "STATUS":
            newest[e["track"]] = e["start"]

    def live_status(e: dict) -> bool:
        if e["type"] != "STATUS" or newest[e["track"]] != e["start"]:
            return False
        return state.get(e["track"], e["date"] >= cutoff)

    recent = len(entries) - KEEP_LAST
    return [
        e
        for e in entries
        if not e["open"]
        and e["date"]
        and e["date"] <= young
        and e["start"] < recent
        and not live_status(e)
    ]


def compact(
    board: str,
    archive_dir: str,
    keep_days: int,
    dry: bool,
    quiet: bool = False,
    min_age: int = MIN_AGE_DAYS,
) -> int:
    # Byte-exact round trip: no newline translation, undecodable bytes survive.
    text = Path(board).read_bytes().decode("utf-8", "surrogateescape")
    teams = load_teams(Path(board).parent)
    header, entries = parse(text, teams)
    today = dt.date.today()
    moved = _movable(
        entries,
        teams,
        active_tracks(Path(board).parent),
        today - dt.timedelta(days=keep_days),
        today - dt.timedelta(days=min_age),
    )
    moved_ids = {id(e) for e in moved}
    kept = [e for e in entries if id(e) not in moved_ids]
    if moved and not dry:
        rest = "".join(header) + "".join(ln for e in kept for ln in e["lines"])
        try:
            # Archive first: a crash between the two writes duplicates entries, never loses them.
            archive(Path(board).parent, Path(archive_dir), moved)
            atomic_write(board, rest, errors="surrogateescape")
        except OSError as exc:
            print("[coord] compact failed, the board is unchanged: %s" % exc, file=sys.stderr)
            return 1
    size = sum(len("".join(e["lines"]).encode("utf-8", "surrogateescape")) for e in moved)
    if moved or dry or not quiet:
        print(
            "compact: archived %d entries (%d bytes) to %s, kept %d"
            % (len(moved), size, archive_dir, len(kept))
        )
    return 0


def main(argv: list[str]) -> int:
    if len(argv) >= 3 and argv[0] == "active":
        return active(argv[1], int(argv[2]))
    if len(argv) >= 4 and argv[0] == "compact":
        flags = argv[4:]
        ages = [int(f.partition("=")[2]) for f in flags if f.startswith("--min-age=")]
        return compact(
            argv[1],
            argv[2],
            int(argv[3]),
            "--dry-run" in flags,
            "--quiet" in flags,
            *ages[-1:],
        )
    print(__doc__, file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
