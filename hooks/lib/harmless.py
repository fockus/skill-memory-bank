#!/usr/bin/env python3
"""Excuses for hooks/block-dangerous.sh. Its patterns read the raw command and refuse; this script may only
name the matches that are certainly harmless. Any doubt, an unknown program included, means no excuse: a
false refusal costs one retry, so do not widen the lists for convenience (test runners are left out on purpose).

stdin: the PreToolUse JSON. stdout: zero or more lines of
  text     the pattern is only in quoted text or here-documents, and every program here is known not to run text
  cleanup  each `rm -rf` names plain paths at least two levels down
  image    each `dd` / `mkfs` writes a plain file, no device
  testdb   each DROP goes to `docker exec <container>` whose name says test, it, tmp, review or scratch,
           and nothing in the command names another server
"""

from __future__ import annotations

import json
import os
import re
import sys

from git_commands import commands

# Programs that never run their arguments or stdin as code.
TEXT = frozenset(
    [
        "[",
        "basename",
        "cat",
        "cd",
        "comm",
        "cp",
        "cut",
        "date",
        "diff",
        "dirname",
        "echo",
        "egrep",
        "false",
        "fgrep",
        "grep",
        "head",
        "jq",
        "ls",
        "mkdir",
        "mv",
        "nl",
        "paste",
        "printf",
        "pwd",
        "rg",
        "shasum",
        "sleep",
        "sort",
        "stat",
        "tail",
        "tee",
        "test",
        "touch",
        "tr",
        "true",
        "uniq",
        "uptime",
        "wc",
        "gofmt",
        "ruff",
        "shellcheck",
    ]
)
# Programs that are safe with these first words only.
WITH = {
    "git": "add branch commit diff log ls-files merge-base push rev-parse show status switch",
    "gh": "issue pr run",
}
# Options that make a program start another one or write a file (git accepts shortened names).
REFUSED = {
    "git": re.compile(r"--(e|u|re|o)|-o|.*\bext::", re.I),
    "rg": re.compile(r"--(pre|host)"),
    "sort": re.compile(r"--|-\w*o"),
}
SED_PRINT = re.compile(r"(\d+|\$|/[^/]*/)?(,(\d+|\$|/[^/]*/))?p$")
WRITERS = ("tee", "cp", "mv", "uniq")
NO_FILE = re.compile(r"(\d*>&\d|(\d|&)?>\s*/dev/null)(?=[\s;|&)]|$)")
RTK = ("cat", "git", "grep", "ls", "rg")
# Variables that cannot make a program start another one. PAGER, PATH, GIT_* and the unknown can.
SAFE_ENV = re.compile(r"(LC_\w+|LANG|TZ|NO_COLOR)=[^\s$`]*$")
KEYWORDS = frozenset(["if", "then", "elif", "else", "do", "while", "until", "{", "!", "time"])
CLOSERS = frozenset(["fi", "done", "esac", "}"])
SAFE_DEVICES = re.compile(r"/dev/(null|stdin|stdout|stderr|tty|fd/\d+)$")
PRIVATE = frozenset(
    [".ssh", ".gnupg", ".aws", ".claude", ".codex", ".pi", ".config", ".memory-bank"]
)
PLAIN = re.compile(r"[\w@%+=:,./*?-]+$")


def _program(words: list[str]) -> list[str]:
    """The command without leading keywords and harmless `NAME=value` words."""
    while words and (words[0] in KEYWORDS or SAFE_ENV.match(words[0])):
        words = words[1:]
    if words[:2] == ["nice", "-n"] or (
        words[:1] == ["timeout"] and words[1:2] and words[1].isdigit()
    ):
        words = words[3 if words[0] == "nice" else 2 :]
    if words[:1] == ["git"] and words[1:2] == ["-C"]:
        words = ["git", *words[3:]]
    if words[:1] == ["rtk"] and words[1:2] and words[1] in RTK:
        words = words[1:]
    return words


def _shell_variable(word: str) -> bool:
    """`S=/tmp/x` on its own: no program sees it, unless the name is in the environment already (zsh ties
    `path` to PATH, so in any case)."""
    m = re.match(r"(\w+)=[^\s$`]*$", word)
    return bool(m) and m[1].upper() not in {k.upper() for k in os.environ}


def _knows(words: list[str], writes: bool) -> bool:
    words = _program(words)
    if not words or words[0] in CLOSERS or words[0] in ("for", "case"):
        return True
    name, rest = words[0], words[1:]
    if name == "export":
        return bool(rest) and all(map(SAFE_ENV.match, rest))
    if all(map(_shell_variable, words)):
        return True
    if name in REFUSED and any(map(REFUSED[name].match, rest)):
        return False
    if name in TEXT:
        return True
    if name == "sed":
        script, files = rest[1:2], rest[2:]
        return (
            rest[:1] == ["-n"]
            and bool(script and SED_PRINT.match(script[0]))
            and not any(w.startswith("-") for w in files)
        )
    if writes:
        return False  # git hooks, git config, a script: what is written here could run at once
    if name == "python3" and rest and re.search(r"^[\w./~-]+\.py$", rest[0]):
        return True
    return bool(rest) and rest[0] in WITH.get(name, "").split()


