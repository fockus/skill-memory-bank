"""MBT-PORTCORE addendum: the shell-write helper follows `cd`/`pushd` before it resolves relative targets and
treats any `.memory-bank/` directory as bank territory (scripts/mb_team_guard_shell.py)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

import mb_team_guard_shell as shell  # noqa: E402


@pytest.fixture
def proj(tmp_path):
    (tmp_path / "proj" / ".memory-bank").mkdir(parents=True)
    (tmp_path / "proj" / "src").mkdir()
    return tmp_path / "proj"


def _write(proj: Path, cmd: str, cwd: Path | None = None) -> str | None:
    tree = str(proj.resolve())
    return shell.tree_write(cmd, str((cwd or proj).resolve()), tree, tree + "/.memory-bank")


def test_cd_into_another_project_then_relative_write_is_allowed(proj, tmp_path):
    other = tmp_path / "other" / ".memory-bank"
    (other / "reports").mkdir(parents=True)
    heredoc = f"cd {other} && cat >> reports/SUMMARY.md <<EOF\nline\nEOF"
    assert _write(proj, heredoc) is None
    assert _write(proj, f"cd {other}; echo x > reports/a.md") is None


def test_cd_into_the_project_tree_then_relative_write_is_still_denied(proj):
    assert _write(proj, f"cd {proj}/src && echo x > a.py")
    assert _write(proj, "cd src && cd .. && echo x > src/a.py", cwd=proj)
    assert _write(proj, f"pushd {proj}/src; echo x > a.py", cwd=proj.parent)
    assert _write(proj, "cd src && echo x > ../src/a.py")
    assert _write(proj, f"cd /tmp && cd {proj} && echo x > f.txt")


def test_writes_inside_any_memory_bank_directory_are_allowed(proj, tmp_path):
    nested = proj / "sub" / ".memory-bank"
    nested.mkdir(parents=True)
    assert _write(proj, f"echo x > {nested}/notes/a.md") is None
    assert _write(proj, "echo x > sub/.memory-bank/notes/a.md") is None
    assert _write(proj, f"echo x > {tmp_path}/other/.memory-bank/a.md") is None
    assert _write(proj, "echo x > sub/code.py")


@pytest.mark.parametrize(
    "prefix",
    [
        "cd $NO_SUCH_DIR_XYZ",
        "cd -",
        "cd missing-dir",
        "cd ~nobody-xyz/x",
        "cd src | cat",
        "cd",
        "cd a b",
    ],
)
def test_unresolvable_cd_fails_open(proj, prefix):
    assert _write(proj, f"{prefix} && echo x > src/a.py") is None


def test_after_an_unresolvable_cd_absolute_paths_are_still_checked(proj):
    assert _write(proj, f"cd $NO_SUCH_DIR_XYZ && echo x > {proj}/src/a.py")


def test_options_popd_and_unparseable_lines_do_not_break_the_tracking(proj, tmp_path):
    assert _write(proj, "cd -P src && echo x > a.py")
    assert (
        _write(proj, "cd src && popd && echo x > src/a.py") is None
    )  # popd: the directory is unknown
    assert (
        _write(proj, "echo 'oops\necho x > src/a.py") is None
    )  # an unparseable line: the directory is unknown
    assert _write(proj, f"cd {tmp_path}\npython3 -c \"open('src/a.py', 'w')\"") is None


def test_python_relative_writes_resolve_against_the_directory_python_ran_in(proj):
    bank = proj / ".memory-bank"
    assert _write(proj, f"python3 -c \"open('a.py', 'w')\" && cd {bank}")
    assert _write(proj, f"cd {bank} && python3 -c \"open('a.py', 'w')\"") is None
    heredoc = f"python3 - <<EOF\nopen('a.py', 'w')\nEOF\ncd {bank}"
    assert _write(proj, heredoc)
    assert _write(proj, f"cd {bank}\npython3 - <<EOF\nopen('a.py', 'w')\nEOF") is None


def test_redirect_on_a_cd_is_checked_before_the_directory_changes(proj):
    assert _write(proj, "cd .memory-bank > run.log")
    assert _write(proj, "pushd .memory-bank >> run.log")
    assert _write(proj, f"cd {proj}/.memory-bank > run.log", cwd=proj.parent) is None
    assert _write(proj, "cd src > a.log && echo y > b.log")


def test_a_subshell_does_not_move_the_parent_shell_directory(proj):
    assert _write(proj, "(cd .memory-bank && pwd) && echo x > a.py")
    assert _write(proj, "(cd .memory-bank && pwd); echo x > a.py")
    assert _write(proj, "(cd .memory-bank)\necho x > a.py")
    assert _write(proj, "(cd .memory-bank && echo x > a.md) && echo x > a.py")
    assert _write(proj, "(cd src && echo x > a.py)")  # inside the subshell the directory is known
    assert _write(proj, "(cd .memory-bank && echo x > a.md)") is None


def test_pushd_without_an_argument_swaps_the_top_of_the_directory_stack(proj):
    assert _write(proj, "pushd .memory-bank && pushd && echo x > a.py")
    assert _write(proj, "pushd .memory-bank && pushd; pushd; echo x > a.md") is None
    assert _write(proj, "pushd .memory-bank && popd && echo x > a.py")
    assert _write(proj, "pushd src && pushd .memory-bank && popd && echo x > a.py")
    assert _write(proj, "pushd && echo x > a.py") is None  # nothing known to swap with: unknown
    assert _write(proj, "pushd -n .memory-bank && echo x > a.py") is None  # options: unknown
