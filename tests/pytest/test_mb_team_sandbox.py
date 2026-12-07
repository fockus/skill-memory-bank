"""The sandbox profile of an external (Pi) run (MBPIPE-2): a writer writes only its track's files, its
report and a private temp; never another track's files, .git or the bank; HOME secrets unreadable."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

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


def test_profile_refuses_what_it_cannot_carry_or_what_leaves_the_tree():
    for tree, files in (('/t"x', ["a/**"]), ("/t", ['a/q"x.py']), ("/t", ["a/../b/**"]), ("/t", ["/etc/x"]),
                        ("/t", ["../up/**"])):
        try:
            sandbox.command(tree, files, None, "/b", "/tmp/x")
        except ValueError:
            continue
        raise AssertionError(f"accepted {tree} {files}")


def test_glob_metacharacters_are_escaped(tmp_path):
    lay = _layout(tmp_path)
    if not REAL:
        return
    t = lay["tree"]
    (t / "d.o").mkdir()
    (t / "dXo").mkdir()
    (t / "br[a]").mkdir()
    globs = ["d.o/x+y (1).py", "br[a]/**"]
    assert _run(lay, "echo ok > 'd.o/x+y (1).py' && echo ok > 'br[a]/f.py'", files=globs) == 0
    # names an unescaped pattern would match: '.' any char, '+' repeat, '[a]' a class, '(1)' a group
    for bad in ("dXo/x+y (1).py", "d.o/xxy (1).py", "d.o/x+y 1.py", "a/f.py"):
        assert _run(lay, f"echo bad > '{bad}'", files=globs) != 0 and not (t / bad).exists(), bad


def test_symlinks_out_of_the_globs_are_refused(tmp_path):
    lay = _layout(tmp_path)
    if not REAL:
        return
    t = lay["tree"]
    outside = tmp_path / "outside"
    outside.mkdir()
    (t / "a" / "out").symlink_to(outside)
    (t / "a" / "side").symlink_to(t / "b")
    assert _run(lay, "echo bad > a/out/x") != 0 and not (outside / "x").exists()
    assert _run(lay, "echo bad > a/side/x") != 0 and not (t / "b" / "x").exists()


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


def test_pi_files_and_home_secrets_stay_closed(tmp_path):
    lay = _layout(tmp_path)
    if not REAL:
        return
    pi = lay["home"] / ".pi" / "agent"
    assert _run(lay, f"echo tok > '{pi}/auth.json'") != 0  # only the report and the temp lie outside the globs
    assert _run(lay, f"echo evil > '{pi}/settings.json'") != 0
    assert _run(lay, f"cat '{lay['home']}/.ssh/id'") != 0


def test_pi_may_take_its_file_locks_and_nothing_else(tmp_path):
    """Pi locks trust.json (and others) with an empty directory <file>.lock next to it (proper-lockfile):
    only creating and removing such a DIRECTORY directly in Pi's dir is allowed, for every role."""
    if not REAL:
        pytest.skip("needs macOS sandbox-exec")
    lay = _layout(tmp_path)
    pi = lay["home"] / ".pi" / "agent"
    (pi / "auth.json").write_text("secret", encoding="utf-8")
    (pi / "trust.json").write_text("{}", encoding="utf-8")
    (pi / "sub").mkdir()
    (pi / "held.lock").mkdir()
    (pi / "link.lock").symlink_to(pi / "auth.json")
    for writer in (True, False):  # read-only roles start Pi too
        files = None if writer else []

        def run(script: str, files=files, writer=writer) -> int:
            return _run(lay, script, files, writer)

        assert run(f"mkdir '{pi}/trust.json.lock' && rmdir '{pi}/trust.json.lock'") == 0
        assert run(f"echo x > '{pi}/auth.json.lock'") != 0 and not (pi / "auth.json.lock").exists()
        assert run(f"echo x > '{pi}/held.lock/f'") != 0 and not (pi / "held.lock" / "f").exists()
        assert run(f"mkdir '{pi}/sub/x.lock'") != 0 and not (pi / "sub" / "x.lock").exists()
        assert run(f"echo x > '{pi}/link.lock'") != 0
        assert run(f"ln -s '{pi}/auth.json' '{pi}/new.lock'") != 0 and not (pi / "new.lock").is_symlink()
        assert run(f"mkdir '{pi}/t.lock' && touch -m '{pi}/t.lock' && rmdir '{pi}/t.lock'") == 0  # mtime too
        assert run(f"mv '{pi}/held.lock' '{pi}/moved'") != 0 and (pi / "held.lock").is_dir()
        assert run(f"echo x > '{pi}/trust.json'") != 0 and run(f"echo x > '{pi}/auth.json'") != 0
        assert (pi / "auth.json").read_text(encoding="utf-8") == "secret"


