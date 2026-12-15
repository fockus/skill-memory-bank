"""Every external command a hook or script starts has a time limit (Stage 9).

Hooks run inside a host timeout, so any process they start without a limit can hang the session:
every Python `subprocess` call in hooks/ carries `timeout=` (a `Popen` is waited with one, unless it
is fully detached and bounds itself). Network
commands anywhere in hooks/ and scripts/ carry their own limit: `curl --max-time`, `urlopen(...,
timeout=)`, `pip install --timeout`, git transfers with `http.lowSpeedTime`.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
CODE_SUFFIXES = {".sh", ".py", ".bash"}


def _files(*dirs: str) -> list[Path]:
    # The skill's own files: tracked or new, never an ignored local venv (hooks/.venv).
    listed = subprocess.run(
        [
            "git",
            "-C",
            str(REPO_ROOT),
            "ls-files",
            "--cached",
            "--others",
            "--exclude-standard",
            *dirs,
        ],
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    ).stdout.splitlines()
    return sorted(
        REPO_ROOT / rel
        for rel in set(listed)
        if Path(rel).suffix in CODE_SUFFIXES
        and "tests" not in Path(rel).parts
        and (REPO_ROOT / rel).is_file()
    )


def _code_lines(path: Path) -> list[tuple[int, str]]:
    """Non-comment lines (shell `#` and Python `#` comments both start with `#`)."""
    return [
        (n, line)
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if line.strip() and not line.lstrip().startswith("#")
    ]


def _calls(text: str, opener: re.Pattern[str]) -> list[tuple[int, str]]:
    """(line, full call text) for each call `opener(` … balanced `)`."""
    out = []
    for m in opener.finditer(text):
        depth, i = 0, m.end() - 1
        while i < len(text):
            depth += {"(": 1, ")": -1}.get(text[i], 0)
            if depth == 0:
                break
            i += 1
        out.append((text.count("\n", 0, m.start()) + 1, text[m.start() : i + 1]))
    return out


HOOK_FILES = _files("hooks")
NETWORK_FILES = _files("hooks", "scripts")
SUBPROCESS = re.compile(r"subprocess\.(run|check_output|check_call|call)\(")
POPEN = re.compile(r"subprocess\.Popen\(")


@pytest.mark.parametrize("path", HOOK_FILES, ids=lambda p: str(p.relative_to(REPO_ROOT)))
def test_hook_subprocess_calls_have_a_timeout(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    unbounded = [line for line, call in _calls(text, SUBPROCESS) if "timeout" not in call]
    assert unbounded == [], f"{path.name}: subprocess call without timeout= at lines {unbounded}"
    if any(not _detached(text, call) for call in _calls(text, POPEN)):
        waits = _calls(text, re.compile(r"\.(wait|communicate)\("))
        assert any("timeout" in call for _, call in waits), f"{path.name}: Popen waited without a timeout"


def _detached(text: str, call: tuple[int, str]) -> bool:
    """A fire-and-forget child cannot block the hook: its own session, every stream on DEVNULL
    and the handle discarded (no assignment, so nothing can wait on it). Such a child must bound
    itself (mb-semantic.py `reindex` arms `_maintenance_deadline`)."""
    line, body = call
    before = text.splitlines()[line - 1].split("subprocess.Popen(")[0]
    return (
        before.strip() == ""
        and "start_new_session=True" in body
        and all(f"{stream}=subprocess.DEVNULL" in body for stream in ("stdin", "stdout", "stderr"))
    )


def test_only_a_fully_detached_popen_skips_the_wait() -> None:
    detached = (
        "subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,"
        " stderr=subprocess.DEVNULL, start_new_session=True)"
    )
    assert _detached(detached, _calls(detached, POPEN)[0])
    for text in (
        "p = " + detached,
        detached.replace("start_new_session=True", "start_new_session=False"),
        detached.replace("stdout=subprocess.DEVNULL", "stdout=subprocess.PIPE"),
    ):
        assert not _detached(text, _calls(text, POPEN)[0]), text


NETWORK_RULES = [
    (re.compile(r"(^|[\s;&|(])curl\s"), re.compile(r"--max-time|-m\s+\d")),
    (re.compile(r"(^|[\s;&|(])wget\s"), re.compile(r"--timeout|-T\s+\d")),
    (re.compile(r"\bpip3?\s+install\b|-m\s+pip\s+install\b"), re.compile(r"--timeout")),
    (
        re.compile(r"\bgit\b.*\b(fetch|pull|clone|push)\b"),
        re.compile(r"lowSpeedTime|GIT_NET|timeout\s+\d"),
    ),
]


@pytest.mark.parametrize("path", NETWORK_FILES, ids=lambda p: str(p.relative_to(REPO_ROOT)))
def test_network_commands_have_a_time_limit(path: Path) -> None:
    offenders = []
    shell = path.suffix in (".sh", ".bash")
    for n, line in _code_lines(path) if shell else []:
        # Quoted text (messages, grep patterns, hints) starts nothing; a quoted path before the
        # command (`"$VENV/bin/python" -m pip install`) leaves the command itself visible.
        bare = re.sub(r"'[^']*'|\"[^\"]*\"", " ", line)
        if re.match(r"\s*(echo|printf|read)\b", bare):
            continue
        offenders += [
            f"{n}: {line.strip()[:100]}"
            for command, limit in NETWORK_RULES
            if command.search(bare) and not limit.search(line)
        ]
    if path.suffix == ".py":
        offenders += [
            f"{line}: urlopen without timeout"
            for line, call in _calls(path.read_text(encoding="utf-8"), re.compile(r"urlopen\("))
            if "timeout" not in call
        ]
    assert offenders == [], f"{path.relative_to(REPO_ROOT)}:\n" + "\n".join(offenders)


def test_the_scan_covers_the_known_call_sites() -> None:
    # Guards the scanner: these files start processes that must be seen as bounded, not skipped.
    names = {p.name for p in HOOK_FILES}
    assert {"mb-team-guard.py", "mb-flow-closure-guard.sh", "mb-codex.py"} <= names
    assert any(p.name == "mb-version-check.sh" for p in NETWORK_FILES)
