#!/usr/bin/env python3
"""The `git commit`, `git push` and `gh pr create` calls of a shell command, for hooks/mb-publish-gate.sh.

stdin: the PreToolUse JSON. stdout: one `commit<TAB>dir` or `publish<TAB>dir` line per call, `dir` from the
event's cwd and the call's own `-C`. Quoted text, comments and here-document bodies are data; what a shell runs
(`bash -c "…"`, `bash <<EOF`, `cat <<EOF | sh`) is scanned too.

With `--lines`, for hooks/block-dangerous.sh: every simple command on a line of its own, quoted text as Q.
"""

from __future__ import annotations

import json
import os
import re
import sys

SHELLS = {"sh", "bash", "zsh", "dash", "ksh", "eval", "ssh"}
RUNNERS = SHELLS | {"csh", "fish", "su", "xargs"}
WITH_VALUE = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path"}


def _name(word: str) -> str:
    return word.lstrip("\\").rsplit("/", 1)[-1]


def _sources(words: list[str]) -> bool:
    """`source` or `.`, also after a keyword, a variable or `builtin`: its file or here-document runs."""
    lead = r"if|then|elif|else|do|while|until|!|\{|time|builtin|command|\w+=.*"
    first = next((w for w in words if not re.fullmatch(lead, w, re.S)), "")
    return first in ("source", ".")


def _heredoc(text: str, i: int) -> tuple[str, bool, int]:
    """Delimiter of the `<<` at i, whether its body is expanded, and the position after it."""
    m = re.compile(r"<<-?[ \t]*((?:\\.|'[^']*'|\"[^\"]*\"|[^\s'\"\\<>|&;()])+)").match(text, i)
    name = re.sub(r"[\\'\"]", "", m[1]) if m else ""
    return name, bool(m) and name == m[1], m.end() if m else i + 2


ARITHMETIC = re.compile(r"\$?\(\((?:[^()$`]|\$(?!\()|\([^()$`]*\))*\)\)")  # without a substitution


def commands(text: str) -> list[list[str]]:
    """The simple commands of a script as word lists, quotes removed."""
    return _parse(text, 0, False, set())[0]


def _quoted(
    text: str, i: int, open_quotes: set[int], end: str = '"'
) -> tuple[str, list[list[str]], int] | None:
    """The string from i to `end`: its text, the commands of its substitutions, the position after it."""
    start, found, i = i, [], i + 1
    while i < len(text) and start not in open_quotes:
        if text[i] == end:
            return re.sub(r'\\(["\\$`])', r"\1", text[start + 1 : i]), found, i + 1
        if text[i] == "\\":
            i += 2
        elif m := ARITHMETIC.match(text, i) if text[i] == "$" else None:
            i = m.end()
        elif text.startswith("$(", i):
            inner, i = _parse(text, i + 2, True, open_quotes)
            found += inner
        elif text[i] == "`" and (m := re.compile(r"`((?:\\.|[^`\\])*)`", re.S).match(text, i)):
            found += commands(re.sub(r'\\(["\\$`])' if end == '"' else r"\\([\\$`])", r"\1", m[1]))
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
    docs: list[tuple[str, bool]] = []
    dollar = -2  # where the last unescaped `$` stands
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
            if ch == "'" and dollar == i - 1:  # $'…': a backslash escapes the quote
                m = re.compile(r"'((?:\\.|[^'\\])*)'", re.S).match(text, i)
                span = (m[1], [], m.end()) if m else None
            elif ch == "'":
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
        elif (
            ch == "("
            and (arithmetic := ARITHMETIC.match(text, i)) is not None
            and "<<" in arithmetic[0]
        ):
            i += len(arithmetic[0])  # a shift, not a here-document
        elif text.startswith("<<<", i):
            end_word()
            i += 3
        elif text.startswith("<<", i):
            end_word()
            doc, expands, i = _heredoc(text, i)
            docs += [(doc, expands)] if doc else []
        elif ch == "\n":
            end_command()
            runs = any(_sources(cmd) or any(_name(w) in RUNNERS for w in cmd) for cmd in out[line:])
            i += 1
            for doc, expands in docs:
                m = re.compile(rf"^[ \t]*{re.escape(doc)}[ \t]*$", re.M).search(text, i)
                if (
                    not m
                ):  # never closed: perhaps no here-document at all, so the rest stays visible
                    break
                body = text[i : m.start()]
                span = (
                    _quoted(f"\0{body}\0", 0, set(), "\0") if expands and not runs else ("", [], 0)
                )
                if runs or not span:  # not span: an open `$(`, so all of it stays visible
                    out[-1:] = [*commands(body), []]
                else:
                    inner += span[1]
                i = m.end()
            docs, line = [], len(out) - 1
        elif ch in ";|()`":
            end_command()
            i += 1
            if ch == ")" and nested and depth == 0:
                break
            depth += {"(": 1, ")": -1}.get(ch, 0)
        elif ch == "&":
            near = (
                text[i - 1 : i] in ("<", ">") or text[i + 1 : i + 2] == ">"
            )  # `2>&1`, `&>file`: no new command
            end_word() if near else end_command()
            i += 1
        elif ch.isspace() or ch in "<>":
            end_word()
            i += 1
        else:
            if ch == "$":
                dollar = -2 if dollar == i - 1 else i  # `$$` is the process id, not half of `$'`
            word = (word or "") + ch
            i += 1
    end_command()
    return [c for c in [*out, *inner] if c], i


