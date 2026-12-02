#!/usr/bin/env python3
"""Board model behind `mb-coord.sh active` and `mb-coord.sh compact`.

Usage (through mb-coord.sh, which resolves the bank and holds the append lock for compact):
  mb_coord_board.py active  <board> <tail_n>
  mb_coord_board.py compact <board> <archive_dir> <keep_days> [--dry-run] [--quiet]

One parser decides which entries are still open, so `compact` can never archive an item
that `active` would report: an active FREEZE (tagged and not LIFTed, or a legacy bolded
declaration), a HANDOVER or BLOCKED with no later ACK. Everything else older than
keep_days moves verbatim to <archive_dir>/<YYYY-MM>.md, by the date in its heading.
An entry with no date in its heading stays (nothing tells how old it is).
"""

from __future__ import annotations

import contextlib
import datetime as dt
import os
import re
import sys
from pathlib import Path

TAG_RE = re.compile(r"^##\s+(FREEZE|LIFT|HANDOVER|ACK|STATUS|BLOCKED|COMMIT)\s+·\s*(.*)$")
FREEZE_MARKER_RE = re.compile(r"FREEZE REQUEST|⚠️\s*FREEZE")
DATE_RE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
STALE_DAYS = int(os.environ.get("MB_COORD_STALE_DAYS", "7"))


def parse(text: str) -> tuple[list[str], list[dict]]:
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
    _mark_open(entries)
    return header, entries


def _mark_open(entries: list[dict]) -> None:
    """e["open"] = "freeze" | "legacy" | "handover" | "blocked" | None."""
    closers: dict[str, list[tuple[str, int]]] = {}
    for e in entries:
        closers.setdefault(e["scope"], []).append((e["type"], e["start"]))

    def cancelled(e: dict, by: str) -> bool:
        return any(t == by and s > e["start"] for t, s in closers.get(e["scope"], ()))

    for e in entries:
        if e["legacy_freeze"] is not None:
            e["open"] = "legacy"
        elif e["type"] == "FREEZE" and not cancelled(e, "LIFT"):
            e["open"] = "freeze"
        elif e["type"] in ("HANDOVER", "BLOCKED") and not cancelled(e, "ACK"):
            e["open"] = e["type"].lower()
        else:
            e["open"] = None


def _clip(s: str, n: int = 120) -> str:
    s = s.strip()
    return s if len(s) <= n else s[: n - 1] + "…"


def active(board: str, tail_n: int) -> int:
    raw = Path(board).read_bytes()
    text = raw.decode("utf-8", "replace")
    _, entries = parse(text)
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

    out = []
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


def compact(board: str, archive_dir: str, keep_days: int, dry: bool, quiet: bool = False) -> int:
    # Byte-exact round trip: no newline translation, undecodable bytes survive.
    text = Path(board).read_bytes().decode("utf-8", "surrogateescape")
    header, entries = parse(text)
    cutoff = dt.date.today() - dt.timedelta(days=keep_days)
    moved = [e for e in entries if not e["open"] and e["date"] and e["date"] < cutoff]
    moved_ids = {id(e) for e in moved}
    kept = [e for e in entries if id(e) not in moved_ids]
    size = sum(len("".join(e["lines"]).encode("utf-8", "surrogateescape")) for e in moved)
    if moved or dry or not quiet:
        print(
            "compact: archived %d entries (%d bytes) to %s, kept %d"
            % (len(moved), size, archive_dir, len(kept))
        )
    if dry or not moved:
        return 0
    by_month: dict[str, list[dict]] = {}
    for e in moved:
        by_month.setdefault(e["date"].strftime("%Y-%m"), []).append(e)
    os.makedirs(archive_dir, exist_ok=True)
    # Archive first: a crash between the two writes duplicates entries, never loses them.
    for month, items in sorted(by_month.items()):
        path = os.path.join(archive_dir, month + ".md")
        with open(path, "a", encoding="utf-8", errors="surrogateescape", newline="") as fh:
            if fh.tell() == 0:
                fh.write(
                    "# COORDINATION archive %s\n\n"
                    "Moved here by `mb-coord.sh compact`; closed entries only.\n\n" % month
                )
            for e in items:
                body = "".join(e["lines"])
                fh.write(body if body.endswith("\n") else body + "\n")
    tmp = board + ".compact.tmp"
    with open(tmp, "w", encoding="utf-8", errors="surrogateescape", newline="") as fh:
        fh.write("".join(header) + "".join(ln for e in kept for ln in e["lines"]))
    os.replace(tmp, board)
    return 0


def main(argv: list[str]) -> int:
    if len(argv) >= 3 and argv[0] == "active":
        return active(argv[1], int(argv[2]))
    if len(argv) >= 4 and argv[0] == "compact":
        flags = argv[4:]
        return compact(argv[1], argv[2], int(argv[3]), "--dry-run" in flags, "--quiet" in flags)
    print(__doc__, file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
