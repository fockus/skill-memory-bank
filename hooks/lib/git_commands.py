#!/usr/bin/env python3
"""The `git commit`, `git push` and `gh pr create` calls of a shell command, for hooks/mb-publish-gate.sh.

stdin: the PreToolUse JSON. stdout: one `commit<TAB>dir` or `publish<TAB>dir` line per call, `dir` from the
event's cwd and the call's own `-C`. Quoted text, comments and here-document bodies are data; what a shell runs
(`bash -c "…"`, `bash <<EOF`, `cat <<EOF | sh`) is scanned too.
"""

from __future__ import annotations

import json
import os
import re
import sys

SHELLS = {"sh", "bash", "zsh", "dash", "ksh", "eval", "ssh"}
WITH_VALUE = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path"}


def _name(word: str) -> str:
    return word.lstrip("\\").rsplit("/", 1)[-1]


def _heredoc(text: str, i: int) -> tuple[str, int]:
    """Delimiter of the `<<` at i, quotes removed, and the position after it."""
    m = re.compile(r"<<-?[ \t]*((?:\\.|'[^']*'|\"[^\"]*\"|[^\s'\"\\<>|&;()])+)").match(text, i)
    return (re.sub(r"[\\'\"]", "", m[1]), m.end()) if m else ("", i + 2)


ARITHMETIC = re.compile(r"\$?\(\((?:[^()]|\([^()]*\))*\)\)")


def commands(text: str) -> list[list[str]]:
    """The simple commands of a script as word lists, quotes removed."""
    return _parse(text, 0, False, set())[0]


def _quoted(text: str, i: int, open_quotes: set[int]) -> tuple[str, list[list[str]], int] | None:
    """The double-quoted string at i: its text, the commands of its substitutions, the position after it."""
    start, found, i = i, [], i + 1
    while i < len(text) and start not in open_quotes:
        if text[i] == '"':
            return text[start + 1 : i], found, i + 1
        if text[i] == "\\":
            i += 2
        elif m := ARITHMETIC.match(text, i) if text[i] == "$" else None:
            i = m.end()
        elif text.startswith("$(", i):
            inner, i = _parse(text, i + 2, True, open_quotes)
            found += inner
        elif text[i] == "`" and (m := re.compile(r"`((?:\\.|[^`\\])*)`", re.S).match(text, i)):
            found += commands(m[1])
            i = m.end()
        else:
            i += 1
    open_quotes.add(start)  # tried once: nested open quotes stay cheap
    return None


def _parse(text: str, i: int, nested: bool, open_quotes: set[int]) -> tuple[list[list[str]], int]:
    """Commands from i to the end, or to the `)` that closes a `$(` when nested, and the position after it."""
    out: list[list[str]] = [[]]
    inner: list[list[str]] = []  # what `"$(…)"` runs
    word: str | None = None
    docs: list[str] = []
    line = depth = 0  # line: index in `out` of the first command of this line

    def end_word() -> None:
        nonlocal word
        if word is not None:
            out[-1].append(word)
        word = None

    def end_command() -> None:
        end_word()
        if out[-1]:
            out.append([])

    while i < len(text):
        ch = text[i]
        if ch == "\\":
            if text[i + 1 : i + 2] != "\n":
                word = (word or "") + text[i + 1 : i + 2]
            i += 2
        elif ch in "'\"":
            if ch == "'":
                end = text.find("'", i + 1)
                span = (text[i + 1 : end], [], end + 1) if end > 0 else None
            else:
                span = _quoted(text, i, open_quotes)
            if not span:  # an open quote: what follows may still run, so it stays visible
                i += 1
                continue
            word = (word or "") + span[0]
            inner += span[1]
            i = span[2]
        elif ch == "#" and word is None:
            i = (text.find("\n", i) + len(text) + 1) % (len(text) + 1)
        elif text.startswith("((", i) and "<<" in ((m := ARITHMETIC.match(text, i)) or [""])[0]:
            i = m.end()  # a shift, not a here-document
        elif text.startswith("<<<", i):
            end_word()
            i += 3
        elif text.startswith("<<", i):
            end_word()
            doc, i = _heredoc(text, i)
            docs += [doc] if doc else []
        elif ch == "\n":
            end_command()
            runs = any(_name(w) in SHELLS for cmd in out[line:] for w in cmd)
            i += 1
            for doc in docs:
                m = re.compile(rf"^[ \t]*{re.escape(doc)}[ \t]*$", re.M).search(text, i)
                if not m:  # never closed: perhaps no here-document at all, so the rest stays visible
                    break
                if runs:
                    out[-1:] = [*commands(text[i : m.start()]), []]
                i = m.end()
            docs, line = [], len(out) - 1
        elif ch in ";|()`":
            end_command()
            i += 1
            if ch == ")" and nested and depth == 0:
                break
            depth += {"(": 1, ")": -1}.get(ch, 0)
        elif ch == "&":
            near = text[i - 1 : i] in ("<", ">") or text[i + 1 : i + 2] == ">"  # `2>&1`, `&>file`: no new command
            end_word() if near else end_command()
            i += 1
        elif ch.isspace() or ch in "<>":
            end_word()
            i += 1
        else:
            word = (word or "") + ch
            i += 1
    end_command()
    return [c for c in [*out, *inner] if c], i


def calls(text: str, cwd: str) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    for words in commands(text):
        if any(_name(w) in SHELLS for w in words):
            for w in words:
                found += calls(w, cwd) if re.search(r"\s", w) else []
        for n, w in enumerate(words):
            rest = words[n + 1 :]
            if _name(w) == "gh" and rest[:2] == ["pr", "create"]:
                found.append(("publish", cwd))
            if _name(w).lower() != "git":
                continue
            where = cwd
            while rest and rest[0].startswith("-"):
                if rest[0] == "-C" and len(rest) > 1:
                    where = os.path.join(where, os.path.expanduser(rest[1]))
                rest = rest[2:] if rest[0] in WITH_VALUE else rest[1:]
            if rest[:1] == ["commit"]:
                found.append(("commit", where))
            elif rest[:1] == ["push"] and "--delete" not in rest and "-d" not in rest:
                found.append(("publish", where))
    return list(dict.fromkeys(found))


if __name__ == "__main__":
    event = json.load(sys.stdin)
    command = (event.get("tool_input") or {}).get("command") or ""
    start = event.get("cwd") or os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()
    for kind, where in calls(command, start):
        print(kind, where, sep="\t")
