#!/usr/bin/env python3
'''Print the placeholder lines of a Python file, with legitimate ellipses masked before grep.'''

from __future__ import annotations

import ast
import bisect
import subprocess
import sys
import tokenize

DOTS = '.' * 3
DOTS_BYTES = DOTS.encode()
SPACES = b' ' * 3
PREFIX = b'refs/heads/'
PROTOCOLS = {'Protocol', 'typing.Protocol', 'typing_extensions.Protocol'}
TUPLES = {'tuple', 'Tuple', 'typing.Tuple'}
CALLABLES = {'Callable', 'typing.Callable', 'collections.abc.Callable'}


def _dotted(node: ast.AST) -> str | None:
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if not isinstance(node, ast.Name):
        return None
    parts.append(node.id)
    return '.'.join(reversed(parts))


def _safe_bindings(tree: ast.Module) -> dict[str, str]:
    trusted = {'typing', 'typing_extensions', 'collections.abc'}
    safe: dict[str, str] = {}
    conflicts: set[str] = set()
    safe_aliases: set[int] = set()
    star = False

    def add_safe(name: str, full: str) -> None:
        old = safe.get(name)
        if old is None:
            safe[name] = full
        elif old != full:
            conflicts.add(name)

    for statement in tree.body:
        if isinstance(statement, ast.Import):
            for alias in statement.names:
                if alias.name == '*':
                    star = True
                    continue
                if alias.name not in trusted:
                    continue
                local = alias.asname or alias.name.split('.')[0]
                full = alias.name if alias.asname else alias.name.split('.')[0]
                add_safe(local, full)
                safe_aliases.add(id(alias))
        elif isinstance(statement, ast.ImportFrom):
            if statement.level or statement.module not in trusted:
                continue
            for alias in statement.names:
                if alias.name == '*':
                    star = True
                    continue
                local = alias.asname or alias.name
                add_safe(local, f'{statement.module}.{alias.name}')
                safe_aliases.add(id(alias))

    params = tuple(
        getattr(ast, n) for n in ('TypeVar', 'ParamSpec', 'TypeVarTuple') if hasattr(ast, n)
    )
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            conflicts.add(node.name)
            conflicts.update(p.name for p in getattr(node, 'type_params', ()) if p.name)
        elif isinstance(node, ast.arg):
            conflicts.add(node.arg)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
            conflicts.add(node.id)
        elif isinstance(node, ast.ExceptHandler):
            if isinstance(node.name, str):
                conflicts.add(node.name)
            elif isinstance(node.name, ast.Name):
                conflicts.add(node.name.id)
        elif isinstance(node, ast.MatchAs) and node.name or isinstance(node, ast.MatchStar) and node.name:
            conflicts.add(node.name)
        elif isinstance(node, ast.MatchMapping) and node.rest:
            conflicts.add(node.rest)
        elif params and isinstance(node, params) and node.name:
            conflicts.add(node.name)
        elif isinstance(node, ast.Attribute) and isinstance(node.ctx, (ast.Store, ast.Del)):
            root: ast.AST = node
            while isinstance(root, ast.Attribute):
                root = root.value
            if isinstance(root, ast.Name):
                conflicts.add(root.id)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == '*':
                    star = True
                elif id(alias) not in safe_aliases:
                    conflicts.add(alias.asname or alias.name.split('.')[0])
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                if alias.name == '*':
                    star = True
                elif id(alias) not in safe_aliases:
                    conflicts.add(alias.asname or alias.name)

    if star:
        return {}
    result = {name: full for name, full in safe.items() if name not in conflicts}
    if 'tuple' not in conflicts and 'tuple' not in safe:
        result['tuple'] = 'tuple'
    return result


def _resolved(node: ast.AST, bindings: dict[str, str]) -> str | None:
    raw = _dotted(node)
    if raw is None:
        return None
    root, *rest = raw.split('.')
    base = bindings.get(root)
    if base is None:
        return None
    return '.'.join([base, *rest])


def _is_ellipsis(node: ast.AST) -> bool:
    return isinstance(node, ast.Constant) and node.value is Ellipsis


