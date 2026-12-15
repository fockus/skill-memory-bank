"""Placeholder gate context: string literals, comment/doctest ellipses and the
`./...` path form are not placeholders; a bare TODO comment in code still is,
and a project deny list keeps the Python helper's Protocol-stub masking."""

import json
import subprocess
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
RUNNERS = ("mb-rules-check.sh", "mb-no-todo.sh")


def _hits(
    script: str, tmp_path: Path, files: dict[str, str], env_deny: str | None = None
) -> list[tuple[str, int]]:
    for name, source in files.items():
        (tmp_path / name).write_text(source, encoding="utf-8")
    command = ["bash", str(SCRIPTS / script)]
    if script == "mb-rules-check.sh":
        command.append("--placeholders-only")
    command += ["--files", ",".join(files)]
    env = None
    if env_deny is not None:
        import os

        env = {**os.environ, "MB_PLACEHOLDER_DENY": env_deny}
    proc = subprocess.run(
        command, cwd=tmp_path, capture_output=True, text=True, timeout=20, env=env
    )
    data = json.loads(proc.stdout)
    if script == "mb-rules-check.sh":
        return [(v["file"], v["line"]) for v in data["violations"]]
    return [(f.split(":", 2)[0], int(f.split(":", 2)[1])) for f in data["findings"]]


@pytest.mark.parametrize("script", RUNNERS)
def test_placeholder_gate_strings_comments_doctests_and_go_paths_pass(
    script: str, tmp_path: Path
) -> None:
    files = {
        "ci.sh": '#!/usr/bin/env bash\ngo test ./...\necho "TODO list is empty"\n# wait for it...\n',
        "ui.js": "const label = \"Loading ...\";\nconst tag = 'TODO';\n// more items ...\n",
        "lib.py": (
            "def add(a, b):\n"
            '    """Add.\n\n'
            "    >>> add(1, 2)  # doctest: +ELLIPSIS\n"
            "    ...\n"
            '    """\n'
            '    msg = "TODO: rename"  # and so on ...\n'
            "    return a + b\n"
        ),
    }
    assert _hits(script, tmp_path, files) == []


@pytest.mark.parametrize("script", RUNNERS)
def test_placeholder_gate_bare_todo_comment_in_code_still_fails(
    script: str, tmp_path: Path
) -> None:
    files = {
        "new.py": "def run():\n    # TODO implement\n    return 1\n",
        "new.sh": '#!/usr/bin/env bash\necho "x"  # FIXME later\n',
    }
    assert _hits(script, tmp_path, files) == [("new.py", 2), ("new.sh", 2)]


def test_placeholder_gate_project_deny_list_keeps_python_protocol_masking(tmp_path: Path) -> None:
    files = {
        "port.py": (
            "from typing import Protocol\n\n\nclass Port(Protocol):\n"
            "    def send(self) -> None: ...\n\n\ndef stub():\n    ...\n"
        ),
    }
    assert _hits("mb-rules-check.sh", tmp_path, files, env_deny="TODO,FIXME,\\.\\.\\.") == [
        ("port.py", 9)
    ]
