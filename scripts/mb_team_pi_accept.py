"""Acceptance of an external writer's run (MBPIPE-2, mb_team_pi_run.py): what the launcher checks
itself after the model exits, and the sandbox refusals it reads from the output."""

from __future__ import annotations

import os
import re

_STATUS = re.compile(r"^STATUS:\s*(DONE_WITH_CONCERNS|DONE|BLOCKED)\s*$")


def _level(line: str) -> int:
    """Markdown heading level of a line (`## x` → 2); 0 when it is no heading."""
    hashes = len(line) - len(line.lstrip("#"))
    return hashes if 0 < hashes <= 6 and line[hashes:hashes + 1] == " " else 0


def _section_end(lines: list[str], head: int) -> int:
    """Index where the section starting at `head` ends: the next heading of the same or a higher level
    (a bare heading counts as level 2); sub-headings and `#` lines inside ``` code blocks stay in it."""
    level = _level(lines[head]) or 2
    fenced = False
    for i in range(head + 1, len(lines)):
        if lines[i].startswith("```"):
            fenced = not fenced
        elif not fenced and 0 < _level(lines[i]) <= level:
            return i
    return len(lines)


def accept(
    role: str, before: str | None, after: str | None, code: int, answer: str, section: str
) -> tuple[str, str]:
    """(DONE | DONE_WITH_CONCERNS | BLOCKED, reason) of a writer's run; reason "" when accepted.

    The run appends to the report (an earlier report is kept verbatim); the new part — for a fix, from
    its one heading line `section` (`## …` or bare) — must END with a STATUS line."""
    if code != 0:
        return "BLOCKED", f"exit code {code}"
    if not answer.strip():
        return "BLOCKED", "empty answer"
    if after is None or after == before:
        return "BLOCKED", "no fresh report (missing or unchanged by this run)"
    if before and not after.startswith(before):
        return "BLOCKED", "the run rewrote the earlier report; it must append a new section"
    lines = [ln.strip() for ln in after[len(before or "") :].splitlines() if ln.strip()]
    if role == "fix":
        heads = [i for i, ln in enumerate(lines) if ln.lstrip("#").strip() == section]
        if len(heads) != 1:
            return "BLOCKED", f"no single new '{section}' section heading in the report"
        lines = lines[heads[0] : _section_end(lines, heads[0])]
    m = _STATUS.match(lines[-1]) if lines else None
    if not m:
        return "BLOCKED", "the new part of the report must end with a STATUS line (its last line)"
    return ("BLOCKED", f"{role} BLOCKED") if m.group(1) == "BLOCKED" else (m.group(1), "")


_DENIED = re.compile(
    r"EPERM: operation not permitted, \w+ '([^']+)'|^(?:.*?: )?([^:\n]+): Operation not permitted",
    re.M,
)


def denied(output: str, tmp: str, tree: str = "/") -> list[str]:
    """Paths the sandbox refused, as the run's output reports them (shell and Node errors; a relative one
    resolved against the tree); the temp is the run's own and never counts."""
    own = (tmp.rstrip("/") + "/", os.path.realpath(tmp).rstrip("/") + "/")
    out: list[str] = []
    for m in _DENIED.finditer(output):
        path = os.path.normpath(os.path.join(tree, (m.group(1) or m.group(2)).strip()))
        if path and not path.startswith(own) and path not in out:
            out.append(path)
    return out


def _refused(report: str, paths: list[str]) -> str:
    """A sandbox refusal ends the run BLOCKED, with the paths in the report; globs are never widened here."""
    reason = "sandbox refused access outside the track globs: " + ", ".join(paths)
    note = (f"\n\n## Sandbox refusal\n{reason}\n(the orchestrator decides: `track set --add-files` "
            "or another track)\nSTATUS: BLOCKED\n")
    try:
        try:
            fd = os.open(report, os.O_WRONLY | os.O_APPEND | os.O_NOFOLLOW)
        except FileNotFoundError:  # no report yet: create it, never through a link
            fd = os.open(report, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644)
        with os.fdopen(fd, "a", encoding="utf-8") as f:
            f.write(note)
    except OSError as exc:  # the BLOCKED stands even when its diagnostic cannot be written
        return f"{reason} (report not written: {exc.strerror})"
    return reason