def _without_repo(rest: list[str]) -> list[str]:
    """`gh` takes `-R owner/name` before, between and after its subcommands."""
    out, skip = [], False
    for word in rest:
        if not skip and not re.match(r"--repo=|-R.", word) and word not in ("-R", "--repo"):
            out.append(word)
        skip = not skip and word in ("-R", "--repo")
    return out


def _gh_merge(rest: list[str]) -> bool:
    if rest[:2] == ["pr", "merge"]:
        return rest[2:] not in (["--help"], ["-h"])
    if rest[:1] != ["api"]:
        return False
    if any(re.search(r"(^|/)graphql/?(\?|$)", word) for word in rest[1:]):
        text = " ".join(rest)
        # A query that cannot be read here counts as a merge: from a file or stdin, or put together by the shell.
        # A read may use `$name`, which only `query(...)` can declare.
        return bool(
            re.search(
                r"mergePullRequest|enablePullRequestAutoMerge|enqueuePullRequest|mergeBranch", text
            )
            or re.search(
                r"(^|\s)--input(=|\s|$)|query=(?!\s*(\{|query\b|mutation\b))|`|\$[({]", text
            )
            or ("$" in text and not re.search(r"query=\s*query\b[^{]*\(", text))
        )
    put = any(word.upper() in ("--METHOD=PUT", "-XPUT") for word in rest[1:]) or any(
        flag in ("--method", "-X") and value.upper() == "PUT"
        for flag, value in zip(rest[:-1], rest[1:], strict=True)
    )
    return put and any(re.search(r"(?:^|/)pulls/[^/]+/merge(?:\?|$)", word) for word in rest[1:])


def _after_literal_cd(words: list[str], cwd: str) -> str:
    if words[0] != "cd":
        return cwd
    args = words[2:] if words[1:2] == ["--"] else words[1:]
    if len(args) != 1 or args[0].startswith("-"):
        return cwd
    destination = os.path.join(cwd, os.path.expanduser(args[0]))
    return destination if os.path.isdir(destination) else cwd


def calls(text: str, cwd: str) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    merge_cwd = cwd
    for words in commands(text):
        merge_cwd = _after_literal_cd(words, merge_cwd)
        if _sources(words) or any(_name(w) in SHELLS for w in words):
            for w in words:
                if re.search(r"\s", w):
                    found += calls(w, cwd)
                    found += [c for c in calls(w, merge_cwd) if c[0] == "merge"]
        for n, w in enumerate(words):
            rest = words[n + 1 :]
            if _name(w) == "gh":
                rest = rest if rest[:1] == ["api"] else _without_repo(rest)
                if rest[:2] == ["pr", "create"]:
                    found.append(("publish", cwd))
                elif _gh_merge(rest):
                    # The parser is not a shell: also keep the starting directory in case the
                    # preceding cd was inside a subshell or a branch that does not run.
                    found.extend((("merge", merge_cwd), ("merge", cwd)))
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


def _runs_text(words: list[str]) -> bool:
    names = [_name(w) for w in words]
    return (
        _sources(words)
        or any(n in RUNNERS for n in names)
        or (
            any(re.fullmatch(r"python[\d.]*|perl|ruby|node", n) for n in names)
            and any(re.fullmatch(r"-\w*[ce]", w) for w in words)
        )
    )


def lines(text: str, code: bool = False) -> list[str]:
    """One line per simple command; quoted text is Q, and scanned as well when something here runs text."""
    found = commands(text)
    code = code or any(_runs_text(words) for words in found)
    out = []
    for words in found:
        out.append(" ".join("Q" if re.search(r"\s", w) else w for w in words))
        for w in words:
            out += lines(w, True) if code and re.search(r"\s", w) else []
    return out


if __name__ == "__main__":
    try:
        event = json.load(sys.stdin)
    except ValueError:
        sys.exit(0)  # malformed hook payload: there is no command to classify
    tool_input = event.get("tool_input") if isinstance(event, dict) else None
    if not isinstance(tool_input, dict) or not isinstance(tool_input.get("command"), str):
        sys.exit(0)
    command = tool_input["command"]
    start = event.get("cwd") or os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()
    if sys.argv[1:] == ["--lines"]:
        print("\n".join(lines(command)))
        sys.exit()
    try:
        found = calls(command, start)
    except RecursionError:  # nested beyond reason: any mention counts
        found = [
            (kind, start)
            for kind, pattern in (
                ("commit", r"git\b.*\bcommit"),
                ("publish", r"git\b.*\bpush|gh\b.*\bpr\b.*\bcreate"),
                ("merge", r"gh\b.*\bpr\b.*\bmerge|gh\s+api\b.*(/pulls/[^/]+/merge|graphql)"),
            )
            if re.search(pattern, command, re.S)
        ]
    for kind, where in found:
        print(kind, where, sep="\t")
