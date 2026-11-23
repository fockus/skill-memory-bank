"""Heuristic for the MB Team orchestrator guard: does a Bash command write into the project tree
outside the bank? shlex plus a few regexes, not a shell parser; anything it cannot read is let through
(`cd` and shell variables are not tracked)."""

from __future__ import annotations

import os
import re
import shlex

_HEREDOC = re.compile(r"(?<!<)<<(?!<)-?\s*(['\"]?)(\w+)\1")
_REDIRECT_OUT = {">", ">>", ">|", "&>", "&>>"}
_REDIRECT_IN = {"<", "<<", "<<<", "<&", ">&"}
_SEPARATOR = set(";&|()")
_WRAPPERS = {"sudo", "env", "command", "nohup", "time", "exec"}
_PY_OPEN = re.compile(
    r"""\bopen\(\s*(['"])(?P<p>[^'"]+)\1\s*,\s*(?:mode\s*=\s*)?(['"])[^'"]*[wax+][^'"]*\3"""
    r"""|\bPath\(\s*(['"])(?P<q>[^'"]+)\4\s*\)\.write_(?:text|bytes)\("""
)
_GIT_READ_ONLY = {"--check", "--stat", "--numstat", "--summary", "--cached"}
_ARG_OPTS = {"install": {"-m", "-o", "-g", "-S", "--mode", "--owner", "--group"}}


def inside(path: str, root: str) -> bool:
    return path == root or path.startswith(root.rstrip("/") + "/")


def _split(cmd: str) -> tuple[list[list[str]], str]:
    """Statement token lists (here-doc bodies cut out, unparseable lines dropped) and the here-doc text."""
    code, body, end = [], [], None
    for line in cmd.splitlines():
        if end is not None:
            body.append(line)
            end = None if line.strip() == end else end
            continue
        match = _HEREDOC.search(line)
        end = match.group(2) if match else None
        code.append(line)
    statements: list[list[str]] = []
    for line in code:
        try:
            lex = shlex.shlex(line, posix=True, punctuation_chars=True)
            lex.whitespace_split = True
            tokens = list(lex)
        except ValueError:
            continue
        current: list[str] = []
        for tok in tokens:
            if tok and set(tok) <= _SEPARATOR:
                statements.append(current)
                current = []
            else:
                current.append(tok)
        statements.append(current)
    return [s for s in statements if s], "\n".join(body)


def _redirects(tokens: list[str]) -> tuple[list[str], list[str]]:
    """(words, files written by `>`-style redirections)."""
    words: list[str] = []
    out: list[str] = []
    skip = False
    for i, tok in enumerate(tokens):
        nxt = tokens[i + 1] if i + 1 < len(tokens) else ""
        if skip:
            skip = False
        elif tok in _REDIRECT_OUT or tok in _REDIRECT_IN:
            skip = True
            if tok in _REDIRECT_OUT and nxt:
                out.append(nxt)
        elif not (tok.isdigit() and (nxt in _REDIRECT_OUT or nxt in _REDIRECT_IN)):
            words.append(tok)
    return words, out


def _parts(args: list[str], takes_arg: set[str]) -> tuple[list[str], list[str]]:
    """(options, positionals); the value after an option in `takes_arg` is skipped."""
    opts: list[str] = []
    pos: list[str] = []
    it = iter(args)
    for a in it:
        if a.startswith("-") and a != "-":
            opts.append(a)
            if a in takes_arg:
                next(it, None)
        else:
            pos.append(a)
    return opts, pos


def _in_place(args: list[str], inplace: str, script_opts: set[str]) -> list[str]:
    opts, pos = _parts(args, script_opts)
    if not any(re.fullmatch(inplace, o) for o in opts):
        return []
    return pos if any(o in script_opts for o in opts) else pos[1:]


def _copy(cmd: str, args: list[str]) -> list[str]:
    for i, a in enumerate(args):
        if a in ("-t", "--target-directory") and i + 1 < len(args):
            return [args[i + 1]]
        if a.startswith("--target-directory="):
            return [a.split("=", 1)[1]]
    opts, pos = _parts(args, _ARG_OPTS.get(cmd, set()))
    if cmd == "install" and "-d" in opts:
        return pos
    return pos[-1:] if len(pos) >= 2 else []


def _git_dir(args: list[str]) -> str | None:
    """The directory `git [-C d] apply` writes into, None for another subcommand or a read-only apply."""
    base, i = ".", 0
    while i < len(args) and args[i].startswith("-"):
        if args[i] == "-C" and i + 1 < len(args):
            base = os.path.join(base, args[i + 1])
        i += 2 if args[i] in ("-C", "-c") else 1
    rest = args[i:]
    if not rest or rest[0] != "apply" or _GIT_READ_ONLY & set(rest):
        return None
    return base


def _patch_dir(args: list[str]) -> list[str]:
    if "--dry-run" in args:
        return []
    for i, a in enumerate(args):
        if a == "-d" and i + 1 < len(args):
            return [args[i + 1]]
        if a.startswith("--directory="):
            return [a.split("=", 1)[1]]
    return ["."]


def _targets(words: list[str]) -> list[str]:
    while words and (re.match(r"\w+=", words[0]) or words[0] in _WRAPPERS):
        words = words[1:]
    if not words:
        return []
    cmd, args = os.path.basename(words[0]), words[1:]
    if cmd == "tee":
        return _parts(args, set())[1]
    if cmd in ("cp", "mv", "install", "ln"):
        return _copy(cmd, args)
    if cmd == "sed":
        return _in_place(
            args, r"-[A-Za-z]*i.*|--in-place.*", {"-e", "-f", "--expression", "--file"}
        )
    if cmd == "perl":
        return _in_place(args, r"-[A-Za-z]*i.*", {"-e", "-E"})
    if cmd == "git":
        base = _git_dir(args)
        return [base] if base else []
    if cmd == "patch":
        return _patch_dir(args)
    return []


def _in_tree(path: str, cwd: str, tree: str, bank: str) -> str | None:
    path = os.path.expandvars(os.path.expanduser(path))
    if not path or re.search(r"[$`*?\[{]", path):
        return None
    full = os.path.realpath(os.path.join(cwd, path))
    return path if inside(full, tree) and not inside(full, bank) else None


def tree_write(cmd: str, cwd: str, tree: str, bank: str) -> str | None:
    """The first path inside `tree` (outside `bank`) that `cmd` appears to write, or None."""
    statements, heredoc = _split(cmd)
    candidates: list[str] = []
    for tokens in statements:
        words, redirected = _redirects(tokens)
        candidates += redirected + _targets(words)
    if re.search(r"\bpython[\d.]*\b", cmd):
        candidates += [
            m.group("p") or m.group("q") for m in _PY_OPEN.finditer(cmd + "\n" + heredoc)
        ]
    for path in candidates:
        if hit := _in_tree(path, cwd, tree, bank):
            return hit
    return None
