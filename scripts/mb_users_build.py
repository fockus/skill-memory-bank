#!/usr/bin/env python3
"""Build the shared status/roadmap/checklist of a multi-user bank from users/<nick>/.

Usage: mb_users_build.py <bank>

Each shared file gets one section per user (sorted by nick), the user's own H1
title dropped, headings shifted one level down and every list item tagged
`@nick` (after the checkbox, so checklist parsers still see `- [ ]`). Output is
deterministic: the same personal files always give the same bytes.
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

HEADER = "<!-- mb-users build: assembled from users/*/{name} by `mb-users.sh build`; do not edit by hand -->"
TITLES = {"status.md": "Status", "roadmap.md": "Roadmap", "checklist.md": "Checklist"}
ITEM = re.compile(r"^(\s*(?:[-*+]|\d+[.)])\s+(?:\[[ xX~-]\]\s+)?)(.*)$")
FENCE = re.compile(r"^\s*(```|~~~)")


def tag_lines(text: str, nick: str) -> list[str]:
    out: list[str] = []
    in_fence = False
    dropped_title = False
    for line in text.splitlines():
        if FENCE.match(line):
            in_fence = not in_fence
            out.append(line)
            continue
        if in_fence:
            out.append(line)
            continue
        if not dropped_title and line.startswith("# "):
            dropped_title = True
            continue
        if line.startswith("#"):
            out.append("#" + line)
            continue
        m = ITEM.match(line)
        out.append(f"{m.group(1)}@{nick} {m.group(2)}" if m and m.group(2) else line)
    while out and not out[0].strip():
        out.pop(0)
    while out and not out[-1].strip():
        out.pop()
    return out


def shared_name(bank: Path, name: str) -> str:
    # Keep a bank's existing upper-case spelling of the file (case-insensitive
    # filesystems would otherwise flip it on every build).
    upper = name.upper().replace(".MD", ".md")
    return upper if upper in os.listdir(bank) and name not in os.listdir(bank) else name


def build(bank: Path) -> list[Path]:
    users = sorted(p for p in (bank / "users").iterdir() if p.is_dir())
    written = []
    for name, title in TITLES.items():
        parts = [HEADER.format(name=name), "", f"# {title} (team)", ""]
        for udir in users:
            src = udir / name
            body = tag_lines(src.read_text(encoding="utf-8"), udir.name) if src.is_file() else []
            parts += [f"## @{udir.name}", ""] + (body or ["_(empty)_"]) + [""]
        target = bank / shared_name(bank, name)
        content = "\n".join(parts).rstrip("\n") + "\n"
        if not target.is_file() or target.read_text(encoding="utf-8") != content:
            target.write_text(content, encoding="utf-8")
        written.append(target)
    return written


def is_built(path: Path) -> bool:
    try:
        with path.open(encoding="utf-8") as fh:
            return fh.readline().startswith("<!-- mb-users build:")
    except OSError:
        return False


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        sys.stderr.write(__doc__ or "")
        return 2
    bank = Path(argv[1])
    if not (bank / "users").is_dir():
        sys.stderr.write(f"[mb-users] {bank}/users/ not found: not a multi-user bank\n")
        return 1
    for path in build(bank):
        print(path)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
