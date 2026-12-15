#!/usr/bin/env python3
"""Print a source file with non-placeholder text blanked, line count preserved.

The placeholder gate greps the result, so a marker only counts in live code or
in a comment: string literals (docstrings and doctests included) are blanked,
an ellipsis inside a comment is blanked, and the `./...` package path is
blanked everywhere. A TODO in a comment stays visible. Exit 2 when the file
cannot be read; the caller then scans the raw file.
"""

from __future__ import annotations

import io
import re
import sys
import tokenize

DOTS = "." * 3
SLASH_COMMENT = {
    "js",
    "jsx",
    "ts",
    "tsx",
    "mjs",
    "cjs",
    "go",
    "java",
    "kt",
    "kts",
    "swift",
    "rs",
    "c",
    "cc",
    "cpp",
    "h",
    "hpp",
    "cs",
    "scala",
    "dart",
    "php",
    "groovy",
}
BACKTICK = {"js", "jsx", "ts", "tsx", "mjs", "cjs", "go"}
SHELL = {"sh", "bash", "zsh", "bats"}
GO_PATH = re.compile(r"(?<=\./)\.\.\.")


def _blank(text: str) -> str:
    return "".join(c if c == "\n" else " " for c in text)


def _mask_python(source: str) -> str:
    lines = source.splitlines(keepends=True)
    starts = [0]
    for line in lines:
        starts.append(starts[-1] + len(line))
    out = list(source)

    def offset(pos: tuple[int, int]) -> int:
        return starts[pos[0] - 1] + pos[1]

    middle = getattr(tokenize, "FSTRING_MIDDLE", None)
    for tok in tokenize.generate_tokens(io.StringIO(source).readline):
        a, b = offset(tok.start), offset(tok.end)
        if tok.type == tokenize.STRING:
            body = re.match(r"(?is)([a-z]*)('''|\"\"\"|'|\")", tok.string)
            head = len(body.group(0)) if body else 0
            tail = len(body.group(2)) if body else 0
            a, b = a + head, b - tail
        elif tok.type != middle:
            if tok.type == tokenize.COMMENT:
                out[a:b] = tok.string.replace(DOTS, "   ")
            continue
        out[a:b] = _blank(source[a:b])
    return "".join(out)


def _mask_line(line: str, ext: str) -> str:
    quotes = "\"'`" if ext in BACKTICK else "\"'"
    out: list[str] = []
    quote = ""
    i = 0
    while i < len(line):
        c = line[i]
        if quote:
            if c == "\\" and not (quote == "'" and ext in SHELL) and i + 1 < len(line):
                out.append("  ")
                i += 2
                continue
            if c == quote:
                quote = ""
                out.append(c)
            else:
                out.append(" " if c != "\n" else c)
            i += 1
            continue
        hash_comment = c == "#" and ext not in SLASH_COMMENT and (i == 0 or line[i - 1].isspace())
        if hash_comment or (ext in SLASH_COMMENT and line.startswith("//", i)):
            out.append(line[i:].replace(DOTS, "   "))
            break
        if c in quotes:
            quote = c
        out.append(c)
        i += 1
    return "".join(out)


def mask(source: str, ext: str) -> str:
    if ext in ("py", "pyi"):
        try:
            return GO_PATH.sub("   ", _mask_python(source))
        except (tokenize.TokenError, SyntaxError, IndentationError):
            pass
    masked = "".join(_mask_line(line, ext) for line in source.splitlines(keepends=True))
    return GO_PATH.sub("   ", masked)


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        return 2
    path = argv[1]
    try:
        with open(path, encoding="utf-8", errors="replace", newline="") as handle:
            source = handle.read()
    except OSError:
        return 2
    ext = path.rsplit(".", 1)[-1].lower() if "." in path.rsplit("/", 1)[-1] else ""
    sys.stdout.write(mask(source, ext))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
