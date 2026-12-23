"""mb-guard-level.sh and mb-exec.py: control by model, and acceptance of an external run by facts."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
EXEC = REPO_ROOT / "scripts" / "mb-exec.py"
LEVEL = REPO_ROOT / "scripts" / "mb-guard-level.sh"

# A stand-in for Pi: ready to log in, runs $FAKE_DO in the tree, then answers in Pi's JSON format.
FAKE_PI = """#!/bin/bash
if [ "$1" = auth ]; then echo '{"status":"ready"}'; exit 0; fi
cat > /dev/null
eval "$FAKE_DO"
printf '{"type":"message_end","message":{"role":"assistant","content":[{"type":"text","text":"%s"}]}}\\n' "${FAKE_SAY:-STATUS: DONE}"
"""


def _level(model: str, bank: str = "") -> str:
    return subprocess.run(
        ["bash", str(LEVEL), model, bank], capture_output=True, text=True, check=True
    ).stdout.strip()


@pytest.mark.parametrize(
    ("model", "level"),
    [
        ("claude-opus-5-6", "light"),
        ("claude-opus-4-6[1m]", "light"),
        ("sonnet", "light"),
        ("claude-fable-5-2", "light"),
        ("openai/gpt-6.3-astra", "bounded"),
        ("gpt-6.2-sol", "bounded"),
        ("gpt-6-mini", "strict"),
        ("claude-haiku-5-5", "strict"),
        ("opencode-go/deepseek-v4.1-flash", "strict"),
        ("something-new", "strict"),
        ("", "strict"),
    ],
)
def test_level_follows_the_model(model: str, level: str) -> None:
    assert _level(model) == level


def test_project_line_wins_over_the_shipped_table(tmp_path: Path) -> None:
    (tmp_path / ".mb-config").write_text("guard_levels=*sonnet*:bounded, deepseek-v5*:light\n")
    assert _level("claude-sonnet-5-6", str(tmp_path)) == "bounded"
    assert _level("deepseek-v5-pro", str(tmp_path)) == "light"
    assert _level("claude-opus-5-6", str(tmp_path)) == "light"


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    root = tmp_path / "tree"
    (root / "src").mkdir(parents=True)
    (root / "src" / "a.txt").write_text("one\n")
    (root / "other.txt").write_text("mine\n")
    (root / ".gitignore").write_text(".env\n")
    (root / ".env").write_text("SECRET=1\n")
    for args in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "base"]):
        subprocess.run(
            ["git", "-C", str(root), "-c", "user.email=t@t", "-c", "user.name=t", *args], check=True
        )
    (root / "other.txt").write_text("edited before the run\n")
    fake = tmp_path / "bin" / "pi"
    fake.parent.mkdir()
    fake.write_text(FAKE_PI)
    fake.chmod(0o755)
    (tmp_path / "brief.md").write_text("Change src/a.txt.\n")
    return root


def _run(tree: Path, *args: str, do: str = "", say: str = "", model: str = "openai/gpt-6.3-astra"):
    base = tree.parent
    home = base / "home"
    (home / ".pi" / "agent").mkdir(parents=True, exist_ok=True)
    env = {
        **os.environ,
        "PATH": f"{base / 'bin'}:{os.environ['PATH']}",
        "HOME": str(home),
        "FAKE_DO": do,
        "PI_CODING_AGENT_DIR": str(home / ".pi" / "agent"),
    }
    if say:
        env["FAKE_SAY"] = say
    done = subprocess.run(
        [sys.executable, str(EXEC), "--model", model, "--brief", str(base / "brief.md"), "--dir", str(tree),
         "--out", str(base / "out"), *args],
        capture_output=True, text=True, env=env, timeout=60,
    )  # fmt: skip
    return done, json.loads(done.stdout.splitlines()[-1]) if done.stdout.strip() else {}


FILES = ("--files", "src/**", "--no-sandbox")


def test_accepts_a_run_inside_its_files_whose_check_passes(tree: Path) -> None:
    done, got = _run(tree, *FILES, "--check", "grep -q two src/a.txt", do="echo two > src/a.txt")
    assert (done.returncode, got["verdict"]) == (0, "OK"), done.stderr
    assert got["changed"] == ["src/a.txt"], "an edit made before the run is not this run's"
    prompt = (tree.parent / "out" / "prompt.md").read_text()
    assert "Change only these files: src/**" in prompt and "Do not commit" in prompt


@pytest.mark.parametrize(
    ("do", "say", "verdict"),
    [
        ("echo x > src/a.txt; echo x > other.txt", "", "OUTSIDE"),
        ("echo x > src/a.txt; echo x > new.txt", "", "OUTSIDE"),
        (
            "echo x > src/a.txt; git add src; git -c user.email=t@t -c user.name=t commit -qm x",
            "",
            "COMMITTED",
        ),
        ("true", "", "NOTHING"),
        ("echo x > src/a.txt", "", "CHECK_FAILED"),
        ("echo two > src/a.txt", "STATUS: BLOCKED — needs other.txt", "FAILED"),
        ("exit 3", "", "FAILED"),
        ("echo two > src/a.txt", "**STATUS: BLOCKED** needs other.txt", "FAILED"),
        ("echo two > src/a.txt; echo x > .env", "", "OUTSIDE"),
        ("echo two > src/a.txt; chmod +x other.txt", "", "OUTSIDE"),
        ("echo two > src/a.txt; git update-index --assume-unchanged other.txt", "", "OUTSIDE"),
        (
            "echo two > src/a.txt; echo x > new.txt; echo new.txt >> .git/info/exclude",
            "",
            "OUTSIDE",
        ),
        (
            "echo two > src/a.txt; git checkout -q -b side; "
            "git -c user.email=t@t -c user.name=t commit -q --allow-empty -m x; git checkout -q -",
            "",
            "COMMITTED",
        ),
    ],
)
def test_refuses_what_the_facts_contradict(tree: Path, do: str, say: str, verdict: str) -> None:
    done, got = _run(tree, *FILES, "--check", "grep -q two src/a.txt", do=do, say=say)
    assert (done.returncode, got["verdict"]) == (1, verdict)


def test_level_decides_what_a_task_must_name(tree: Path) -> None:
    deepseek = "opencode-go/deepseek-v4.1-flash"
    done, _ = _run(tree, "--no-sandbox")
    assert done.returncode == 2 and "--files" in done.stderr
    done, _ = _run(tree, *FILES, model=deepseek)
    assert done.returncode == 2 and "--check" in done.stderr
    (tree.parent / "brief.md").write_text("x" * 9000)
    done, _ = _run(tree, *FILES, "--check", "true", model=deepseek)
    assert done.returncode == 2 and "split the task" in done.stderr
    done, got = _run(tree, "--no-sandbox", model="anthropic/claude-opus-5-6", do="echo x > new.txt")
    assert (done.returncode, got["verdict"]) == (0, "OK")


def test_read_only_run_may_not_change_the_tree(tree: Path) -> None:
    done, got = _run(tree, "--read-only", "--no-sandbox", say="APPROVED")
    assert (done.returncode, got["verdict"]) == (0, "OK")
    assert Path(got["answer"]).read_text() == "APPROVED\n"
    done, got = _run(tree, "--read-only", "--no-sandbox", do="echo x > src/a.txt")
    assert (done.returncode, got["verdict"]) == (1, "OUTSIDE")


def test_run_ends_at_its_time_limit(tree: Path) -> None:
    done, got = _run(tree, *FILES, "--timeout", "1", do="sleep 30")
    assert (done.returncode, got["verdict"]) == (1, "FAILED")
    assert "time limit" in got["status"]


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS sandbox-exec")
def test_sandbox_stops_a_write_off_the_list(tree: Path) -> None:
    done, got = _run(
        tree, "--files", "src/**", do="echo two > src/a.txt; echo x > new.txt; git add src; true"
    )
    assert (done.returncode, got["verdict"], got["changed"]) == (0, "OK", ["src/a.txt"]), (
        done.stderr
    )
    assert not (tree / "new.txt").exists()


def test_check_is_judged_by_its_whole_pipe_and_by_what_it_writes(tree: Path) -> None:
    _, got = _run(tree, *FILES, "--check", "false | tail -1", do="echo two > src/a.txt")
    assert got["verdict"] == "CHECK_FAILED"
    _, got = _run(tree, *FILES, "--check", "echo x > other.txt", do="echo three > src/a.txt")
    assert (got["verdict"], got["outside"]) == ("OUTSIDE", ["other.txt"])


def test_output_folder_hides_only_its_own_files(tree: Path) -> None:
    done, got = _run(tree, "--read-only", "--no-sandbox", "--out", str(tree), do="echo x > note.md")
    assert (done.returncode, got["verdict"], got["outside"]) == (1, "OUTSIDE", ["note.md"])


def test_strict_model_must_end_with_a_status(tree: Path) -> None:
    args = (*FILES, "--check", "true")
    _, got = _run(tree, *args, do="echo two > src/a.txt", say="all good", model="x/deepseek-v4")
    assert (got["verdict"], got["status"]) == ("FAILED", "no STATUS line in the answer")


def test_bytecode_of_the_check_is_not_an_edit(tree: Path) -> None:
    (tree / "src" / "mod.py").write_text("x = 1\n")
    _, got = _run(tree, *FILES, "--check", "cd src && python3 -c 'import mod' && cd .. && python3 -c 'import src.mod'",
                  do="echo two > src/a.txt")  # fmt: skip
    assert (got["verdict"], got["changed"]) == ("OK", ["src/a.txt"])


def test_refused_model_call_reports_the_provider_reason(tree: Path) -> None:
    line = '{"type":"message_end","message":{"role":"assistant","content":[],"errorMessage":"402: limit is used up"}}'
    _, got = _run(tree, *FILES, do=f"echo '{line}'; exit 0")
    assert (got["verdict"], got["status"]) == ("FAILED", "no answer: 402: limit is used up")
