#!/usr/bin/env python3
"""Lifetime of agreements (AGR-143) — the part of mb-agree.sh that reads plans, specs and history.

  review <agreements.md> [--brief]   candidates for the owner: active entries whose scope is done,
                                     old standing rules nobody cites, overlapping pairs. --brief:
                                     one line, and only when there are candidates. Read-only.

Imported by the mb-agree.sh engine for `scope_closed` (sync, list) and `close_to` (add).
A scope is `<plan|spec-topic|commit>[#<stage>]`; it is done when the plan is in plans/done/ or
plans/archive/ or its frontmatter says done, when the spec is done (requirements.md
`status: done`, or every tasks.md checkbox ticked), or when the commit exists.
"""

from __future__ import annotations

import datetime
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from mb_overlap import THRESHOLD, jaccard, tokenize  # noqa: E402

ENTRY_RE = re.compile(r"^- (AGR-[0-9]+) \(([0-9]{4}-[0-9]{2}-[0-9]{2})[^)]*\):\s?(.*)$")
SCOPE_RE = re.compile(r"\s*\[scope: ([^\]]+)\]")
TAIL_RE = re.compile(r"\s*\[(supersedes AGR-[0-9]+|scope: [^\]]+)\]|\s*→ ADR-[0-9]+")
COMMIT_RE = re.compile(r"^[0-9a-f]{7,40}$")
STALE_DAYS = 180


def _frontmatter_status(path: str) -> str:
    try:
        with open(path, encoding="utf-8") as fh:
            lines = fh.read().splitlines()
    except (OSError, UnicodeDecodeError):
        return ""
    if not lines or lines[0].strip() != "---":
        return ""
    for line in lines[1:]:
        if line.strip() == "---":
            break
        if line.lower().startswith("status:"):
            return line.split(":", 1)[1].strip().strip("\"'").lower()
    return ""


def _bank_dirs(bank: str) -> list[str]:
    users = os.path.join(bank, "users")
    if not os.path.isdir(users):
        return [bank]
    return [bank] + [os.path.join(users, u) for u in sorted(os.listdir(users))]


def _plan_state(name: str, bank: str):
    """True/False when a plan file matches `name` (file stem or `_<topic>` suffix), None if none does."""
    found = None
    for d in _bank_dirs(bank):
        for sub, closed_by_place in (
            ("plans/done", True),
            ("plans/archive", True),
            ("plans", False),
        ):
            pdir = os.path.join(d, sub)
            if not os.path.isdir(pdir):
                continue
            for fname in os.listdir(pdir):
                stem = fname[:-3] if fname.endswith(".md") else None
                if stem is None or (stem != name and not stem.endswith("_" + name)):
                    continue
                if closed_by_place or _frontmatter_status(os.path.join(pdir, fname)) == "done":
                    return True
                found = False
    return found


def _spec_done(topic: str, bank: str) -> bool:
    for d in _bank_dirs(bank):
        sdir = os.path.join(d, "specs", topic)
        if not os.path.isdir(sdir):
            continue
        if _frontmatter_status(os.path.join(sdir, "requirements.md")) == "done":
            return True
        try:
            with open(os.path.join(sdir, "tasks.md"), encoding="utf-8") as fh:
                text = fh.read()
        except (OSError, UnicodeDecodeError):
            continue
        if re.search(r"^\s*- \[[xX]\]", text, re.M) and not re.search(r"^\s*- \[ \]", text, re.M):
            return True
    return False


