"""The sandbox profile of an external (Pi) run (MBPIPE-2): a writer writes only its track's files, its
report and a private temp; never another track's files, .git or the bank; HOME secrets unreadable."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import mb_team_sandbox as sandbox  # noqa: E402

REAL = sys.platform == "darwin" and os.access(sandbox.BACKEND, os.X_OK)


def _layout(tmp_path: Path) -> dict:
    """Repo with the bank inside it and two tracks a/** and b/**; tmp is the run's private temp."""
    tree = tmp_path / "repo"
    for d in ("a", "b", ".git/hooks", ".memory-bank/reports", "tmp-run", "tmp-neighbour"):
        (tree / d).mkdir(parents=True)
    home = tmp_path / "home"
    (home / ".pi" / "agent").mkdir(parents=True)
    (home / ".ssh").mkdir()
    (home / ".ssh" / "id").write_text("secret", encoding="utf-8")
    return {
        "tree": tree,
        "bank": tree / ".memory-bank",
        "home": home,
        "report": tree / ".memory-bank" / "reports" / "A.md",
        "tmp": tree / "tmp-run",
    }


def _run(lay: dict, script: str, files: list[str] | None = None, writer: bool = True) -> int:
    pre = sandbox.command(
        str(lay["tree"]),
        files if files is not None else ["a/**"],
        str(lay["report"]) if writer else None,
        str(lay["bank"]),
        str(lay["tmp"]),
        home=str(lay["home"]),
        pi_dir=str(lay["home"] / ".pi" / "agent"),
    )
    return subprocess.run(
        [*pre, "sh", "-c", script], cwd=lay["tree"], capture_output=True
    ).returncode


def test_glob_regex_follows_the_track_globs():
    import re

    rx = re.compile(sandbox.glob_regex("/r p", "src/**/*.py"))
    assert rx.match("/r p/src/x.py") and rx.match("/r p/src/a/b/x.py")
    assert not rx.match("/r p/src/x.pyc") and not rx.match("/r p/other/x.py")
    assert re.compile(sandbox.glob_regex("/r", "a.b")).match("/r/a.b")
    assert not re.compile(sandbox.glob_regex("/r", "a.b")).match("/r/aXb")


def test_profile_refuses_a_path_it_cannot_quote():
    try:
        sandbox.command('/t"x', ["a/**"], None, "/b", "/tmp/x")
    except ValueError as exc:
        assert "quote" in str(exc)
    else:
        raise AssertionError("a path with a double quote must be refused")


def test_a_writer_writes_only_its_own_track_files(tmp_path):
    lay = _layout(tmp_path)
    if not REAL:
        return
    t = lay["tree"]
    assert _run(lay, "echo ok > a/x.py && mkdir -p a/new && echo n > a/new/y.py") == 0
    assert (t / "a" / "new" / "y.py").is_file()
    assert _run(lay, "echo bad > b/y.py") != 0 and not (t / "b" / "y.py").exists()
    assert _run(lay, "echo bad > top.py") != 0 and not (t / "top.py").exists()
    assert _run(lay, "echo hook > .git/hooks/pre-commit") != 0
    assert _run(lay, "echo forged > .memory-bank/team.json") != 0
    assert not (lay["bank"] / "team.json").exists()
    assert _run(lay, f"echo rep > '{lay['report']}'") == 0


def test_temp_is_the_run_private_dir_and_devices_are_narrow(tmp_path):
    lay = _layout(tmp_path)
    if not REAL:
        return
    assert _run(lay, "echo t > tmp-run/x && echo n > /dev/null") == 0
    assert _run(lay, "echo bad > tmp-neighbour/x") != 0
    assert not (lay["tree"] / "tmp-neighbour" / "x").exists()
    assert _run(lay, "echo bad > /dev/random") != 0


def test_a_read_only_role_writes_no_tree_file_and_no_report(tmp_path):
    lay = _layout(tmp_path)
    if not REAL:
        return
    assert _run(lay, "echo bad > a/x.py", files=[], writer=False) != 0
    assert _run(lay, f"echo bad > '{lay['report']}'", files=[], writer=False) != 0
    assert _run(lay, "echo t > tmp-run/x", files=[], writer=False) == 0


def test_pi_settings_and_home_secrets_stay_closed(tmp_path):
    lay = _layout(tmp_path)
    if not REAL:
        return
    pi = lay["home"] / ".pi" / "agent"
    assert _run(lay, f"echo tok > '{pi}/auth.json'") == 0
    assert _run(lay, f"echo evil > '{pi}/settings.json'") != 0
    assert _run(lay, f"cat '{lay['home']}/.ssh/id'") != 0
