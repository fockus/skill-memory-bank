"""The sandbox of an external (Pi) run of a track (MBPIPE-2): macOS sandbox-exec at its fixed system path
with references/sandbox/pi-writer.sb plus the per-run writes. A writer (executor/fix) writes only the
files of its track's globs, its report and the run's private temp — never .git or the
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


def _raw(regex: str) -> str:
    """An SBPL raw regex literal #"…" (backslashes kept as they are); a double quote cannot be carried."""
    if '"' in regex or "\n" in regex:
        raise ValueError(f"cannot quote {regex!r} in a sandbox profile")
    return f'#"{regex}"'


def _check_glob(glob: str) -> None:
    """A track glob stays inside the tree: relative, no `..` segment (symlinks are resolved by the kernel)."""
    if glob.startswith("/") or ".." in glob.split("/"):
        raise ValueError(f"track glob {glob!r} leaves the tree")


def glob_regex(root: str, glob: str) -> str:
    """The track glob (mb_team_state.glob_match semantics) as an anchored POSIX regex under root: every
    character but the glob's `*`, `**` and `?` is escaped, so `.`, `+`, `[`, `(` stay literal."""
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
    """Directories of the glob's literal prefix: a writer may only create them as directories (mkdir) —
    no file under that name, no rename, no removal."""
    literal = glob.split("*", 1)[0].split("?", 1)[0]
    parts = [p for p in literal.split("/")[:-1] if p]
    return [os.path.join(root, *parts[: i + 1]) for i in range(len(parts))]


def agent_dir() -> str:
    """Pi's agent dir as ONE absolute real path: the launcher allows its locks and passes the same path to Pi
    (PI_CODING_AGENT_DIR), so a relative or `~` value never means two places."""
    raw = os.environ.get("PI_CODING_AGENT_DIR") or "~/.pi/agent"
    return os.path.realpath(os.path.abspath(os.path.expanduser(raw)))


def _report(report: str, bank: str) -> str:
    """The writer's report as the kernel sees it: a regular file (or a new one) under the bank's reports/,
    never a symlink and never team.json — its allowance must not reopen the bank."""
    real = os.path.realpath
    path = os.path.join(real(os.path.dirname(report) or "."), os.path.basename(report))
    reports = os.path.join(real(bank), "reports") + "/"
    if real(os.path.join(bank, "reports")) + "/" != reports:  # a linked reports/ is no root of trust
        raise ValueError(f"{bank}/reports must be a real directory of the bank, not a link")
    if os.path.islink(path) or not path.startswith(reports) or not path.endswith(".md"):
        raise ValueError(f"report {report!r} must be a regular .md file under {reports}")
    return path


def command(tree: str, files: list[str], report: str | None, bank: str, tmp: str,
            home: str | None = None, pi_dir: str | None = None) -> list[str]:
    """argv before the command. files: the writer's globs ([] for a read-only role); report: its report
    (None for a read-only role). Paths are resolved: sandbox-exec matches real paths."""
    real = os.path.realpath
    root = real(tree)
    rules = []
    for g in files:
        _check_glob(g)
    if files:
        allowed = [f"(regex {_raw(glob_regex(root, g))})" for g in files]
        rules.append("(allow file-write* " + " ".join(allowed) + ")")
        dirs = sorted({d for g in files for d in _parents(root, g)})
        if dirs:
            rules.append("(allow file-write-create " + " ".join(
                f"(require-all (literal {_q(d)}) (vnode-type DIRECTORY))" for d in dirs) + ")")
    # Pi's dir is closed even when a glob covers it; Pi only creates and removes its lock DIRECTORIES there
    # (proper-lockfile: an empty dir F.lock next to F, at every start, read-only roles too). auth.json,
    # settings and trust.json stay read-only: an expired login fails loudly.
    pi = real(pi_dir) if pi_dir else agent_dir()
    lock = _raw("^" + _esc(pi) + "/[^/]+[.]lock$")
    rules.append(f"(deny file-write* (subpath {_q(pi)}))")
    # (any write op, but only on a DIRECTORY named <x>.lock directly in Pi's dir: proper-lockfile also sets its
    # mtime, an op sandbox-exec has no finer name for; a file of that name or anything inside stays refused)
    rules.append(f"(allow file-write* (require-all (regex {lock}) (vnode-type DIRECTORY)))")
    # .git and the bank last: nothing above reopens them; then only the report (a file under reports/)
    rules.append(f"(deny file-write* (subpath {_q(root + '/.git')}) (subpath {_q(real(bank))}))")
    if report:
        rules.append(f"(allow file-write* (literal {_q(_report(report, bank))}))")
    text = PROFILE.read_text(encoding="utf-8") + "\n" + "\n".join(rules) + "\n"
    return [BACKEND, "-D", f"HOME={real(home or os.path.expanduser('~'))}", "-D", f"TMP={real(tmp)}",
            "-p", text]
