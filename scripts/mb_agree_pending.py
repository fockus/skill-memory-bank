#!/usr/bin/env python3
"""Pending decisions of a multi-user bank (users/<nick>/agreements-pending.md).

In users mode `mb-agree.sh add|question` records an entry here without a number;
`mb-agree.sh promote` numbers all users' entries into the shared agreements.md
in time order, so two people never take the same AGR/Q number on parallel branches.

Usage:
  mb_agree_pending.py add <pending> <registry> <nick> <agr|q> <text> [supersedes] [adr] [source]
  mb_agree_pending.py list <bank>      # \x1f-separated: file, line, kind, date, supersedes, adr, source, text
  mb_agree_pending.py drop <file> <line>...
"""

from __future__ import annotations

import datetime as dt
import json
import re
import sys
from pathlib import Path

HEADER = "# Pending agreements — numbered by `mb-agree.sh promote`\n\n"
ENTRY = re.compile(
    r"^- \[(?P<ts>[^\]]+)\] @(?P<nick>[a-z0-9-]+): (?P<text>.*) <!-- mb-pending (?P<meta>\{.*\}) -->$"
)


def is_active(registry: Path, num: str) -> bool:
    if not registry.is_file():
        return False
    section = ""
    for line in registry.read_text(encoding="utf-8").splitlines():
        if line.startswith("## "):
            section = line[3:].strip()
        elif section == "Active" and line.startswith(f"- AGR-{int(num):03d} "):
            return True
    return False


def add(
    pending: Path, registry: Path, nick: str, kind: str, text: str, supersedes="", adr="", source=""
) -> int:
    if supersedes and not is_active(registry, supersedes):
        sys.stderr.write(f"[mb-agree] AGR-{int(supersedes):03d} is not active — nothing recorded\n")
        return 1
    ts = dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    meta = json.dumps(
        {"kind": kind, "supersedes": supersedes, "adr": adr, "source": source}, sort_keys=True
    )
    body = pending.read_text(encoding="utf-8") if pending.is_file() else HEADER
    pending.parent.mkdir(parents=True, exist_ok=True)
    pending.write_text(
        body + f"- [{ts}] @{nick}: {text.replace(chr(9), ' ')} <!-- mb-pending {meta} -->\n",
        encoding="utf-8",
    )
    print(f"pending @{nick}: {text} (numbered by `mb-agree.sh promote`)")
    return 0


def entries(bank: Path):
    for pending in sorted((bank / "users").glob("*/agreements-pending.md")):
        for no, line in enumerate(pending.read_text(encoding="utf-8").splitlines(), 1):
            m = ENTRY.match(line)
            if m:
                yield (m["ts"], m["nick"], str(pending), no), m["text"], json.loads(m["meta"])


def list_(bank: Path) -> int:
    for (ts, _nick, path, no), text, meta in sorted(entries(bank), key=lambda e: e[0]):
        cols = [
            path,
            str(no),
            meta.get("kind", "agr"),
            ts[:10],
            meta.get("supersedes", ""),
            meta.get("adr", ""),
            meta.get("source", ""),
            text,
        ]
        print("\x1f".join(cols))
    return 0


def drop(path: Path, numbers: list[str]) -> int:
    gone = {int(n) for n in numbers}
    lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    path.write_text(
        "".join(line for no, line in enumerate(lines, 1) if no not in gone), encoding="utf-8"
    )
    return 0


def main(argv: list[str]) -> int:
    if len(argv) >= 7 and argv[1] == "add":
        return add(Path(argv[2]), Path(argv[3]), *argv[4:])
    if len(argv) == 3 and argv[1] == "list":
        return list_(Path(argv[2]))
    if len(argv) >= 4 and argv[1] == "drop":
        return drop(Path(argv[2]), argv[3:])
    sys.stderr.write(__doc__ or "")
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
