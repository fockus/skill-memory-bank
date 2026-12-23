#!/usr/bin/env python3
"""Excuses for hooks/block-dangerous.sh. Its patterns read the raw command and refuse; this script may only
name the matches that are certainly harmless. Any doubt, an unknown program included, means no excuse.

stdin: the PreToolUse JSON. stdout: zero or more lines of
  text     the pattern is only in quoted text or here-documents, and every program here is known not to run text
  cleanup  each `rm -rf` names plain paths at least two levels down
  image    each `dd` / `mkfs` writes a plain file, no device
  testdb   each DROP goes to `docker exec <container>` whose name says test, it, tmp, review or scratch
"""

from __future__ import annotations

import json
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
        "eslint",
        "gofmt",
        "prettier",
        "tsc",
        "vitest",
        "ruff",
        "shellcheck",
    ]
)
# Programs that are safe with these first words only.
WITH = {
    "git": "add branch commit diff fetch log ls-files merge-base pull push rev-parse show status switch",
    "gh": "issue pr run",
    "go": "build fmt test vet",
    "npm": "ci run test",
    "npx": "eslint prettier tsc vitest",
    "node": "--test",
    "rtk": "cat git grep ls proxy rg",
}
KEYWORDS = frozenset(["if", "then", "elif", "else", "do", "while", "until", "{", "!", "time"])
CLOSERS = frozenset(["fi", "done", "esac", "}"])
SAFE_DEVICES = re.compile(r"/dev/(null|stdin|stdout|stderr|tty|fd/\d+)$")
PRIVATE = frozenset(
    [".ssh", ".gnupg", ".aws", ".claude", ".codex", ".pi", ".config", ".memory-bank"]
)
PLAIN = re.compile(r"[\w@%+=:,./*?-]+$")


def _program(words: list[str]) -> list[str]:
    """The command without leading keywords and plain `NAME=value` words."""
    while words and (words[0] in KEYWORDS or re.match(r"\w+=[^\s$`]*$", words[0])):
        words = words[1:]
    if words[:2] == ["nice", "-n"] or (
        words[:1] == ["timeout"] and words[1:2] and words[1].isdigit()
    ):
        words = words[3 if words[0] == "nice" else 2 :]
    if words[:1] == ["git"] and words[1:2] == ["-C"]:
        words = ["git", *words[3:]]
    return words


def _knows(words: list[str], raw: str) -> bool:
    words = _program(words)
    if not words or words[0] in CLOSERS or words[0] in ("for", "case"):
        return True
    name, rest = words[0], words[1:]
    if "/node_modules/.bin/" in "/" + name:
        name = name.rsplit("/", 1)[-1]
    if name == "export":
        return not any(re.search(r"[\s$`]", w) for w in rest)
    if name in TEXT:
        return True
    if name == "sed":
        return rest[:1] == ["-n"]
    if name in ("python3", "node") and rest and re.search(r"^[\w./~-]+\.(py|mjs|js)$", rest[0]):
        # A script that this command does not write: its name appears nowhere else.
        return raw.count(rest[0].rsplit("/", 1)[-1]) == 1
    if name in ("python3", "python") and rest[:1] == ["-m"]:
        return rest[1:2] in (["pytest"], ["ruff"], ["json.tool"])
    return bool(rest) and rest[0] in WITH.get(name, "").split()


def _touches_device_or_keys(word: str) -> bool:
    if word.startswith("/dev/"):
        return not SAFE_DEVICES.match(word)
    return bool(re.match(r"(~|\$HOME|\$\{HOME\})/\.(ssh|gnupg|aws)\b", word))


def _removable(path: str) -> bool:
    path = re.sub(r"^\$(HOME|\{HOME\})(?=/)", "~", path)
    home = path.startswith("~/")
    parts = [p for p in (path[2:] if home else path).split("/") if p not in ("", ".")]
    if not PLAIN.match(path.removeprefix("~")) or ".." in parts or len(parts) < 2:
        return False
    if re.search(r"[*?]", parts[0] + parts[1]) or not re.search(r"\w", parts[0]):
        return False
    return not (home and parts[0] in PRIVATE)


def _direct(found: list[list[str]], raw: str, pattern: str, name: str) -> list[list[str]] | None:
    """The commands named ``name``; None when the raw text has the pattern anywhere else as well."""
    own = [words for words in map(_program, found) if words and re.fullmatch(name, words[0])]
    return own if own and len(own) == len(re.findall(pattern, raw)) else None


DROP = re.compile(r"\bDROP\s+(?:TABLE|DATABASE)", re.I)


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
    )


def excuses(raw: str) -> list[str]:
    found = commands(raw)
    words = [w for command in found for w in command]
    out = []
    if all(_knows(c, raw) for c in found) and not any(map(_touches_device_or_keys, words)):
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
            if c[0] == "dd"
            else [w for w in c[1:] if not w.startswith("-")]
            for c in writers
        ]
        if all(t and all(PLAIN.match(p) and "/dev" not in p for p in t) for t in targets):
            out.append("image")
    drops = [c for c in found if any(DROP.search(w) for w in c)]
    if (
        drops
        and sum(len(DROP.findall(w)) for c in drops for w in c) == len(DROP.findall(raw))
        and all(_test_container(c) for c in drops)
    ):
        out.append("testdb")
    return out


if __name__ == "__main__":
    try:
        command = json.load(sys.stdin)["tool_input"]["command"]
        print("\n".join(excuses(command)))
    except Exception:  # no excuse: the refusal stands
        sys.exit(0)
