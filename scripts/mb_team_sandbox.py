"""The sandbox of an external (Pi) run of a track (MBPIPE-2): macOS sandbox-exec at its fixed system path
with references/sandbox/pi-writer.sb plus the per-run writes. A writer (executor/fix) writes only the
files of its track's globs, its report, Pi's auth file and the run's private temp — never .git or the
bank, even when the bank lies inside the tree; a read-only role writes only that temp. HOME secrets are
unreadable; network: port 443 and DNS. No other backend exists: elsewhere a writer is refused."""

from __future__ import annotations

import os
from pathlib import Path

BACKEND = "/usr/bin/sandbox-exec"
PROFILE = Path(__file__).resolve().parent.parent / "references" / "sandbox" / "pi-writer.sb"
_SPECIAL = set(".^$|()[]{}*+?\\")


def _esc(text: str) -> str:
    return "".join("\\" + c if c in _SPECIAL else c for c in text)


def _q(path: str) -> str:
    """An SBPL string literal; a path the profile cannot carry verbatim is refused."""
    if any(c in path for c in '"\\\n'):
        raise ValueError(f"cannot quote {path!r} in a sandbox profile")
    return f'"{path}"'


def glob_regex(root: str, glob: str) -> str:
    """The track glob (mb_team_state.glob_match semantics) as an anchored POSIX regex under root."""
    out, i = "", 0
    while i < len(glob):
        if glob.startswith("**/", i):
            out, i = out + "(.*/)?", i + 3
        elif glob.startswith("**", i):
            out, i = out + ".*", i + 2
        else:
            out += {"*": "[^/]*", "?": "[^/]"}.get(glob[i], _esc(glob[i]))
            i += 1
    return f"^{_esc(root)}/{out}$"


def _parents(root: str, glob: str) -> list[str]:
    """Directories of the glob's literal prefix: a writer may create them (mkdir), nothing more."""
    literal = glob.split("*", 1)[0].split("?", 1)[0]
    parts = [p for p in literal.split("/")[:-1] if p]
    return [os.path.join(root, *parts[: i + 1]) for i in range(len(parts))]


def command(tree: str, files: list[str], report: str | None, bank: str, tmp: str,
            home: str | None = None, pi_dir: str | None = None) -> list[str]:
    """argv before the command. files: the writer's globs ([] for a read-only role); report: its report
    (None for a read-only role). Paths are resolved: sandbox-exec matches real paths."""
    real = os.path.realpath
    root = real(tree)
    rules = []
    if files:
        allowed = [f"(regex #{_q(glob_regex(root, g))})" for g in files]
        allowed += [f"(literal {_q(d)})" for g in files for d in _parents(root, g)]
        rules.append("(allow file-write* " + " ".join(allowed) + ")")
    rules.append(f"(deny file-write* (subpath {_q(root + '/.git')}) (subpath {_q(real(bank))}))")
    pi = real(pi_dir or os.environ.get("PI_CODING_AGENT_DIR") or os.path.expanduser("~/.pi/agent"))
    own = [os.path.join(pi, "auth.json")]  # token refresh; Pi's settings and extensions stay read-only
    if report:
        own.append(os.path.join(real(os.path.dirname(report) or "."), os.path.basename(report)))
    rules.append("(allow file-write* " + " ".join(f"(literal {_q(p)})" for p in own) + ")")
    text = PROFILE.read_text(encoding="utf-8") + "\n" + "\n".join(rules) + "\n"
    return [BACKEND, "-D", f"HOME={real(home or os.path.expanduser('~'))}", "-D", f"TMP={real(tmp)}",
            "-p", text]