def _commit_exists(sha: str, bank: str) -> bool:
    try:
        res = subprocess.run(
            ["git", "-C", bank, "cat-file", "-e", sha + "^{commit}"],
            capture_output=True,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return res.returncode == 0


def scope_closed(scope: str, bank: str) -> bool:
    """Done work closes the scope; an unknown plan, spec or commit keeps it open."""
    name = os.path.basename(scope.split("#", 1)[0].strip())
    name = name[:-3] if name.endswith(".md") else name
    if not name:
        return False
    plan = _plan_state(name, bank)
    if plan is not None:
        return plan
    if _spec_done(name, bank):
        return True
    return bool(COMMIT_RE.match(name)) and _commit_exists(name, bank)


def entry_scope(line: str):
    m = SCOPE_RE.search(line)
    return m.group(1).strip() if m else None


def _statement(line: str) -> str:
    m = ENTRY_RE.match(line)
    return TAIL_RE.sub("", m.group(3) if m else line)


def close_to(statement: str, active: list[str]) -> list[tuple[str, float]]:
    """Active standing rules (no scope) whose statement overlaps `statement`, closest first."""
    mine = tokenize(statement)
    out = []
    for line in active:
        m = ENTRY_RE.match(line)
        if m is None or entry_scope(line) is not None:
            continue
        score = jaccard(mine, tokenize(_statement(line)))
        if score > THRESHOLD:
            out.append((m.group(1), score))
    return sorted(out, key=lambda e: -e[1])


def _active_lines(registry: str) -> list[str]:
    with open(registry, encoding="utf-8") as fh:
        text = fh.read()
    lines, inside = [], False
    for line in text.splitlines():
        if line.startswith("## "):
            inside = line.strip() == "## Active"
        elif inside and line.startswith("- AGR-"):
            lines.append(line)
    return lines


def _cited_ids(bank: str, registry: str) -> set[str]:
    """AGR ids mentioned in any bank markdown file other than the registry itself."""
    cited: set[str] = set()
    skip = os.path.abspath(registry)
    for root, dirs, files in os.walk(bank):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        for fname in files:
            path = os.path.join(root, fname)
            if not fname.endswith(".md") or os.path.abspath(path) == skip:
                continue
            try:
                with open(path, encoding="utf-8", errors="replace") as fh:
                    cited.update(
                        "AGR-%03d" % int(n) for n in re.findall(r"AGR-([0-9]+)", fh.read())
                    )
            except OSError:
                continue
    return cited


def review(registry: str, today: datetime.date | None = None) -> list[str]:
    bank = os.path.dirname(os.path.abspath(registry))
    today = today or datetime.date.today()
    out, live = [], []
    for line in _active_lines(registry):
        m = ENTRY_RE.match(line)
        if m is None:
            continue
        scope = entry_scope(line)
        if scope is not None and scope_closed(scope, bank):
            out.append(
                "%s: its scope %s is done — `mb-agree.sh sync` retires it" % (m.group(1), scope)
            )
            continue
        live.append((m.group(1), m.group(2), scope, tokenize(_statement(line))))
    cited = _cited_ids(bank, registry)
    for agr, date, scope, _ in live:
        try:
            age = (today - datetime.date.fromisoformat(date)).days
        except ValueError:
            continue
        if scope is None and age > STALE_DAYS and agr not in cited:
            out.append(
                "%s: standing for %d days, cited nowhere in the bank — keep, `done` or `reject`?"
                % (agr, age)
            )
    for i, (a, _, _, ta) in enumerate(live):
        for b, _, _, tb in live[i + 1 :]:
            score = jaccard(ta, tb)
            if score > THRESHOLD:
                out.append(
                    "%s ~ %s: overlap %.2f — merge (`add … --supersedes`) or `supersede`?"
                    % (a, b, score)
                )
    return out


def main(argv: list[str]) -> int:
    if len(argv) < 2 or argv[0] != "review":
        sys.stderr.write("usage: mb_agree_life.py review <agreements.md> [--brief]\n")
        return 2
    if not os.path.exists(argv[1]):
        return 0
    found = review(argv[1])
    if "--brief" in argv[2:]:
        if found:
            print("[mb-agree] %d agreement(s) to review — /mb agree review" % len(found))
        return 0
    print("[mb-agree] review: %d candidate(s)" % len(found))
    for line in found:
        print("- " + line)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