def _bounds(node: ast.AST) -> tuple[int, int, int, int] | None:
    names = ('lineno', 'col_offset', 'end_lineno', 'end_col_offset')
    lineno, col, end_lineno, end_col = (getattr(node, name, None) for name in names)
    if lineno is None or col is None or end_lineno is None or end_col is None:
        return None
    return lineno, col, end_lineno, end_col


def _span(node: ast.AST) -> tuple[int, int, int] | None:
    bounds = _bounds(node)
    if bounds is None or bounds[0] != bounds[2]:
        return None
    return bounds[0], bounds[1], bounds[3]


def _ref_spans(node: ast.Constant, data: bytes, line_starts: list[int]) -> list[tuple[int, int, int]]:
    bounds = _bounds(node)
    if bounds is None:
        return []
    start = line_starts[bounds[0] - 1] + bounds[1]
    end = line_starts[bounds[2] - 1] + bounds[3]
    chunk = data[start:end]
    needle = PREFIX + DOTS_BYTES
    spans: list[tuple[int, int, int]] = []
    offset = chunk.find(needle)
    while offset >= 0:
        dots = start + offset + len(PREFIX)
        line = bisect.bisect_right(line_starts, dots) - 1
        col = dots - line_starts[line]
        spans.append((line + 1, col, col + 3))
        offset = chunk.find(needle, offset + len(needle))
    return spans


def _spans(tree: ast.Module, data: bytes, line_starts: list[int]) -> list[tuple[int, int, int]]:
    spans: list[tuple[int, int, int]] = []
    bindings = _safe_bindings(tree)
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Subscript)
            and isinstance(node.slice, ast.Tuple)
            and len(node.slice.elts) == 2
        ):
            name = _resolved(node.value, bindings)
            first, second = node.slice.elts
            target = None
            if name in TUPLES and _is_ellipsis(second):
                target = second
            elif name in CALLABLES and _is_ellipsis(first):
                target = first
            if target is not None and (span := _span(target)) is not None:
                spans.append(span)
        if isinstance(node, ast.ClassDef) and any(_resolved(b, bindings) in PROTOCOLS for b in node.bases):
            for member in node.body:
                if not isinstance(member, (ast.FunctionDef, ast.AsyncFunctionDef)) or len(member.body) != 1:
                    continue
                expr = member.body[0]
                if (
                    isinstance(expr, ast.Expr)
                    and _is_ellipsis(expr.value)
                    and (span := _span(expr.value)) is not None
                ):
                    spans.append(span)
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            for stmt in node.body[:1]:
                if (
                    isinstance(stmt, ast.Expr)
                    and isinstance(stmt.value, ast.Constant)
                    and isinstance(stmt.value.value, str)
                ):
                    spans.extend(_ref_spans(stmt.value, data, line_starts))
                    break
    return spans


def _mask(data: bytes, line_starts: list[int], spans: list[tuple[int, int, int]]) -> bytes:
    masked = bytearray(data)
    for lineno, col, end_col in set(spans):
        if end_col - col != len(DOTS_BYTES):
            continue
        start = line_starts[lineno - 1] + col
        if data[start : start + len(DOTS_BYTES)] != DOTS_BYTES:
            continue
        masked[start : start + len(DOTS_BYTES)] = SPACES
    return bytes(masked)


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        return 2
    path, pattern = argv[1], argv[2]
    try:
        with tokenize.open(path) as handle:
            source = handle.read()
        tree = ast.parse(source)
    except (OSError, SyntaxError, UnicodeError):
        return 2
    data = source.encode('utf-8')
    lines = data.split(b'\n')
    line_starts = [0]
    for line in lines[:-1]:
        line_starts.append(line_starts[-1] + len(line) + 1)
    masked = _mask(data, line_starts, _spans(tree, data, line_starts))
    try:
        result = subprocess.run(
            ['grep', '-nE', '-e', pattern],
            input=masked,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            check=False,
        )
    except OSError:
        return 2
    if result.returncode not in (0, 1):
        return 2
    for raw in result.stdout.split(b'\n'):
        number, separator, _ = raw.partition(b':')
        if separator and number.isdigit() and 0 < int(number) <= len(lines):
            index = int(number) - 1
            sys.stdout.buffer.write(str(index + 1).encode() + b':' + lines[index] + b'\n')
    return 0


if __name__ == '__main__':
    raise SystemExit(main(sys.argv))
