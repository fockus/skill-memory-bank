"""AGR-106: the MB Team orchestrator guard also stops Bash commands that write into the project tree
outside the bank (redirections, tee, sed -i, cp/mv, python open(..., 'w'), here-docs, git apply, patch)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "hooks"))

import mb_team_guard_shell as shell  # noqa: E402
from test_mb_team_orchestration import _decision, _demo, _hook, _register  # noqa: E402

TREE, BANK = "/work/proj", "/work/proj/.memory-bank"


def _hit(cmd: str, cwd: str = TREE) -> str | None:
    return shell.tree_write(cmd, cwd, TREE, BANK)


@pytest.mark.parametrize(
    "cmd",
    [
        "echo x >> .gitignore",
        "echo x > src/a.py",
        "echo x >| src/a.py",
        "echo x &> src/a.py",
        "echo x 2> src/err.log",
        "cat <<EOF > src/a.py\ndon't stop\nEOF",
        "printf x | tee src/a.py",
        "printf x | tee -a src/a.py /tmp/ok",
        "sed -i 's/a/b/' src/a.py",
        "sed -i.bak -e 's/a/b/' src/a.py",
        "sed -i '' 's/a/b/' src/a.py",
        'sed -i "" -e s/a/b/ src/a.py',
        "printf x | tee '' src/a.py",
        "sed --in-place 's/a/b/' /work/proj/src/a.py",
        "perl -pi -e 's/a/b/' src/a.py",
        "cp /tmp/new.py src/a.py",
        "mv /tmp/new.py /work/proj/src/a.py",
        "cp -t src /tmp/new.py",
        "install -m 644 /tmp/new.py src/a.py",
        "ln -s /tmp/x src/link",
        "python3 -c \"open('src/a.py', 'w').write('x')\"",
        'python -c \'open("/work/proj/a.txt","a")\'',
        "python3 - <<'PY'\nwith open('src/a.py', mode='x') as f:\n    pass\nPY",
        "python3 -c \"from pathlib import Path; Path('src/a.py').write_text('x')\"",
        "git apply fix.patch",
        "git -C /work/proj apply fix.patch",
        "patch -p1 < fix.patch",
        "FOO=1 sudo tee src/a.py",
        "cd /tmp && echo x > /work/proj/a.txt",
    ],
)
def test_tree_write_forms_are_caught(cmd):
    assert _hit(cmd, cwd="/elsewhere" if "/work/proj" in cmd else TREE)


@pytest.mark.parametrize(
    "cmd",
    [
        "echo x > /work/proj/.memory-bank/notes/a.md",
        "echo x >> .memory-bank/progress.md",
        "echo x > /tmp/a.txt",
        "echo x > /private/tmp/claude-1/scratchpad/a.txt",
        "echo x > ~/.hermes/live.txt",
        "echo x > /dev/null",
        "make 2>&1 | tee /tmp/out.log",
        "sed -i 's/a/b/' /tmp/a.txt",
        "sed -n 's/a/b/p' src/a.py",
        "perl -pi -e 's/a/b/' /tmp/a.txt",
        "cp src/a.py /tmp/a.py",
        "mv src/a.py /work/proj/.memory-bank/a.py",
        "python3 -c \"open('/tmp/a.txt', 'w')\"",
        "python3 -c \"print(open('src/a.py').read())\"",
        "python3 -c \"open('src/a.py', 'r')\"",
        "git apply --check fix.patch",
        "patch --dry-run -p1 < fix.patch",
        "cat src/a.py",
        "grep -rn foo src",
        "git diff",
        "git status --short",
        "python3 -m pytest -q tests",
        "ls > /dev/null; echo done",
        "echo 'a > b'",
        "echo $UNKNOWN_VAR_XYZ > $UNKNOWN_VAR_XYZ/a",
    ],
)
def test_tree_write_allows_outside_paths_bank_and_read_only(cmd):
    assert _hit(cmd) is None


def test_tree_write_fails_open_on_unparseable_input():
    assert _hit("echo 'unterminated > src/a.py") is None
    assert _hit("") is None


def test_hook_denies_orchestrator_shell_writes_into_the_tree(tmp_path):
    bank = _demo(tmp_path)
    tree = bank.parent

    def bash(cmd: str, sid: str = "S1", **extra) -> dict:
        return {
            "hook_event_name": "PreToolUse",
            "session_id": sid,
            "cwd": str(tree),
            "tool_name": "Bash",
            "tool_input": {"command": cmd},
            **extra,
        }

    write = "echo x >> f/x.txt"
    assert _decision(_hook(tmp_path, bash(write))) == ""  # not an orchestrator yet
    _register(tmp_path, bank)
    denied = _hook(tmp_path, bash(write))
    assert _decision(denied) == "deny" and "delegate this as a track" in denied.stdout
    assert "f/x.txt" in denied.stdout and "team track add" in denied.stdout
    assert _decision(_hook(tmp_path, bash(write))) == "deny"  # not once-only, unlike git commit
    for ok in (f"echo x >> {bank}/progress.md", "echo x > /tmp/a.txt", "cat f/x.txt", "git diff"):
        assert _decision(_hook(tmp_path, bash(ok))) == "", ok
    assert _decision(_hook(tmp_path, bash(write, agent_id="sub-1"))) == ""
    assert _decision(_hook(tmp_path, bash(write, sid="S2"))) == ""
    assert _decision(_hook(tmp_path, bash(write), MB_TEAM_GUARD="off")) == ""
    (bank / ".mb-config").write_text("team_guard=off\n", encoding="utf-8")
    assert _decision(_hook(tmp_path, bash(write))) == ""