def test_pi_dir_inside_a_writer_glob_stays_closed_but_for_locks(tmp_path):
    if not REAL:
        pytest.skip("needs macOS sandbox-exec")
    lay = _layout(tmp_path)
    pi = lay["tree"] / "a" / "pi"  # a/** covers Pi's dir: the glob must not reopen auth.json
    pi.mkdir()
    (pi / "auth.json").write_text("secret", encoding="utf-8")
    pre = sandbox.command(str(lay["tree"]), ["a/**"], str(lay["report"]), str(lay["bank"]), str(lay["tmp"]),
                          home=str(lay["home"]), pi_dir=str(pi))

    def run(script: str) -> int:
        return subprocess.run([*pre, "sh", "-c", script], cwd=lay["tree"], capture_output=True).returncode

    assert run("echo x > a/pi/auth.json") != 0 and (pi / "auth.json").read_text(encoding="utf-8") == "secret"
    assert run("mkdir a/pi/trust.json.lock && rmdir a/pi/trust.json.lock") == 0
    assert run("echo ok > a/code.py") == 0


def test_the_pi_dir_is_one_absolute_path_for_launcher_and_pi(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PI_CODING_AGENT_DIR", "rel/agent")
    assert sandbox.agent_dir() == str(tmp_path.resolve() / "rel" / "agent")
    monkeypatch.setenv("PI_CODING_AGENT_DIR", "~/x")
    assert sandbox.agent_dir() == os.path.realpath(os.path.expanduser("~/x"))
    monkeypatch.delenv("PI_CODING_AGENT_DIR")
    assert sandbox.agent_dir() == os.path.realpath(os.path.expanduser("~/.pi/agent"))


def test_a_usual_glob_builds_a_profile():
    pre = sandbox.command("/t", ["src/**/*.py"], None, "/b", "/tmp/x")
    assert r'(regex #"^/t/src/(.*/)?[^/]*\.py$")' in pre[-1]


def test_glob_parents_may_only_be_created_as_directories(tmp_path):
    lay = _layout(tmp_path)
    if not REAL:
        return
    t = lay["tree"]
    globs = ["a/new/*.py"]
    assert _run(lay, "echo bad > a/new", files=globs) != 0 and not (t / "a" / "new").exists()  # no file
    assert _run(lay, "mkdir -p a/new && echo x > a/new/f.py", files=globs) == 0
    (t / "a" / "new" / "f.py").unlink()
    assert _run(lay, "rmdir a/new", files=globs) != 0 and (t / "a" / "new").is_dir()  # create only
    assert _run(lay, "echo bad > a/f.py", files=globs) != 0 and not (t / "a" / "f.py").exists()
    assert _run(lay, "mv a a2", files=globs) != 0 and (t / "a").is_dir()
    assert _run(lay, "mv a/new a/old", files=globs) != 0 and (t / "a" / "new").is_dir()


def test_a_symlink_into_the_bank_is_refused(tmp_path):
    lay = _layout(tmp_path)
    if not REAL:
        return
    (lay["tree"] / "a" / "bank").symlink_to(lay["bank"])
    assert _run(lay, "echo forged > a/bank/team.json") != 0
    assert not (lay["bank"] / "team.json").exists()


def test_a_report_that_is_a_symlink_or_outside_the_bank_reports_is_refused(tmp_path):
    lay = _layout(tmp_path)
    link = lay["bank"] / "reports" / "L.md"
    link.symlink_to(lay["bank"] / "team.json")
    for report in (link, lay["bank"] / "team.json", lay["tree"] / "a" / "r.md"):
        try:
            sandbox.command(str(lay["tree"]), ["a/**"], str(report), str(lay["bank"]), str(lay["tmp"]))
        except ValueError:
            continue
        raise AssertionError(f"accepted report {report}")


def test_no_role_writes_pi_auth(tmp_path):
    lay = _layout(tmp_path)
    if not REAL:
        return
    auth = lay["home"] / ".pi" / "agent" / "auth.json"
    assert _run(lay, f"echo tok > '{auth}'", files=[], writer=False) != 0 and not auth.exists()


def test_a_reports_dir_that_is_a_link_is_no_root_of_trust(tmp_path):
    lay = _layout(tmp_path)
    bank = lay["bank"]
    (bank / "reports").rmdir()
    (bank / "reports").symlink_to(bank)  # reports → the bank itself: any .md of the bank would pass
    try:
        sandbox.command(str(lay["tree"]), ["a/**"], str(bank / "reports" / "A.md"), str(bank), str(lay["tmp"]))
    except ValueError as exc:
        assert "reports" in str(exc)
    else:
        raise AssertionError("a linked reports dir was trusted")
