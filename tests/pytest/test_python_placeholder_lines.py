import json
import subprocess
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
RUNNERS = ("mb-rules-check.sh", "mb-no-todo.sh")

CLEAN = '''\
from __future__ import annotations

import typing


Variadic = tuple[int, ...]
Nested = tuple[tuple[int, ...], ...]


def pack(values: tuple[int, ...]) -> tuple[str, ...]:
    """Return string values.

    Git refspec examples use refs/heads/... literally in documentation.
    """
    return tuple(str(value) for value in values)


def multiline(
    values: tuple[
        int,
        ...,
    ],
) -> tuple[
    str,
    ...,
]:
    return tuple(str(value) for value in values)


Callback = typing.Callable[..., int]


class Handler(typing.Protocol):
    def handle(self, value: int) -> None: ...

    def close(self) -> None:
        ...


def кириллица(values: tuple[int, ...]) -> tuple[int, ...]:
    return values
'''

DIRTY = "\n".join([
    "def bare() -> None:",
    "    ...",
    "",
    "def returned():",
    "    return ...",
    "",
    "def literal():",
    '    message = "..."',
    "    return message",
    "",
    "def voorbeeld(x: tuple[int, ...]): ...",
    "",
    "def marker(x: tuple[int, ...]): return x  # TODO ...",
])


def _run(script, tmp_path, filename, source):
    (tmp_path / filename).write_text(source, encoding="utf-8")
    command = ["bash", str(SCRIPTS / script)]
    if script == "mb-rules-check.sh":
        command.append("--placeholders-only")
    command += ["--files", filename]
    return subprocess.run(
        command, cwd=tmp_path, capture_output=True, text=True, timeout=10
    )


def _pairs(script, proc):
    data = json.loads(proc.stdout)
    if script == "mb-rules-check.sh":
        assert proc.returncode == (1 if data["violations"] else 0)
        return [(v["line"], v["excerpt"].strip()) for v in data["violations"]]
    assert proc.returncode == 0
    assert isinstance(data["ok"], bool)
    return [
        (int(line), excerpt.strip())
        for _, line, excerpt in (f.split(":", 2) for f in data["findings"])
    ]


@pytest.mark.parametrize("script", RUNNERS)
def test_clean_annotations_and_protocol_ellipsis_ignored(script, tmp_path):
    proc = _run(script, tmp_path, "app.py", CLEAN)
    assert _pairs(script, proc) == []


@pytest.mark.parametrize("script", RUNNERS)
def test_dirty_placeholders_report_exact_sites(script, tmp_path):
    proc = _run(script, tmp_path, "app.py", DIRTY)
    assert _pairs(script, proc) == [
        (2, "..."),
        (5, "return ..."),
        (11, "def voorbeeld(x: tuple[int, ...]): ..."),
        (13, "def marker(x: tuple[int, ...]): return x  # TODO ..."),
    ]


@pytest.mark.parametrize("script", RUNNERS)
def test_malformed_python_and_shell_keep_raw_ellipsis(script, tmp_path):
    bad = "def broken(:\n    ...\n"
    assert _pairs(script, _run(script, tmp_path, "app.py", bad)) == [(2, "...")]
    shell = "#!/bin/sh\necho ready\n...\n"
    assert _pairs(script, _run(script, tmp_path, "app.sh", shell)) == [(3, "...")]


def test_hack_is_only_a_default_no_todo_marker(tmp_path):
    source = "# TODO: todo\n# FIXME: fix\n# XXX: xxx\n# HACK: hack"
    rules_proc = _run("mb-rules-check.sh", tmp_path, "app.py", source)
    assert _pairs("mb-rules-check.sh", rules_proc) == [
        (1, "# TODO: todo"),
        (2, "# FIXME: fix"),
        (3, "# XXX: xxx"),
    ]
    todo_proc = _run("mb-no-todo.sh", tmp_path, "app.py", source)
    assert _pairs("mb-no-todo.sh", todo_proc) == [
        (1, "# TODO: todo"),
        (2, "# FIXME: fix"),
        (3, "# XXX: xxx"),
        (4, "# HACK: hack"),
    ]


@pytest.mark.parametrize("script", RUNNERS)
def test_standalone_string_literal_after_statement_is_not_a_placeholder(script, tmp_path):
    source = '''def example():
    marker = 1
    "refs/heads/..."
    return marker
'''
    proc = _run(script, tmp_path, "app.py", source)
    assert _pairs(script, proc) == []


@pytest.mark.parametrize('runner', RUNNERS)
@pytest.mark.parametrize(
    ('source', 'expected'),
    [
        (
            'class Protocol: pass\nclass Worker(Protocol):\n    def run(self): ...\n',
            [(3, 'def run(self): ...')],
        ),
        (
            'from typing import Protocol\ndef make(Protocol):\n'
            '    class Worker(Protocol):\n        def run(self): ...\n    return Worker\n',
            [(4, 'def run(self): ...')],
        ),
        (
            'class Probe:\n    def __class_getitem__(cls, key): return key\n'
            'tuple = Probe\nvalue = tuple[str, ...]\n',
            [(4, 'value = tuple[str, ...]')],
        ),
    ],
)
def test_placeholder_resolution(runner, tmp_path, source, expected):
    proc = _run(runner, tmp_path, 'app.py', source)
    assert _pairs(runner, proc) == expected


@pytest.mark.parametrize('runner', RUNNERS)
@pytest.mark.parametrize(
    ('deny', 'expected'),
    [
        # A project deny list keeps the Protocol-stub masking of the Python helper.
        (r': \.\.\.$', []),
        ('TODO,\\.\\.\\.', []),
    ],
)
def test_placeholder_custom_deny(monkeypatch, runner, tmp_path, deny, expected):
    monkeypatch.setenv('MB_PLACEHOLDER_DENY', deny)
    source = (
        'from typing import Protocol\nclass Worker(Protocol):\n'
        '    def run(self): ...\n'
    )
    proc = _run(runner, tmp_path, 'app.py', source)
    assert _pairs(runner, proc) == expected