def _touches_device_or_keys(word: str) -> bool:
    if word.startswith("/dev/"):
        return not SAFE_DEVICES.match(word)
    return bool(re.match(r"(~|\$HOME|\$\{HOME\})/\.(ssh|gnupg|aws)\b", word, re.I))


def _removable(path: str) -> bool:
    path = re.sub(r"^\$(HOME|\{HOME\})(?=/)", "~", path)
    home = path.startswith("~/")
    parts = [p for p in (path[2:] if home else path).split("/") if p not in ("", ".")]
    if not PLAIN.match(path.removeprefix("~")) or ".." in parts or len(parts) < 2:
        return False
    if re.search(r"[*?]", parts[0] + parts[1]) or not re.search(r"\w", parts[0]):
        return False
    return not (home and parts[0].lower() in PRIVATE)


def _direct(found: list[list[str]], raw: str, pattern: str, name: str) -> list[list[str]] | None:
    """The commands named ``name`` in any case (macOS runs `RM` as rm).

    None when the raw text has the pattern anywhere else as well.
    """
    own = [words for words in map(_program, found) if words and re.fullmatch(name, words[0], re.I)]
    return own if own and len(own) == len(re.findall(pattern, raw, re.I)) else None


DROP = re.compile(r"\bDROP\s+(?:TABLE|DATABASE)", re.I)
# Another server, or a client command that connects or runs a shell.
ELSEWHERE = re.compile(
    r"://|\b(host(addr)?|service)\s*=|\\[c!]|PGHOST|PGSERVICE|(MYSQL|MARIADB)_HOST|dblink",
    re.I,
)
LOCAL = ("localhost", "127.0.0.1", "::1")


def _other_server(args: list[str]) -> bool:
    for i, word in enumerate(args):
        sql = re.match(r"[A-Za-z]+\s", word)  # a variable inside a statement names no server
        if "$" in word and not sql:
            return True
        if m := re.match(r"--ho?s?t?(?:=(.*))?$|--h=(.*)$|-[a-zA-Z]*?h(.*)$", word):
            value = next((g for g in m.groups() if g), None) or "".join(args[i + 1 : i + 2])
            if value not in LOCAL:
                return True
    return False


def _test_container(words: list[str]) -> bool:
    """`docker exec [-i|-t|-it|-u user] <name> psql …` with a container named as a test one."""
    words = _program(words)
    if words[:2] != ["docker", "exec"]:
        return False
    rest = words[2:]
    while rest and rest[0].startswith("-"):
        rest = rest[2:] if rest[0] in ("-u", "--user", "-e", "-w") else rest[1:]
    return (
        len(rest) > 1
        and bool(re.search(r"(^|[-_])(test|tests|it|tmp|review|scratch)([-_]|$)", rest[0]))
        and rest[1] in ("psql", "mysql", "mariadb", "dropdb")
        and not _other_server(rest[2:])
    )


def _plain_file(path: str, cwd: str, moves: bool) -> bool:
    if not PLAIN.match(path) or re.search(r"[*?]|/dev", path, re.I):
        return False
    if moves and not path.startswith("/"):
        return False
    return not os.path.realpath(os.path.join(cwd, path)).lower().startswith("/dev")


def excuses(raw: str, cwd: str = "") -> list[str]:
    found = commands(raw)
    words = [w for command in found for w in command]
    out = []
    writes = ">" in NO_FILE.sub("", raw) or any(p and p[0] in WRITERS for p in map(_program, found))
    if all(_knows(c, writes) for c in found) and not any(map(_touches_device_or_keys, words)):
        out.append("text")
    removals = _direct(found, raw, r"\brm\s+-\w*r\w*f", "rm")
    if removals and all(
        c[1:2] == ["-rf"] and len(c) > 2 and all(map(_removable, c[2:])) for c in removals
    ):
        out.append("cleanup")
    writers = _direct(found, raw, r"\bdd\s|\bmkfs\b", r"dd|mkfs(\.\w+)?")
    if writers and not re.search(r">\s*/dev/(?!null)", raw):
        targets = [
            [w[3:] for w in c if w.startswith("of=")]
            if c[0].lower() == "dd"
            else [w for w in c[1:] if not w.startswith("-")]
            for c in writers
        ]
        moves = any(w in ("cd", "pushd", "ln") for w in words)
        if all(t and all(_plain_file(p, cwd, moves) for p in t) for t in targets):
            out.append("image")
    drops = [c for c in found if any(DROP.search(w) for w in c)]
    if (
        drops
        and sum(len(DROP.findall(w)) for c in drops for w in c) == len(DROP.findall(raw))
        and not re.search(r"DOCKER_(HOST|CONTEXT)", raw)
        and not any(ELSEWHERE.search(w) for c in drops for w in c)
        and all(_test_container(c) for c in drops)
    ):
        out.append("testdb")
    return out


if __name__ == "__main__":
    try:
        event = json.load(sys.stdin)
        cwd = event.get("cwd") or os.getcwd()
        print("\n".join(excuses(event["tool_input"]["command"], cwd)))
    except Exception:  # no excuse: the refusal stands
        sys.exit(0)
