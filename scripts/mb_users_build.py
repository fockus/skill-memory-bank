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
import posixpath
import re
import sys
from pathlib import Path

HEADER = "<!-- mb-users build: assembled from users/*/{name} by `mb-users.sh build`; do not edit by hand -->"
TITLES = {"status.md": "Status", "roadmap.md": "Roadmap", "checklist.md": "Checklist"}
ITEM = re.compile(r"^(\s*(?:[-*+]|\d+[.)])\s+(?:\[[ xX~-]\]\s+)?)(.*)$")
FENCE = re.compile(r"^\s*(```|~~~)")
LINK = re.compile(r"(\]\()([^)\s]+)(\))")
SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")


def rebase_link(target: str, src_dir: str, dst_dir: str, moved: dict[str, str] | None = None) -> str:
    """A relative link written in `src_dir` (bank-relative), as seen from `dst_dir`.

    `moved` maps an old bank-relative path prefix to its new one, for targets that moved too.
    Absolute paths, URLs, anchors and links that climb out of the repo stay as written.
    """
    if not target or target.startswith(("#", "/", "<")) or SCHEME.match(target):
        return target
    path, sep, rest = target.partition("#")
    resolved = posixpath.normpath(posixpath.join(src_dir or ".", path))
    for old, new in (moved or {}).items():
        if resolved == old or resolved.startswith(old + "/"):
            resolved = new + resolved[len(old):]
            break
    rel = posixpath.relpath(resolved, dst_dir or ".")
    return rel + sep + rest


def rebase_text(text: str, src_dir: str, dst_dir: str, moved: dict[str, str] | None = None) -> str:
    out, in_fence = [], False
    for line in text.split("\n"):
        if FENCE.match(line):
            in_fence = not in_fence
        elif not in_fence:
            line = LINK.sub(lambda m: m.group(1) + rebase_link(m.group(2), src_dir, dst_dir, moved) + m.group(3), line)
        out.append(line)
    return "\n".join(out)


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
            text = rebase_text(src.read_text(encoding="utf-8"), f"users/{udir.name}", ".") if src.is_file() else ""
            body = tag_lines(text, udir.name) if src.is_file() else []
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


def rebase_moved(bank: Path, nick: str, entries: list[str]) -> None:
    """After `migrate` moved `entries` into users/<nick>/: keep their relative links on the same targets."""
    moved = {e.rstrip("/"): f"users/{nick}/{e.rstrip('/')}" for e in entries}
    for entry in entries:
        root = bank / "users" / nick / entry
        files = [root] if root.is_file() else sorted(root.rglob("*.md")) if root.is_dir() else []
        for f in files:
            if f.suffix != ".md":
                continue
            new_rel = f.relative_to(bank).as_posix()
            old_rel = entry + new_rel[len(f"users/{nick}/{entry}"):]
            text = f.read_text(encoding="utf-8")
            fixed = rebase_text(text, posixpath.dirname(old_rel), posixpath.dirname(new_rel), moved)
            if fixed != text:
                f.write_text(fixed, encoding="utf-8")


def main(argv: list[str]) -> int:
    if len(argv) >= 2 and argv[1] == "rebase":
        if len(argv) < 5:
            sys.stderr.write("usage: mb_users_build.py rebase <bank> <nick> <entry>...\n")
            return 2
        rebase_moved(Path(argv[2]), argv[3], argv[4:])
        return 0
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
